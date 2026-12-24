package me.matl114.hacks.modules.mine;

import java.util.Objects;
import java.util.Optional;
import javax.annotation.Nonnull;
import lombok.Getter;
import me.matl114.accessors.hacks.PlayerInteractionAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.events.annotations.Cancelable;
import me.matl114.events.channels.EventChannelDispatcher;
import me.matl114.events.impl.BlockBreak;
import me.matl114.events.impl.BlockUpdate;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.modules.interact.InteractExtra;
import me.matl114.hacks.modules.interact.SequencedActionManager;
import me.matl114.hacks.modules.inv.InvExtra;
import me.matl114.hacks.modules.move.FloatingUtils;
import me.matl114.hacks.modules.move.LegacySnapRotManager;
import me.matl114.hacks.modules.move.PlayerStateManager;
import me.matl114.hacks.modules.task.ServerFeature;
import me.matl114.hacks.utils.PlayerInputUtils;
import me.matl114.hacks.utils.WorldUtils;
import me.matl114.hacks.utils.config.AnimationOption;
import me.matl114.hacks.utils.config.EntrySet;
import me.matl114.hacks.utils.config.Regex;
import me.matl114.hacks.utils.enums.GhostHandMode;
import me.matl114.hacks.utils.enums.LegalMiningMode;
import me.matl114.hacks.utils.enums.MultiTaskMode;
import me.matl114.managers.*;
import me.matl114.managers.config.*;
import me.matl114.managers.config.EnumRef;
import me.matl114.managers.config.NBTRef;
import me.matl114.managers.input.MultiKeyBind;
import me.matl114.utils.InventoryUtils;
import me.matl114.utils.collections.IndexEntry;
import net.minecraft.block.Block;
import net.minecraft.block.BlockState;
import net.minecraft.block.Blocks;
import net.minecraft.item.ItemStack;
import net.minecraft.network.packet.c2s.play.HandSwingC2SPacket;
import net.minecraft.registry.Registries;
import net.minecraft.util.Hand;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.hit.HitResult;
import net.minecraft.util.math.BlockPos;

public class PacketMine extends BaseModule {
    public static PacketMine INSTANCE;

    public PacketMine() {
        super("PacketMine");
        bindFlag(autoEnable);
        INSTANCE = this;
    }

    public ModulePath packetMine = makePath(Configs.MINE_CONFIG, "mine-oneblock");

    public final FlagRef autoEnable = flagBuilder(packetMine.add("enable")).build();

    public final KeyBindRef hotkey = moduleEntry(packetMine.addHotkey(), new MultiKeyBind(), packetMine.addEnable())
            .build();

    public final IntRef multiplePackets = intBuilder(packetMine.add("multiple-packets"))
            .defaultValue(1)
            .validator(Configs.INT_POSITIVE)
            .build();

    public final FlagRef realBreak =
            flagBuilder(packetMine.add("real-break-block"), true).build();

    public final DoubleRef mineThreshold = builder(packetMine.add("mine-threshold"), DoubleRef.TYPE)
            .defaultValue(0.7)
            .validator(Configs.doubleRange(0.0F, 1.0001F))
            .build();

    public final FlagRef dynamicThresholdQuickMine =
            flagBuilder(packetMine.add("dynamic-threshold-quick-mine")).build();

    public final EnumRef<MultiTaskMode> eatingAbort = builder(packetMine.add("using-item-abort"), MultiTaskMode.class)
            .defaultValue(MultiTaskMode.REJECT_MULTITASK)
            .build();

    public final FlagRef autoTool = flagBuilder(packetMine.add("auto-pickaxe")).build();

    public final FlagRef autoToolDoubleBreak =
            flagBuilder(packetMine.add("auto-pickaxe-double-break")).build();

    public final EnumRef<GhostHandMode> ghostHand = builder(packetMine.add("ghost-hand-mode"), GhostHandMode.class)
            .defaultValue(GhostHandMode.INV_SWAP)
            .build();

    public final NBTRef<AnimationOption> swingHand = builder(packetMine.add("swing-hand"), AnimationOption.class)
            .defaultValue(AnimationOption.mine(false))
            .build();

    public final EnumRef<LegalMiningMode> legalMiningMode = builder(
                    packetMine.add("legal-mining-mode"), LegalMiningMode.class)
            .defaultValue(LegalMiningMode.NONE)
            .build();

    public final ModulePath mineLimit = packetMine.add("mining-limit");

    public final FlagRef airBreak =
            flagBuilder(mineLimit.add("consider-air-break")).build();

    public final FlagRef mineOnce =
            flagBuilder(mineLimit.add("only-mine-once-per-click")).build();

    public final FlagRef whiteList =
            flagBuilder(mineLimit.add("enable-mine-white-list")).build();

    public final NBTRef<EntrySet<Block>> whiteListRegex = builder(
                    mineLimit.add("mine-white-list"), EntrySet.<Block>parameter())
            .defaultValue(new EntrySet<>(new Regex("^()$"), Registries.BLOCK))
            .build();

    public final ModulePath groundDeceiveGroup = packetMine.add("ground-deceive");
    public final FlagRef groundDeceive =
            flagBuilder(groundDeceiveGroup.addEnable()).build();

    public final FlagRef groundOnlyWhenNoControl =
            flagBuilder(groundDeceiveGroup.add("only-when-no-control")).build();

    BlockPos lastMinePos;
    private BlockPos requestedBlock;
    private boolean delayMine;
    // game tick of the last tickMine call, Integer.MIN_VALUE before the first one
    private int lastTickMineTick = Integer.MIN_VALUE;

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(Listener.getPreTick(), this::onPreTick);
        registerListener(Listener.getPreGameTick(), this::onTick);
        registerListener(Listener.getMineBlockAction(), this::onMineBlockAction);
        registerListener(Listener.getBlockUpdateListener(), this::onBlockUpdate);
    }

    private void clearRequest() {
        requestedBlock = null;
        delayMine = false;
    }

    private void refreshRequestedBlock() {
        if (checkNull()
                || (requestedBlock != null
                        && (mc.world.getBlockState(requestedBlock).isAir()
                                || !InteractExtra.INSTANCE.isWithinInteractRange(
                                        mc.player.getPos(), requestedBlock)))) {
            clearRequest();
        }
    }

    private void onPreTick() {
        refreshRequestedBlock();
    }

    public BlockPos getRequestedBlock() {
        refreshRequestedBlock();
        return requestedBlock;
    }

    private boolean wasRecentlyMined() {
        // tickMine ran this tick or the previous one
        return lastTickMineTick != Integer.MIN_VALUE && Tasks.getTick() - lastTickMineTick <= 0;
    }

    private void onBlockUpdate(Event<BlockUpdate> event) {
        BlockUpdate update = event.context();
        if (update.newState().isAir() && Objects.equals(requestedBlock, update.pos())) {
            clearRequest();
        }
    }

    public boolean isMineOnceBlocked(BlockPos pos) {
        return mineOnce.get() && Objects.equals(pos, lastMinePos);
    }

    public boolean hasMiningTarget() {
        return getCurrentMiningPos() != null;
    }

    public boolean isMining() {
        return hasMiningTarget();
    }

    public boolean isMining(BlockPos pos) {
        return Objects.equals(getCurrentMiningPos(), pos);
    }

    public BlockPos getCurrentMiningPos() {
        if (mc.interactionManager == null) {
            return null;
        }
        return PlayerInteractionAccess.of(mc.interactionManager).getCurrentMiningPos();
    }

    public void cancelPacketMine(BlockPos pos) {
        BlockPos po = getCurrentMiningPos();
        if (Objects.equals(po, pos)) {
            PlayerInteractionAccess.of(mc.interactionManager).resetCurrentMiningPos();
        }
    }

    public void onTick() {
        if (!mc.options.attackKey.isPressed()) {
            clearRequest();
        }
        if (isActive()) {
            BlockPos request = getRequestedBlock();
            if (checkNull()) return;
            // check multitask before the delayed START as well; delayMine stays pending until it passes
            if (eatingAbort.get().isMultiTask(mc.player)) {
                return;
            }
            if (delayMine) {
                if (MineExtra.INSTANCE.getOptimMiningPacketCooldown(1) == 0) {
                    if (request != null) {
                        // START：提前检查，发送之后再转头
                        if (!MineExtra.INSTANCE.canHandleMineMode(request, legalMiningMode.get())) {
                            return;
                        }
                        PlayerInteractionAccess.of(mc.interactionManager).sendStartBreakPacket(request);
                        MineExtra.INSTANCE.handleMineMode(request, legalMiningMode.get());
                    }
                    delayMine = false;
                }
                return;
            }
            BlockPos pos = PlayerInteractionAccess.of(mc.interactionManager).getCurrentMiningPos();
            if (isMineOnceBlocked(pos)) {
                return;
            }
            tickMine();
        }
    }

    public void tickMine() {
        tickMine(Optional.of(legalMiningMode.get()), ghostHand.get());
    }

    /**
     * 推进当前主挖掘位一刻，由调用方指定转头模式与鬼手模式。
     *
     * @param legalMode 发 STOP 前的合法转头模式；为空时不转头
     * @param ghostHandMode 自动工具搜索范围与切换工具使用的鬼手模式
     */
    public void tickMine(Optional<LegalMiningMode> legalMode, GhostHandMode ghostHandMode) {
        if (mc.interactionManager != null && mc.player != null) {
            BlockPos pos = PlayerInteractionAccess.of(mc.interactionManager).getCurrentMiningPos();
            if (pos == null) return;

            Runnable currentTickCallback = null;
            BlockBreak postMineCallback = null;
            float progress = 0;
            if (InteractExtra.INSTANCE.isWithinInteractRange(mc.player.getPos(), pos)) {
                boolean waitingACK = realBreak.get() && SequencedActionManager.INSTANCE.isWaitingStopBreakResponse(pos);
                if (!waitingACK) {
                    BlockState blockState = mc.world.getBlockState(pos);
                    IndexEntry<ItemStack> currentItemSlot = getCurrentUsableTool(blockState, ghostHandMode);

                    ItemStack currentTool = currentItemSlot.val();
                    if (tickMine(blockState, currentTool)) {
                        progress = PlayerInteractionAccess.of(mc.interactionManager)
                                .predictCurrentMiningProgressWithTool(currentTool);
                        Event<BlockBreak> eventPre = new Event<>(
                                new BlockBreak(pos, BlockBreak.Stage.PRE, currentTool, progress), true, false);
                        packetMineAction.handleValue(eventPre);
                        if (!eventPre.isCancelled()) {
                            // STOP：提前检查，发送之后再转头
                            if (legalMode.isPresent() && !MineExtra.INSTANCE.canHandleMineMode(pos, legalMode.get())) {
                                return;
                            }
                            if (groundDeceive.get() && !mc.player.isOnGround()) {
                                boolean shouldExecute = true;
                                if (groundOnlyWhenNoControl.get()
                                        && !PlayerInputUtils.of(mc.options).hasMovementControl()) {
                                    shouldExecute = false;
                                }
                                if (shouldExecute) {

                                    mc.getNetworkHandler()
                                            .sendPacket(LegacySnapRotManager.INSTANCE.createSnapAt(
                                                    PlayerStateManager.INSTANCE.lastPitch,
                                                    PlayerStateManager.INSTANCE.lastYaw,
                                                    true));
                                    FloatingUtils.INSTANCE.setGrimFloatingTick(true);
                                    FloatingUtils.INSTANCE.setForceSilent(true);
                                }
                            }
                            Runnable callback =
                                    InvExtra.INSTANCE.swapItemToHand(currentItemSlot.index(), false, ghostHandMode);
                            lastTickMineTick = Tasks.getTick();
                            for (int i = 0; i < multiplePackets.get(); ++i) {
                                if (swingHand.get().swingHand())
                                    mc.getNetworkHandler().sendPacket(new HandSwingC2SPacket(Hand.MAIN_HAND));
                                PlayerInteractionAccess.of(mc.interactionManager)
                                        .sendBreakPacket(pos, !realBreak.get());
                            }
                            legalMode.ifPresent(mode -> MineExtra.INSTANCE.handleMineMode(pos, mode));
                            currentTickCallback = callback;
                            postMineCallback = eventPre.context();
                        }
                    } else if (autoTool.get()
                            && ServerFeature.INSTANCE.attributeSwap.get()
                            && currentItemSlot.index() != InventoryUtils.getSelectedSlot()
                            && isMineable(blockState)) {
                        // swap ahead
                        var access = PlayerInteractionAccess.of(mc.interactionManager);
                        int ticks = access.getCurrentMiningTicks();
                        float speed = access.predictCurrentMiningProgressWithTool(currentTool, ticks + 1, false);
                        if (groundDeceive.get() && !mc.player.isOnGround()) {
                            speed *= 5;
                        }
                        MineExtra.INSTANCE.submitProgress(speed);
                        if (speed >= getMiningProgressThres()) {
                            currentTickCallback =
                                    InvExtra.INSTANCE.swapItemToHand(currentItemSlot.index(), false, ghostHandMode);
                        }
                    }
                }
            }
            if (autoToolDoubleBreak.get()
                    && PlayerInteractionAccess.of(mc.interactionManager).getCurrentFailBreakPos() != null) {
                MineExtra.INSTANCE.tickGhostHandDoubleBreak(currentTickCallback, ghostHandMode, groundDeceive.get());
            } else {
                if (currentTickCallback != null) {
                    MineExtra.INSTANCE.finishMineGhostHand(currentTickCallback);
                }
            }
            if (postMineCallback != null) {
                packetMineAction.broadcast(new BlockBreak(
                        postMineCallback.blockPos(),
                        BlockBreak.Stage.POST,
                        postMineCallback.stack(),
                        postMineCallback.progress()));
            } else if (WorldUtils.isChunkLoaded(pos)) {
                BlockState state = mc.world.getBlockState(pos);
                if (state.isAir() || state.isLiquid()) {
                    lastMinePos = pos;
                }
            }
        }
    }

    public void onMineBlockAction(Event<HitResult> event) {
        if (event.context instanceof BlockHitResult hitResult) {
            lastMinePos = null;
            BlockPos pos = hitResult.getBlockPos().toImmutable();
            if (checkNull() || mc.world.getBlockState(pos).isAir()) {
                clearRequest();
                return;
            }
            if (Objects.equals(getCurrentMiningPos(), pos)) {
                clearRequest();
                return;
            } else {
                requestedBlock = pos;
            }
        }
        if (!wasRecentlyMined()) return;
        if (event.context instanceof BlockHitResult hitResult) {
            BlockPos pos = hitResult.getBlockPos().toImmutable();
            // START：提前检查，放行（之后由原版发送）时再转头
            if (!MineExtra.INSTANCE.canHandleMineMode(pos, legalMiningMode.get())) {
                event.cancel();
                delayMine = true;
                return;
            }
        }
        if (delayMine) {
            event.cancel();
            return;
        } else if (event.context instanceof BlockHitResult
                && requestedBlock != null
                && MineExtra.INSTANCE.getOptimMiningPacketCooldown(1) > 0) {
            event.cancel();
            delayMine = true;
            return;
        }
    }

    @Nonnull
    public IndexEntry<ItemStack> getCurrentUsableTool(BlockState currentState) {
        return getCurrentUsableTool(currentState, ghostHand.get());
    }

    @Nonnull
    public IndexEntry<ItemStack> getCurrentUsableTool(BlockState currentState, GhostHandMode ghostHandMode) {
        if (autoTool.get()) {
            BlockState calS;
            if (currentState.isAir() || currentState.isLiquid()) {
                calS = Blocks.OBSIDIAN.getDefaultState();
            } else {
                calS = currentState;
            }
            if (calS.getBlock().getHardness() <= 0) {
                return InventoryUtils.getSelectedItem();
            }
            var re = InventoryUtils.findBestPlayerItem(
                    item -> MineExtra.scoreTool(calS, item, false), ghostHandMode.getSearchSize(false), false, true);
            if (re != null) {
                return re;
            }
        }
        return InventoryUtils.getSelectedItem();
    }

    public boolean isMineable(BlockState state) {
        return state.getBlock().getHardness() >= 0.0F
                && !state.isLiquid()
                && (airBreak.get() || !state.isAir())
                && (!whiteList.get() || !whiteListRegex.get().test(state.getBlock()));
    }

    private boolean tickMine(BlockState state, ItemStack tool) {
        // do not mine liquid, that's a disaster
        // do not mine air, shit
        if (isMineable(state)) {
            var access = PlayerInteractionAccess.of(mc.interactionManager);
            float speed = access.predictCurrentMiningProgressWithTool(tool);
            if (groundDeceive.get() && !mc.player.isOnGround()) {
                speed *= 5;
            }
            MineExtra.INSTANCE.submitProgress(speed);
            return speed >= getMiningProgressThres();
        } else {
            MineExtra.INSTANCE.submitProgress(0.0F);
            return false;
        }
    }

    private float getMiningProgressThres() {
        return (dynamicThresholdQuickMine.get() && MineExtra.INSTANCE.canUseQuickMine())
                ? (float) mineThreshold.get()
                : 1.01F;
    }

    @Getter
    @Cancelable
    public static final EventChannelDispatcher<BlockBreak> packetMineAction =
            new EventChannelDispatcher<>(BlockBreak::stage);
}
