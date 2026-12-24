package me.matl114.hacks.modules.mine;

import com.google.common.util.concurrent.Runnables;
import it.unimi.dsi.fastutil.ints.Int2ObjectMap;
import it.unimi.dsi.fastutil.ints.Int2ObjectOpenHashMap;
import java.util.*;
import me.matl114.accessors.access.PendingUpdateManagerAccess;
import me.matl114.accessors.events.ClientPlayerInteractionManagerAccess;
import me.matl114.accessors.hacks.PlayerInteractionAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.events.impl.UseItem;
import me.matl114.events.impl.UseItemOnBlock;
import me.matl114.hacks.InteractionTasks;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.modules.interact.Interact;
import me.matl114.hacks.modules.inv.InvExtra;
import me.matl114.hacks.modules.move.LegacySnapRotManager;
import me.matl114.hacks.modules.move.PlayerStateManager;
import me.matl114.hacks.modules.task.DisablerManager;
import me.matl114.hacks.modules.task.ServerFeature;
import me.matl114.hacks.utils.NetworkUtils;
import me.matl114.hacks.utils.enums.FakeBlockMode;
import me.matl114.hacks.utils.enums.GhostHandMode;
import me.matl114.hacks.utils.enums.LegalInteractMode;
import me.matl114.hooks.ViaFabricPlusHooks;
import me.matl114.utils.InventoryUtils;
import me.matl114.utils.collections.IndexEntry;
import net.minecraft.block.BlockState;
import net.minecraft.block.Blocks;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.client.network.PendingUpdateManager;
import net.minecraft.item.ItemStack;
import net.minecraft.network.packet.c2s.play.PlayerActionC2SPacket;
import net.minecraft.network.packet.c2s.play.PlayerInteractBlockC2SPacket;
import net.minecraft.network.packet.c2s.play.PlayerInteractItemC2SPacket;
import net.minecraft.network.packet.s2c.play.PlayerActionResponseS2CPacket;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Direction;
import org.apache.commons.lang3.mutable.MutableObject;

public class FakeBlockManager extends BaseModule {
    public static FakeBlockManager INSTANCE;

    public FakeBlockManager() {
        super("FakeBlockManager");
        INSTANCE = this;
    }

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(Listener.getPlayerRespawnPoint(), this::onWorldSwitch);
        registerListener(
                Listener.getPacketPostHandlePoint().getChannel(PlayerActionResponseS2CPacket.class), this::onBlockACK);
    }

    final Int2ObjectOpenHashMap<BlockPos> fakeMiningBlocks = new Int2ObjectOpenHashMap<>(4);
    final List<IndexEntry<BlockPos>> fakePlaceOrUseBlocks = new ArrayList<>(4);
    final Set<BlockPos> permanentFakeMiningBlocks = new HashSet<>();

    public void onWorldSwitch(Event<ClientPlayerEntity> event) {
        fakeMiningBlocks.clear();
    }

    public void addFakeCompensateState(BlockPos pos) {
        addFakeCompensateState(pos, false);
    }

    public void addFakeCompensateState(BlockPos pos, boolean force) {
        if (!force && fakeMiningBlocks.containsValue(pos)) {
            return;
        }
        boolean isInstantBreak = preBreak(pos);
        if (!isInstantBreak) {
            Direction direction = Direction.getFacing(mc.player.getEyePos().subtract(pos.toCenterPos()));
            int seq = NetworkUtils.generateNextSequence();
            mc.getNetworkHandler()
                    .sendPacket(new PlayerActionC2SPacket(
                            PlayerActionC2SPacket.Action.STOP_DESTROY_BLOCK, pos, direction, seq));
            BlockPos pos2 = fakeMiningBlocks.put(seq, pos);
            if (pos2 != null) {
                permanentFakeMiningBlocks.add(pos2);
            }
        }
    }

    public void addCompensateState(BlockPos pos) {
        addCompensateState(pos, false);
    }

    public void addCompensateState(BlockPos pos, boolean force) {
        if (!force && fakeMiningBlocks.containsValue(pos)) {
            return;
        }
        boolean isInstantBreak = preBreak(pos);
        if (!isInstantBreak) {
            Direction direction = Direction.getFacing(mc.player.getEyePos().subtract(pos.toCenterPos()));
            mc.interactionManager.sendSequencedPacket(mc.world, (seq) -> {
                mc.world.setBlockState(pos, Blocks.AIR.getDefaultState(), 11);
                BlockPos pos2 = fakeMiningBlocks.put(seq, pos);
                if (pos2 != null) {
                    permanentFakeMiningBlocks.add(pos2);
                }
                return new PlayerActionC2SPacket(PlayerActionC2SPacket.Action.STOP_DESTROY_BLOCK, pos, direction, seq);
            });
        }
    }

    private boolean preBreak(BlockPos pos) {
        Direction direction = Direction.getFacing(mc.player.getEyePos().subtract(pos.toCenterPos()));
        boolean isInstantBreak = false;
        if (DisablerManager.INSTANCE.needBreakStart.get()
                || Objects.equals(
                        PlayerInteractionAccess.of(mc.interactionManager).getCurrentMiningPos(),
                        new BlockPos(-1, -1, -1))) {
            BlockState state = mc.world.getBlockState(pos);
            if (!state.isAir()) {
                isInstantBreak = PlayerInteractionAccess.of(mc.interactionManager)
                        .sendStartBreakPacket(pos, direction, Optional.empty());
            }
        }
        return isInstantBreak;
    }

    public static final FakeBlockMode DEFAULT_FAKE_BLOCK_MODE = FakeBlockMode.INV_SWAP;

    private static LegalInteractMode defaultInteractMode() {
        return Interact.INSTANCE.blockMode.get();
    }

    private static boolean defaultAirPlace() {
        return Interact.INSTANCE.blockPlaceOption.get().airPlace();
    }

    public void placeCompensateState(
            BlockHitResult hitResult, Hand hand, IndexEntry<ItemStack> entry, FakeBlockMode mode) {
        if (mode == FakeBlockMode.INV_SWAP) {
            placeCustomizedInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, rr);
                    },
                    hitResult,
                    hand);
        } else {
            placeSimpleInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, rr);
                    },
                    hitResult,
                    hand);
        }
    }

    public void placeFakeCompensateState(
            BlockHitResult hitResult, Hand hand, IndexEntry<ItemStack> entry, FakeBlockMode mode) {
        if (mode == FakeBlockMode.INV_SWAP) {
            placeCustomizedInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, Runnables.doNothing());
                    },
                    hitResult,
                    hand);
        } else {
            placeSimpleInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, Runnables.doNothing());
                    },
                    hitResult,
                    hand);
        }
    }

    public void useCompensateState(Hand hand, float yaw, float pitch, IndexEntry<ItemStack> entry, FakeBlockMode mode) {
        if (mode == FakeBlockMode.INV_SWAP) {
            useCustomizedInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, rr);
                    },
                    hand,
                    yaw,
                    pitch);
        } else {
            useSimpleInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, rr);
                    },
                    hand,
                    yaw,
                    pitch);
        }
    }

    public void useFakeCompensateState(
            Hand hand, float yaw, float pitch, IndexEntry<ItemStack> entry, FakeBlockMode mode) {
        if (mode == FakeBlockMode.INV_SWAP) {
            useCustomizedInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, Runnables.doNothing());
                    },
                    hand,
                    yaw,
                    pitch);
        } else {
            useSimpleInternal(
                    (rr) -> {
                        return executeFakePlaceMode(hand, entry, mode, Runnables.doNothing());
                    },
                    hand,
                    yaw,
                    pitch);
        }
    }

    public Runnable executeFakePlaceMode(
            Hand hand, IndexEntry<ItemStack> entry, FakeBlockMode mode, Runnable simulatePlace) {
        switch (mode) {
            case INV_SWAP -> {
                if (entry.index() != (hand == Hand.MAIN_HAND ? InventoryUtils.getSelectedSlot() : 40)) {
                    return () -> {
                        Runnable callback;
                        callback = InvExtra.INSTANCE.swapItemToHand(
                                entry.index(), hand == Hand.OFF_HAND, GhostHandMode.INV_SWAP);
                        simulatePlace.run();
                        DisablerManager.INSTANCE.flushACPlaceQueue();
                        callback.run();
                    };
                } else {
                    return () -> {
                        Runnable callback;
                        simulatePlace.run();
                        callback = InvExtra.INSTANCE.swapItemToHand(
                                entry.index(), hand == Hand.MAIN_HAND, GhostHandMode.INV_SWAP);
                        DisablerManager.INSTANCE.flushACPlaceQueue();
                        callback.run();
                    };
                }
            }
            case OFFHAND_SWAP -> {
                Runnable callback;
                callback = InvExtra.INSTANCE.swapItemToHand(entry.index(), hand == Hand.OFF_HAND);
                mc.getNetworkHandler()
                        .sendPacket(new PlayerActionC2SPacket(
                                PlayerActionC2SPacket.Action.SWAP_ITEM_WITH_OFFHAND, BlockPos.ORIGIN, Direction.DOWN));
                simulatePlace.run();
                return () -> {
                    mc.getNetworkHandler()
                            .sendPacket(new PlayerActionC2SPacket(
                                    PlayerActionC2SPacket.Action.SWAP_ITEM_WITH_OFFHAND,
                                    BlockPos.ORIGIN,
                                    Direction.DOWN));
                    callback.run();
                    DisablerManager.INSTANCE.flushACPlaceQueue();
                };
            }
            case OVER_INTERACT -> {
                for (var i = PlayerStateManager.INSTANCE.getInteractPacketCount();
                        i < ServerFeature.INSTANCE.interactPacketLimit.get();
                        ++i) {
                    InteractionTasks.interactItem(
                            hand == Hand.MAIN_HAND ? Hand.OFF_HAND : Hand.MAIN_HAND,
                            PlayerStateManager.INSTANCE.lastPitch,
                            PlayerStateManager.INSTANCE.lastYaw);
                }
                simulatePlace.run();
            }
        }
        return Runnables.doNothing();
    }

    private ActionResult placeSimpleInternal(PlaceHandler handler, BlockHitResult hitResult, Hand hand) {
        MutableObject<ActionResult> result = new MutableObject<>(ActionResult.PASS);
        handler.swapAndSimulate(() -> {
            result.setValue(InteractionTasks.interactBlock(hand, hitResult));
        });
        return result.getValue();
    }

    private ActionResult placeCustomizedInternal(PlaceHandler handler, BlockHitResult hitResult, Hand hand) {
        MutableObject<ActionResult> result = new MutableObject<>(ActionResult.PASS);
        ItemStack currentStack = mc.player.getStackInHand(hand);
        Event<UseItemOnBlock> blockHitResultEvent = new Event<>(
                new UseItemOnBlock(hitResult, ActionResult.SUCCESS, Optional.empty(), hand, currentStack), true, false);
        Listener.getPrePlayerUseItemAtBlock().handleValue(blockHitResultEvent);
        if (blockHitResultEvent.isCancelled()) {
            return blockHitResultEvent.context.actionResult();
        } else {
            hitResult = blockHitResultEvent.context.hitResult();
        }
        BlockHitResult finalHitResult = hitResult;

        int pendingSequence;
        MutableObject<ItemStack> stackCopy =
                new MutableObject<>(mc.player.getStackInHand(hand).copy());
        try (PendingUpdateManager pendingUpdateManager =
                mc.world.getPendingUpdateManager().incrementSequence()) {
            pendingSequence = pendingUpdateManager.getSequence();

            Runnable callback = handler.swapAndSimulate(() -> {
                stackCopy.setValue(mc.player.getStackInHand(hand).copy());
                ActionResult result2 = ClientPlayerInteractionManagerAccess.of(mc.interactionManager)
                        .simulateInteractBlock(hand, finalHitResult);
                result.setValue(result2);
            });
            PlayerInteractionAccess.of(mc.interactionManager).syncSelectedHotbar(InventoryUtils.getSelectedSlot());
            mc.getNetworkHandler().sendPacket(new PlayerInteractBlockC2SPacket(hand, finalHitResult, pendingSequence));
            callback.run();
        }
        Event<UseItemOnBlock> eventResult = new Event<>(
                new UseItemOnBlock(finalHitResult, result.getValue(), Optional.empty(), hand, stackCopy.getValue()),
                false,
                false);
        Listener.getPostPlayerUseItemOnBlock().handleValue(eventResult);
        result.setValue(eventResult.context.actionResult());
        for (var re : PendingUpdateManagerAccess.of(mc.world.getPendingUpdateManager())
                .getPendingBlockStates(pendingSequence)
                .keySet()) {
            fakePlaceOrUseBlocks.add(new IndexEntry<>(pendingSequence, re));
        }
        return result.getValue();
    }

    private ActionResult useSimpleInternal(PlaceHandler handler, Hand hand, float yaw, float pitch) {
        MutableObject<ActionResult> result = new MutableObject<>(ActionResult.PASS);
        handler.swapAndSimulate(() -> {
            result.setValue(InteractionTasks.interactItem(hand, pitch, yaw));
        });
        return result.getValue();
    }

    private ActionResult useCustomizedInternal(PlaceHandler handler, Hand hand, float yaw, float pitch) {
        MutableObject<ActionResult> result = new MutableObject<>(ActionResult.PASS);
        ItemStack currentStack = mc.player.getStackInHand(hand);
        Event<UseItem> blockHitResultEvent =
                new Event<>(new UseItem(ActionResult.SUCCESS, hand, currentStack), true, false);
        Listener.getPrePlayerUseItem().handleValue(blockHitResultEvent);
        if (blockHitResultEvent.isCancelled()) {
            return blockHitResultEvent.context.actionResult();
        }

        int pendingSequence;
        MutableObject<ItemStack> stackCopy =
                new MutableObject<>(mc.player.getStackInHand(hand).copy());
        try (PendingUpdateManager pendingUpdateManager =
                mc.world.getPendingUpdateManager().incrementSequence()) {
            pendingSequence = pendingUpdateManager.getSequence();

            Runnable callback = handler.swapAndSimulate(() -> {
                stackCopy.setValue(mc.player.getStackInHand(hand).copy());
                ActionResult result2 = ClientPlayerInteractionManagerAccess.of(mc.interactionManager)
                        .simulateInteractItem(hand);
                result.setValue(result2);
            });
            PlayerInteractionAccess.of(mc.interactionManager).syncSelectedHotbar(InventoryUtils.getSelectedSlot());
            if (ViaFabricPlusHooks.isSupportDupRot()) {
                LegacySnapRotManager.INSTANCE.snapAt(pitch, yaw, true);
            }
            mc.getNetworkHandler().sendPacket(new PlayerInteractItemC2SPacket(hand, pendingSequence, yaw, pitch));
            callback.run();
        }
        Event<UseItem> eventResult =
                new Event<>(new UseItem(result.getValue(), hand, stackCopy.getValue()), false, false);
        Listener.getPostPlayerUseItem().handleValue(eventResult);
        result.setValue(eventResult.context.actionResult());
        for (var re : PendingUpdateManagerAccess.of(mc.world.getPendingUpdateManager())
                .getPendingBlockStates(pendingSequence)
                .keySet()) {
            fakePlaceOrUseBlocks.add(new IndexEntry<>(pendingSequence, re));
        }
        return result.getValue();
    }

    public boolean isCurrentlyFakeState(BlockPos pos) {
        return fakeMiningBlocks.containsValue(pos);
    }

    public void addPermanentFakeCompensateState(BlockPos pos) {
        // todo
        // howto: send two packet with same sequence, the first one will be permanent fake state
    }
    // 交互不能产生假方块， see ACK
    // 交互可以产生假方块? 但是不能产生BlockUpdate

    public void onBlockACK(Event<PlayerActionResponseS2CPacket> event) {
        if (!fakeMiningBlocks.isEmpty()) {
            int prediction = event.context.sequence();
            for (Iterator<Int2ObjectMap.Entry<BlockPos>> it =
                            fakeMiningBlocks.int2ObjectEntrySet().iterator();
                    it.hasNext(); ) {
                var iter = it.next();
                if (iter.getIntKey() <= prediction) {
                    it.remove();
                }
            }
        }
        // if (!fakePlacingBlocks.isEmpty()) {}
    }

    public interface PlaceHandler {
        public Runnable swapAndSimulate(Runnable placeSimulator);
    }
}
