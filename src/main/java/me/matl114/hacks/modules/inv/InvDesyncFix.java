package me.matl114.hacks.modules.inv;

import me.matl114.accessors.access.PlayerInteractItemC2SPacketAccess;
import me.matl114.accessors.events.LivingEntityAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.events.PacketManager;
import me.matl114.hacks.InvTasks;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.modules.mine.MineExtra;
import me.matl114.hacks.utils.InteractUtils;
import me.matl114.managers.Configs;
import me.matl114.managers.config.FlagRef;
import me.matl114.managers.config.KeyBindRef;
import me.matl114.managers.input.MultiKeyBind;
import net.minecraft.entity.EntityStatuses;
import net.minecraft.item.ItemStack;
import net.minecraft.network.packet.c2s.play.PlayerActionC2SPacket;
import net.minecraft.network.packet.c2s.play.PlayerInteractItemC2SPacket;
import net.minecraft.network.packet.s2c.play.EntityStatusS2CPacket;
import net.minecraft.network.packet.s2c.play.InventoryS2CPacket;
import net.minecraft.network.packet.s2c.play.ScreenHandlerSlotUpdateS2CPacket;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.util.Hand;

public class InvDesyncFix extends BaseModule {
    public InvDesyncFix() {
        super("InvDesyncFix");
        bindFlag(enable);
    }

    public final ModulePath root = makePath(Configs.INV_CONFIG, "inventory-desync-fix");

    public final FlagRef enable = flagBuilder(root.addEnable()).build();

    public final KeyBindRef hotkey =
            toggleHotkey(root.addHotkey(), new MultiKeyBind(), root.addEnable()).build();

    public final FlagRef useItemFix = flagBuilder(root.add("use-item")).build();

    public final FlagRef useItemFix2 = flagBuilder(root.add("use-item-fix")).build();

    public final FlagRef finishUseFix = flagBuilder(root.add("finish-use")).build();

    public final FlagRef finishMineFix = flagBuilder(root.add("finish-mine")).build();

    public final FlagRef totemFix = flagBuilder(root.add("totem-fix")).build();

    public final FlagRef fastSync = flagBuilder(root.add("fast-sync")).build();

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(
                Listener.getPacketPoint().getChannel(PlayerInteractItemC2SPacket.class),
                this::onUseItem,
                Integer.MAX_VALUE - 10);
        registerListener(
                Listener.getPacketPoint().getChannel(PlayerActionC2SPacket.class),
                this::onFinishMine,
                Integer.MAX_VALUE - 10);
        registerListener(
                Listener.getPacketPoint().getChannel(ScreenHandlerSlotUpdateS2CPacket.class),
                this::fastAsyncUpdateRevision);
        registerListener(
                Listener.getPacketPoint().getChannel(InventoryS2CPacket.class), this::fastAsyncUpdateRevision2);
        registerListener(Listener.getPacketPoint().getChannel(EntityStatusS2CPacket.class), this::onStatusConsumed);
    }

    private void nextRevision() {
        var serverHandler = InvTasks.getCurrentHandler();
        serverHandler.nextRevision();
    }

    /** 把当前界面的 revision 偏移 {@code offset}，与服务端不一致时，下一次点击会让服务端重发整个界面。 */
    public static void makeDesync(int offset) {
        var serverHandler = InvTasks.getCurrentHandler();
        serverHandler.revision = (serverHandler.revision + offset) & 32767;
    }

    public void onUseItem(Event<PlayerInteractItemC2SPacket> event) {
        if (checkNull()) return;
        if (event.isCancelled()) return;
        if (enable.get()
                && (useItemFix.get() || useItemFix2.get())
                && !LivingEntityAccess.of(mc.player).isTrackedUsingItem()) {
            Hand hand = event.context.getHand();
            ItemStack stack =
                    PlayerInteractItemC2SPacketAccess.of(event.context).getItemStack();
            ItemStack currentStack = mc.player.getStackInHand(hand);
            if (!ItemStack.areEqual(stack, currentStack)
                    || InteractUtils.isInteractItemAcceptable(mc.world, mc.player, stack)) {
                PacketManager.schedulePostScheduleCallback(
                        event.context, useItemFix.get() ? this::nextRevision : () -> makeDesync(-2));
            }
        }
    }

    /** The server damages the tool when a block breaks: on STOP, or already on START for an instant break. */
    private void onFinishMine(Event<PlayerActionC2SPacket> event) {
        if (checkNull() || event.isCancelled()) return;
        if (!enable.get() || !finishMineFix.get()) return;
        boolean finished =
                switch (event.context.getAction()) {
                        // the server ignores a STOP for any other block, e.g. the ones of FakeBlockManager
                    case STOP_DESTROY_BLOCK -> MineExtra.INSTANCE.isCurrentMiningPos(event.context.getPos());
                    case START_DESTROY_BLOCK -> MineExtra.isInstantBreak(event.context);
                    default -> false;
                };
        if (finished) {
            PacketManager.schedulePostScheduleCallback(event.context, () -> makeDesync(-2));
        }
    }

    private void onStatusConsumed(Event<EntityStatusS2CPacket> event) {
        if (checkNull()) return;
        if (enable.get() && event.context.getEntity(mc.world) == mc.player) {
            if (event.context.getStatus() == EntityStatuses.CONSUME_ITEM && finishUseFix.get()) {
                // abort revision, force desync
                // fix grim shit.
                makeDesync(-2);
            }
            if (event.context.getStatus() == EntityStatuses.USE_TOTEM_OF_UNDYING && totemFix.get()) {
                makeDesync(-2);
            }
        }
    }

    public void fastAsyncUpdateRevision(Event<ScreenHandlerSlotUpdateS2CPacket> eventUpdate) {
        if (checkNull()) return;
        int syncId = eventUpdate.context.getSyncId();
        if (enable.get()
                && fastSync.get()
                && mc.interactionManager.getCurrentGameMode().isSurvivalLike()) {
            if (syncId == 0) {
                syncPlayerInventoryRevision(eventUpdate.context.getRevision());
            } else {
                ScreenHandler handler = InvTasks.getCurrentHandler();
                if (handler.syncId == syncId) {
                    handler.revision = eventUpdate.context.getRevision();
                }
            }
        }
    }

    public void fastAsyncUpdateRevision2(Event<InventoryS2CPacket> eventUpdate) {
        if (checkNull()) return;
        int syncId = eventUpdate.context.syncId();
        if (enable.get()
                && fastSync.get()
                && mc.interactionManager.getCurrentGameMode().isSurvivalLike()) {
            if (syncId == 0) {
                syncPlayerInventoryRevision(eventUpdate.context.revision());
            } else {
                ScreenHandler handler = InvTasks.getCurrentHandler();
                if (handler.syncId == syncId) {
                    handler.revision = eventUpdate.context.revision();
                }
            }
        }
    }

    public int playerInventoryRevisionManage = 0;

    public void syncPlayerInventoryRevision(int revision) {
        if (playerInventoryRevisionManage < 0) {
            playerInventoryRevisionManage = revision;
        } else {
            int abs = Math.abs(playerInventoryRevisionManage - revision);
            if (abs > 20) {
                playerInventoryRevisionManage = revision;
            } else {
                if (playerInventoryRevisionManage < revision) {
                    playerInventoryRevisionManage = revision;
                }
            }
        }
    }
}
