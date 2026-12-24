package me.matl114.mixins.hack;

import com.llamalad7.mixinextras.injector.ModifyExpressionValue;
import com.llamalad7.mixinextras.injector.wrapoperation.Operation;
import com.llamalad7.mixinextras.injector.wrapoperation.WrapOperation;
import com.llamalad7.mixinextras.sugar.Local;
import com.mojang.datafixers.util.Pair;
import java.util.Objects;
import java.util.Optional;
import javax.annotation.Nullable;
import me.matl114.accessors.hacks.PlayerInteractionAccess;
import me.matl114.hacks.CombatTasks;
import me.matl114.hacks.modules.interact.InteractExtra;
import me.matl114.hacks.modules.inv.InvExtra;
import me.matl114.hacks.modules.inv.InventoryManager;
import me.matl114.hacks.modules.mine.MineExtra;
import me.matl114.hacks.modules.move.LegacySnapRotManager;
import me.matl114.hacks.modules.task.DisablerManager;
import me.matl114.hacks.modules.task.ServerFeature;
import me.matl114.hacks.utils.AttributeUtils;
import me.matl114.hacks.utils.WorldUtils;
import me.matl114.hacks.utils.enums.GhostHandMode;
import me.matl114.managers.Tasks;
import me.matl114.utils.InventoryUtils;
import me.matl114.utils.ItemStackUtils;
import me.matl114.utils.collections.IndexEntry;
import net.fabricmc.api.EnvType;
import net.fabricmc.api.Environment;
import net.minecraft.block.BlockState;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.network.ClientPlayNetworkHandler;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.client.network.ClientPlayerInteractionManager;
import net.minecraft.client.network.SequencedPacketCreator;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.entity.player.PlayerEntity;
import net.minecraft.item.ItemStack;
import net.minecraft.network.packet.Packet;
import net.minecraft.network.packet.c2s.play.PlayerActionC2SPacket;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Direction;
import net.minecraft.util.math.Vec3d;
import net.minecraft.world.BlockView;
import net.minecraft.world.GameMode;
import org.apache.commons.lang3.mutable.MutableBoolean;
import org.spongepowered.asm.mixin.*;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import org.spongepowered.asm.mixin.injection.callback.LocalCapture;

@Environment(EnvType.CLIENT)
@Mixin(ClientPlayerInteractionManager.class)
public abstract class ClientPlayerInteractionManagerMixin implements PlayerInteractionAccess {
    @Shadow
    private float currentBreakingProgress;

    @Shadow
    private boolean breakingBlock;

    @Shadow
    private ItemStack selectedStack;

    @Shadow
    protected abstract void sendSequencedPacket(ClientWorld world, SequencedPacketCreator packetCreator);

    @Shadow
    public abstract boolean breakBlock(BlockPos pos);

    @Shadow
    private int blockBreakingCooldown;

    @Shadow
    private BlockPos currentBreakingPos;

    /**
     * doubleBreak / failMine 使用的备用挖掘槽位。
     *
     * <p>主挖掘位置切走后，旧位置如果仍值得继续复用，就暂存在这里，等待后续 stop 或自动完成逻辑消费。
     */
    @Nullable
    @Unique
    private BlockPos currentFailBreakPos = null;

    /**
     * failBreak 槽位建立时对应的 start tick。
     *
     * <p>它和 {@link #currentFailBreakPos} 一起构成“备用挖掘会话”的最小状态，用于按服务端 start/stop
     * 状态机推导理论进度，而不是依赖客户端原版破坏动画。
     */
    @Unique
    private int failBreakStartTick;

    /**
     * 返回当前主挖掘槽位绑定的位置。
     *
     * <p>这是服务端后续 stop 包默认要对应的位置，也是 optimizeOneBlock 复用的主状态位。
     */
    @Override
    public BlockPos getCurrentMiningPos() {
        return currentBreakingPos;
    }

    /**
     * 本地清空当前主挖掘位。
     *
     * <p>这里只处理客户端会话态，不主动补发 stop。调用方通常在确定该上下文已经无效、或者需要显式重建
     * start 上下文时使用它。
     */
    @Override
    public void resetCurrentMiningPos() {
        currentBreakingPos = new BlockPos(-1, -1, -1);
        resetLocalMiningProgress();
    }

    /**
     * 读取当前 failBreak 槽位。
     *
     * <p>这里直接暴露当前备用槽位本身，不再由 doubleBreak 开关决定可见性；是否允许写入或消费该槽位，
     * 由具体调用路径自行判断。
     */
    @Override
    @Nullable
    public BlockPos getCurrentFailBreakPos() {
        return currentFailBreakPos;
    }

    @Override
    @Unique
    public boolean commitFailBreak(BlockPos pos, int startTick) {
        if (currentFailBreakPos != null) return false;
        currentFailBreakPos = pos.toImmutable();
        failBreakStartTick = startTick;
        return true;
    }

    @Override
    @Unique
    public void clearActiveFailBreak() {
        currentFailBreakPos = null;
        failBreakStartTick = 0;
    }

    /**
     * 判断 failBreak 槽位当前是否空闲。
     *
     * <p>这是对外暴露的稳定语义，调用方不需要再依赖 null 细节自行拼装状态判断。
     */
    @Override
    @Unique
    public boolean isFailBreakEmpty() {
        return currentFailBreakPos == null;
    }

    @Override
    @Unique
    public int getFailBreakMiningTicks() {
        return Tasks.getTick() - failBreakStartTick;
    }

    @Override
    @Unique
    public int getMiningCooldown() {
        return blockBreakingCooldown;
    }

    @Override
    @Unique
    public void setMiningCooldown(int val) {
        blockBreakingCooldown = val;
    }
    /**
     * 读取当前主挖掘位进度。
     *
     * <p>传入 null 时，优先返回原版仍然有效的本地缓存进度；只有在 stop 判定显式传入工具时，才按指定工具速度回退到
     * start tick 推导值。
     */
    @Override
    public float getCurrentMiningProgress(@Nullable ItemStack tool) {
        BlockState block = MinecraftClient.getInstance().world.getBlockState(currentBreakingPos);
        if (block.isAir()) {
            return -1.0F;
        }
        // force return 0 if not mining
        if (!breakingBlock && !MineExtra.INSTANCE.optimizeOneBlock.get()) {
            return -1.0F;
        }
        if (tool == null && (breakingBlock && isCurrentlyBreaking(currentBreakingPos))) {
            return this.currentBreakingProgress == 0.0F ? -1.0F : this.currentBreakingProgress;
        }

        ItemStack usedTool = tool == null ? this.client.player.getMainHandStack() : tool;
        return predictCurrentMiningProgressWithTool(usedTool);
    }

    /**
     * 只复位本地缓存的破坏进度。
     *
     * <p>这是一个纯本地 helper，不做位置切换，也不修改发包状态，用于把多个 stop/start 分支里的进度清理收口。
     */
    @Unique
    private void resetLocalMiningProgress() {
        currentBreakingProgress = 0.0F;
    }

    /**
     * 清理“原版仍在持续挖掘”的本地标记。
     *
     * <p>很多 bypass 分支在提前 stop 时，都需要先把原版 breaking 标志降下来，避免后续 tick 继续按普通挖掘流推进。
     */
    @Unique
    private void clearBreakingState() {
        this.breakingBlock = false;
    }

    /**
     * 执行一次 stop 之后的本地统一收尾。
     *
     * <p>它集中维护三类状态：
     * <ul>
     *     <li>是否清空本地进度缓存</li>
     *     <li>声音冷却归零</li>
     *     <li>交互冷却按 MineExtra 策略重置</li>
     * </ul>
     *
     * <p>这样不同 stop 路径就不需要再各自散写相同字段。
     */
    @Unique
    private void applyPostStopState(boolean resetProgress) {
        if (resetProgress) {
            resetLocalMiningProgress();
        }
        this.blockBreakingCooldown =
                MineExtra.INSTANCE.cooldownOverride.get() ? MineExtra.INSTANCE.getMiningPacketCooldown(0) : 5;
    }

    @Override
    @Unique
    public void sendBreakPacket(BlockPos pos, Direction direction, boolean silent) {
        this.sendSequencedPacket(MinecraftClient.getInstance().world, (sequence -> {
            if (!silent) {
                breakBlock(pos);
            }
            return new PlayerActionC2SPacket(PlayerActionC2SPacket.Action.STOP_DESTROY_BLOCK, pos, direction, sequence);
        }));
    }

    @Unique
    private void continueSameBlockMining(BlockPos pos, Direction direction) {
        this.currentBreakingPos = pos;
        this.currentBreakingProgress = getCurrentMiningProgress(null);
        this.blockBreakingCooldown = 0;
        this.breakingBlock = true;
        this.selectedStack = this.client.player.getMainHandStack();
        this.client.world.setBlockBreakingInfo(
                this.client.player.getId(), this.currentBreakingPos, this.getBlockBreakingProgress());
        this.updateBlockBreakingProgress(pos, direction);
    }

    /**
     * 判断当前 failBreak 槽位是否已经不值得继续保留。
     *
     * <p>清理条件包括：
     * <ul>
     *     <li>玩家或模式已经不再允许继续按生存挖掘处理</li>
     *     <li>槽位方块已空气化或液体化</li>
     *     <li>按 start tick 推导已经理论完成，不再需要继续挂起</li>
     *     <li>玩家与该位置距离过远，继续复用失去意义</li>
     * </ul>
     */
    @Unique
    private boolean shouldClearFailBreakBecauseInvalidState() {
        if (this.client.world == null) {
            return true;
        }
        BlockState state = this.client.world.getBlockState(currentFailBreakPos);
        if (client.player == null || gameMode != GameMode.SURVIVAL) {
            return true;
        }
        if (state == null || state.isAir() || state.isLiquid()) {
            return true;
        }
        float speed = WorldUtils.calcBlockBreakingDelta(state, this.client.world, currentFailBreakPos);
        // in the case of server lag
        if (speed > 0.0F && ((Tasks.getTick() - failBreakStartTick - 1) * speed > 1.0F)) {
            return true;
        }
        return client.player != null
                && client.player.getPos().squaredDistanceTo(currentBreakingPos.toCenterPos()) > 225;
    }

    @Shadow
    private GameMode gameMode;

    @Shadow
    @Final
    private MinecraftClient client;

    @Shadow
    @Final
    private ClientPlayNetworkHandler networkHandler;

    @Unique
    public boolean calculateInstantBlockBreakingDeltaWithGhostHand(BlockState instance, BlockPos pos) {
        return calculateInstantBlockBreakingDeltaWithGhostHand(instance, pos, MineExtra.INSTANCE.getDefaultGhostHand());
    }

    @Unique
    public boolean calculateInstantBlockBreakingDeltaWithGhostHand(
            BlockState instance, BlockPos pos, Optional<GhostHandMode> useGhostHand) {
        if (useGhostHand.isPresent()) {
            var bestTool = MineExtra.INSTANCE.getGhostHandMiningTool(
                    instance, ServerFeature.INSTANCE.attributeSwap.get(), useGhostHand);
            boolean instantBreak = WorldUtils.calcBlockBreakingDelta(
                            instance,
                            client.world,
                            pos,
                            WorldUtils.getPlayerBlockBreakingSpeedWithCanMineMultiply(
                                    client.player,
                                    instance,
                                    bestTool.val(),
                                    ServerFeature.INSTANCE.attributeSwap.get()))
                    >= 1.0;
            if (MineExtra.INSTANCE.ghostHandSwapWhenStart.get() || instantBreak) {
                GhostHandMode preferred = useGhostHand.get();
                GhostHandMode modeSelect = preferred.getPreferredMode(bestTool.index());
                MineExtra.INSTANCE.instaBreakGhostHand = Pair.of(
                        instantBreak
                                ? InvExtra.INSTANCE.swapItemToHand(bestTool.index(), false, modeSelect)
                                : MineExtra.INSTANCE.executeGrimGhostHand(bestTool.index(), modeSelect, instance, true),
                        pos);
                return instantBreak;
            }
        }
        return false;
    }
    /**
     * 对外暴露的 start 语义入口。
     *
     * <p>调用时会复位本地进度，并在非 instant break 情况下切换主挖掘位置。这样外部模块就不需要再知道
     * “什么时候改 currentBreakingPos、什么时候只发 start 包” 这类内部细节。
     */
    @Override
    @Unique
    public boolean startMiningBlock(BlockPos pos, Direction direction, Optional<GhostHandMode> useGhostHand) {
        MutableBoolean instantBreak = new MutableBoolean(false);
        this.sendSequencedPacket(MinecraftClient.getInstance().world, (sequence -> {
            BlockState state = client.world.getBlockState(pos);
            DisablerManager.INSTANCE.flushACPlaceBreakQueue();
            if (this.client.player.getAbilities().creativeMode
                    || (!state.isAir()
                            && (calculateInstantBlockBreakingDeltaWithGhostHand(state, pos, useGhostHand)
                                    || WorldUtils.calcBlockBreakingDelta(state, client.world, pos) > 1.0))) {
                this.breakBlock(pos);
                instantBreak.setValue(true);
                // insta break do not change current breaking pos
            } else {
                resetLocalMiningProgress();
                currentBreakingPos = pos;
            }
            return new PlayerActionC2SPacket(
                    PlayerActionC2SPacket.Action.START_DESTROY_BLOCK, pos, direction, sequence);
        }));
        return instantBreak.getValue();
    }

    public void abortBreak(Direction direction) {
        this.networkHandler.sendPacket(new PlayerActionC2SPacket(
                PlayerActionC2SPacket.Action.ABORT_DESTROY_BLOCK, this.currentBreakingPos, direction));
    }

    @Override
    @Unique
    public void syncSelectedHotbar(int x) {
        client.player.getInventory().setSelectedSlot(x);
        this.syncSelectedSlot();
    }
    //    public void autoSendStopPacket(){
    //        if(currentBreakingPos != null){
    //            sendStopBreakPacket(currentBreakingPos, Direction.UP);
    //        }
    //    }

    @Override
    @Unique
    public boolean breakIfComplete(Optional<GhostHandMode> useGhostHand) {
        BlockState state = this.client.world.getBlockState(currentBreakingPos);
        if (state.isAir() || state.isLiquid()) {
            return true;
        }
        Vec3d shouldFacing = currentBreakingPos
                .toCenterPos()
                .subtract(MinecraftClient.getInstance().player.getEyePos());
        Direction direction = Direction.getFacing(shouldFacing).getOpposite();
        return breakIfComplete(currentBreakingPos, state, direction, useGhostHand);
    }

    @Unique
    public boolean breakIfComplete(BlockPos pos, BlockState blockState, Direction direction) {
        return breakIfComplete(pos, blockState, direction, MineExtra.INSTANCE.getDefaultGhostHand());
    }

    @Unique
    public boolean breakIfComplete(
            BlockPos pos, BlockState blockState, Direction direction, Optional<GhostHandMode> useGhostHand) {
        if (blockState.isAir() || blockState.isLiquid()) {
            return true;
        }
        if (blockState.getHardness(client.world, pos) < 0) {
            return false;
        }
        MineExtra mineExtra = MineExtra.INSTANCE;
        // if the pickaxe is ok to mine at current status( keeping current mining efficiency issues ), then mine
        IndexEntry<ItemStack> tool = MineExtra.INSTANCE.getGhostHandMiningTool(
                blockState, ServerFeature.INSTANCE.attributeSwap.get(), useGhostHand);
        // Without a ghost hand the tool is the held item, so the swap below is a no-op whatever the mode.
        GhostHandMode preferred = useGhostHand.orElse(MineExtra.INSTANCE.ghostHandPreferredMode.get());
        int currentMiningTicks = getCurrentMiningTicks();
        int extraTicks = MineExtra.INSTANCE.canUseQuickMine() ? MineExtra.INSTANCE.breakSpeedExtraTicks.get() : 0;
        float naturalProgress = predictCurrentMiningProgressWithTool(tool.val(), currentMiningTicks + extraTicks);
        MineExtra.INSTANCE.submitProgress(naturalProgress);
        GhostHandMode modeSelect = preferred.getPreferredMode(tool.index());
        if (mineExtra.shouldExecuteFastBreak(naturalProgress)) {
            if (!MineExtra.INSTANCE.sendBreakSameTick.get()
                    && Tasks.getTick() == MineExtra.INSTANCE.lastStartMineTick) {
                return false;
            }
            Runnable fastBreakGhostHand =
                    MineExtra.INSTANCE.executeGrimGhostHand(tool.index(), modeSelect, blockState, false);
            if (!MineExtra.INSTANCE.canSatisfyServerViewMaxSpeed(
                    blockState, client.player.getStackInHand(Hand.MAIN_HAND))) {
                if (fastBreakGhostHand != null) {
                    fastBreakGhostHand.run();
                }
                return false;
            }
            this.currentBreakingProgress = naturalProgress;
            DisablerManager.INSTANCE.flushACPlaceBreakQueue();
            clearBreakingState();
            float speed = WorldUtils.calcBlockBreakingDelta(
                    blockState, this.client.world, pos, this.client.player, this.client.player.getMainHandStack());
            this.sendSequencedPacket(MinecraftClient.getInstance().world, (sequence) -> {
                this.breakBlock(pos);
                return new PlayerActionC2SPacket(
                        PlayerActionC2SPacket.Action.STOP_DESTROY_BLOCK, pos, direction, sequence);
            });
            if (fastBreakGhostHand != null) {
                MineExtra.INSTANCE.finishMineGhostHand(fastBreakGhostHand);
            }
            mineExtra.onPostStopMiningFastBreak(pos, speed, this.currentBreakingProgress);
            applyPostStopState(!mineExtra.optimizeOneBlock.get());
            return true;
        } else {
            if (MineExtra.INSTANCE.grimAttributeSwapSimulation.get()
                    && tool.index() != InventoryUtils.getSelectedSlot()) {
                int predictedLagTime = 3;
                if (MineExtra.INSTANCE.shouldExecuteGrimGhostHand(tool.index(), blockState, predictedLagTime)) {
                    MineExtra.INSTANCE
                            .launchGrimGhostHand(tool.index(), modeSelect, blockState)
                            .run();
                }
            }
            if (ServerFeature.INSTANCE.attributeSwap.get()) {
                // if not, and attributeSwap, then predict with attributeSwap = false to predict the future attribute
                // change
                tool = mineExtra.getGhostHandMiningTool(blockState, false, useGhostHand);
                if (tool.index() != InventoryUtils.getSelectedSlot()) {
                    float progressPrediction = predictCurrentMiningProgressWithTool(
                            tool.val(), currentMiningTicks + extraTicks + 1, false);
                    float progressPrePrediction =
                            predictCurrentMiningProgressWithTool(tool.val(), currentMiningTicks + extraTicks, false);
                    MineExtra.INSTANCE.submitProgress(progressPrePrediction);
                    if (mineExtra.shouldExecuteFastBreak(progressPrediction)) {
                        Runnable fastBreakGhostHand = InvExtra.INSTANCE.swapItemToHand(tool.index(), false, modeSelect);
                        if (fastBreakGhostHand != null) {
                            MineExtra.INSTANCE.finishMineGhostHand(fastBreakGhostHand);
                        }
                    }
                    return false;
                }
            }
        }
        return false;
    }

    // speed up with early packet when progress>0.7
    @Inject(
            method = "updateBlockBreakingProgress",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/tutorial/TutorialManager;onBlockBreaking(Lnet/minecraft/client/world/ClientWorld;Lnet/minecraft/util/math/BlockPos;Lnet/minecraft/block/BlockState;F)V",
                            ordinal = 1,
                            shift = At.Shift.AFTER),
            cancellable = true,
            locals = LocalCapture.CAPTURE_FAILSOFT)
    public void fastbreak(
            BlockPos pos,
            Direction direction,
            CallbackInfoReturnable<Boolean> cir,
            net.minecraft.block.BlockState blockState) {
        if (breakIfComplete(pos, blockState, direction)) {
            cir.setReturnValue(true);
        }
    }

    @WrapOperation(
            method = "updateBlockBreakingProgress",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayerInteractionManager;attackBlock(Lnet/minecraft/util/math/BlockPos;Lnet/minecraft/util/math/Direction;)Z"))
    private boolean fastbreakAfterAttackBlock(
            ClientPlayerInteractionManager instance, BlockPos pos, Direction direction, Operation<Boolean> original) {
        boolean attackStarted = original.call(instance, pos, direction);
        if (attackStarted
                && isCurrentlyBreaking(pos)
                && MineExtra.INSTANCE.canUseQuickMine()
                && breakIfComplete(pos, client.world.getBlockState(pos), direction)) {
            return true;
        }
        return attackStarted;
    }

    //
    // fixme: fix
    @Inject(
            method = "attackBlock",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayerInteractionManager;sendSequencedPacket(Lnet/minecraft/client/world/ClientWorld;Lnet/minecraft/client/network/SequencedPacketCreator;)V",
                            ordinal = 1,
                            shift = At.Shift.BEFORE),
            locals = LocalCapture.CAPTURE_FAILHARD,
            cancellable = true)
    public void samePositionOptimize(
            BlockPos pos, Direction direction, CallbackInfoReturnable<Boolean> cir, BlockState blockState) {
        // remove the flag, can work even if fastbreak off
        MineExtra mineExtra = MineExtra.INSTANCE;
        if (mineExtra.optimizeOneBlock.get()) {

            if (Objects.equals(pos, currentBreakingPos)) {

                if (!mineExtra.shouldExecuteOptimizeOneBlock()) {
                    return;
                }
                continueSameBlockMining(pos, direction);
                cir.setReturnValue(true);
            } else {
                float predictedProgress = getCurrentMiningProgress(null);
                if (mineExtra.shouldTryDoubleBreak(predictedProgress) && mineExtra.doubleBreakVanilla.get()) {
                    if (sendFailBreakCurrentPos(direction)) {
                        if (mineExtra.doubleBreakVanillaConsiderCooldown.get()
                                && MineExtra.INSTANCE.getOptimMiningPacketCooldown(1) > 0) {
                            this.blockBreakingCooldown = MineExtra.INSTANCE.getOptimMiningPacketCooldown(1);
                            cir.setReturnValue(true);
                        }
                        if (!mineExtra.doubleBreakMultiBreakTick.get()) {
                            cir.setReturnValue(true);
                        }
                    }
                }
            }
        }
    }

    @WrapOperation(
            method = "cancelBlockBreaking",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayNetworkHandler;sendPacket(Lnet/minecraft/network/packet/Packet;)V"))
    private void onDoubleBreak(ClientPlayNetworkHandler instance, Packet packet, Operation<Void> original) {

        if (!MineExtra.INSTANCE.optimizeOneBlock.get() && MineExtra.INSTANCE.doubleBreakVanilla.get()) {
            // we make optimizeOneBlockMine delay its destroy packet to changing the currentPosition in method
            // sameBlockOptimize
            if (sendFailBreakCurrentPos(null)) {
                if (MineExtra.INSTANCE.doubleBreakVanillaConsiderCooldown.get()) {
                    this.blockBreakingCooldown = MineExtra.INSTANCE.getOptimMiningPacketCooldown(1);
                }
                return;
            }
        }
        original.call(instance, packet);
    }

    @Unique
    @Override
    public boolean sendFailBreakCurrentPos(@Nullable Direction direction) {
        if (!MineExtra.INSTANCE.canUseDoubleBreak() || !isFailBreakEmpty()) {
            return false;
        }
        if (!MineExtra.INSTANCE.doubleBreakMultiBreakTick.get()
                && MineExtra.INSTANCE.lastStartMineTick == Tasks.getTick()) {
            return false;
        }
        ClientPlayerEntity playerEntity = this.client.player;
        if (!InteractExtra.INSTANCE.isWithinInteractRange(playerEntity.getPos(), this.currentBreakingPos)) {
            return false;
        }
        BlockState state = this.client.world.getBlockState(this.currentBreakingPos);
        if (state.isAir() || state.isLiquid()) {
            return false;
        }
        float speed = WorldUtils.calcBlockBreakingDelta(state, this.client.world, currentBreakingPos);
        if (speed <= 0) {
            return false;
        }
        if (direction == null) {
            Vec3d shouldFacing = currentBreakingPos
                    .toCenterPos()
                    .subtract(MinecraftClient.getInstance().player.getEyePos());
            direction = Direction.getFacing(shouldFacing).getOpposite();
        }
        MineExtra mineExtra = MineExtra.INSTANCE;
        int extraTicks = mineExtra.canUseQuickMine() ? mineExtra.breakSpeedExtraTicks.get() : 0;
        float progress = speed * (getCurrentMiningTicks() + extraTicks);
        if (mineExtra.shouldExecuteFastBreak(progress)) {
            this.currentBreakingProgress = progress;
            DisablerManager.INSTANCE.flushACPlaceBreakQueue();
            sendBreakPacket(currentBreakingPos, direction, false);
            mineExtra.onPostStopMiningFastBreak(currentBreakingPos, speed, currentBreakingProgress);
            applyPostStopState(!mineExtra.optimizeOneBlock.get());
            return true;
        }
        int startBreakTick = mineExtra.getMiningStartTick();
        if (!commitFailBreak(currentBreakingPos, startBreakTick)) {
            return false;
        }
        sendBreakPacket(currentBreakingPos, direction, true);
        mineExtra.onPostStopMiningFastBreak(currentBreakingPos, speed, currentBreakingProgress);
        applyPostStopState(false);
        return true;
    }

    @Inject(
            method = "attackBlock",
            at =
                    @At(
                            value = "FIELD",
                            target = "Lnet/minecraft/client/network/ClientPlayerInteractionManager;breakingBlock:Z",
                            shift = At.Shift.BEFORE,
                            ordinal = 1),
            cancellable = true)
    private void onDoubleBreak2(BlockPos pos, Direction direction, CallbackInfoReturnable<Boolean> cir) {
        // conflict with optimizeOneBlock

        if (breakingBlock
                && !MineExtra.INSTANCE.optimizeOneBlock.get()
                && MineExtra.INSTANCE.doubleBreakVanilla.get()) {
            // we make optimizeOneBlockMine delay its destroy packet to check onDoubleBreakAbort() and  changing the
            // currentPosition in method sameBlockOptimize
            if (sendFailBreakCurrentPos(direction)) {
                breakingBlock = false;
                if (MineExtra.INSTANCE.doubleBreakVanillaConsiderCooldown.get()) {
                    this.blockBreakingCooldown = MineExtra.INSTANCE.getOptimMiningPacketCooldown(1);
                    if (this.blockBreakingCooldown > 0) {
                        cir.setReturnValue(false);
                        return;
                    }
                }
                if (!MineExtra.INSTANCE.doubleBreakMultiBreakTick.get()) {
                    cir.setReturnValue(false);
                    return;
                }
            }
        }
    }

    @Shadow
    protected abstract int getBlockBreakingProgress();

    @Shadow
    public abstract boolean updateBlockBreakingProgress(BlockPos pos, Direction direction);

    @Shadow
    protected abstract boolean isCurrentlyBreaking(BlockPos pos);

    @Shadow
    protected abstract void syncSelectedSlot();

    @Shadow
    protected abstract ActionResult interactBlockInternal(
            ClientPlayerEntity player, Hand hand, BlockHitResult hitResult);

    @Inject(
            method = "attackBlock",
            at =
                    @At(
                            value = "FIELD",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayerInteractionManager;blockBreakingCooldown:I",
                            shift = At.Shift.AFTER))
    public void creativeCooldownOverride(BlockPos pos, Direction direction, CallbackInfoReturnable<Boolean> cir) {
        applyPostStopState(false);
    }

    @WrapOperation(
            method = "method_41930",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/block/BlockState;calcBlockBreakingDelta(Lnet/minecraft/entity/player/PlayerEntity;Lnet/minecraft/world/BlockView;Lnet/minecraft/util/math/BlockPos;)F"))
    public float fastBreakGhostHand(
            BlockState instance,
            PlayerEntity player,
            BlockView blockView,
            BlockPos blockPos,
            Operation<Float> original) {
        if (calculateInstantBlockBreakingDeltaWithGhostHand(instance, blockPos)) {
            if (!ServerFeature.INSTANCE.attributeSwap.get()) {
                AttributeUtils.updateAttribute(player);
            }
            return WorldUtils.calcBlockBreakingDelta(instance, blockView, blockPos, player, player.getMainHandStack());
        }
        return original.call(instance, player, blockView, blockPos);
    }

    @Inject(
            method = "updateBlockBreakingProgress",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayerInteractionManager;sendSequencedPacket(Lnet/minecraft/client/world/ClientWorld;Lnet/minecraft/client/network/SequencedPacketCreator;)V",
                            ordinal = 0,
                            shift = At.Shift.AFTER))
    public void instaBreakPacketWhenUpdate(BlockPos pos, Direction direction, CallbackInfoReturnable<Boolean> cir) {
        applyPostStopState(false);
    }

    //    @Inject(method = "getReachDistance",at = @At(value = "HEAD"),cancellable = true)
    //    public void widerReachDistance(CallbackInfoReturnable<Float> cir){
    //
    //    }
    @Inject(method = "hasLimitedAttackSpeed", at = @At(value = "HEAD"), cancellable = true)
    public void cancelAttackSpeedLimit(CallbackInfoReturnable<Boolean> cir) {
        if (CombatTasks.getCombatExtra().noCooldown.get()) {
            cir.setReturnValue(false);
        }
    }

    @Inject(method = "tick", at = @At("RETURN"))
    public void onTickPost(CallbackInfo ci) {
        if (!isFailBreakEmpty() && shouldClearFailBreakBecauseInvalidState()) {
            clearActiveFailBreak();
        }
    }

    @ModifyExpressionValue(
            method = "clickSlot",
            at =
                    @At(
                            value = "FIELD",
                            target =
                                    "Lnet/minecraft/entity/player/PlayerEntity;currentScreenHandler:Lnet/minecraft/screen/ScreenHandler;"))
    public ScreenHandler onClickSlot(ScreenHandler original, @Local(argsOnly = true) PlayerEntity player) {
        return player instanceof ClientPlayerEntity clientPlayer
                ? InventoryManager.INSTANCE.getCurrentServerScreenHandler(clientPlayer)
                : original;
    }

    @Inject(method = "isCurrentlyBreaking", at = @At("HEAD"), cancellable = true)
    public void onCurrentlyBreaking(BlockPos pos, CallbackInfoReturnable<Boolean> cir) {
        // completely ignore the damage change
        cir.setReturnValue(Objects.equals(pos, currentBreakingPos)
                && ItemStackUtils.matchItemMiningAbility(this.client.player.getMainHandStack(), this.selectedStack));
    }

    @Inject(
            method = "interactItem",
            at =
                    @At(
                            value = "INVOKE",
                            target = "Lnet/minecraft/client/network/ClientPlayerInteractionManager;syncSelectedSlot()V",
                            shift = At.Shift.AFTER),
            order = -114514)
    private void onInteractPreSend(PlayerEntity player, Hand hand, CallbackInfoReturnable<ActionResult> cir) {
        LegacySnapRotManager.INSTANCE.betweenViaPacket = true;
    }

    @Inject(
            method = "interactItem",
            at =
                    @At(
                            value = "INVOKE",
                            target = "Lorg/apache/commons/lang3/mutable/MutableObject;<init>()V",
                            remap = false),
            order = 114514)
    private void onInteractPostSend(PlayerEntity player, Hand hand, CallbackInfoReturnable<ActionResult> cir) {
        LegacySnapRotManager.INSTANCE.betweenViaPacket = false;
    }

    @Override
    @Unique
    public ActionResult simulateInteractBlock(Hand hand, BlockHitResult hitResult) {
        return interactBlockInternal(this.client.player, hand, hitResult);
    }

    @Override
    @Unique
    public ActionResult simulateInteractItem(Hand hand) {
        var player = this.client.player;
        ItemStack itemStack = player.getStackInHand(hand);
        if (player.getItemCooldownManager().isCoolingDown(itemStack)) {
            return ActionResult.PASS;
        } else {
            ActionResult actionResult = itemStack.use(this.client.world, player, hand);
            // restore
            player.setStackInHand(hand, itemStack);
            return actionResult;
        }
    }
}
