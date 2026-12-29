package me.matl114.hacks.utils.move.elytra;

import lombok.Getter;
import me.matl114.events.PacketManager;
import me.matl114.events.packets.PacketQueueStatus;
import me.matl114.events.packets.PacketStorage;
import me.matl114.events.packets.PacketStorageRecvImpl;
import me.matl114.hacks.modules.move.ElytraExtra;
import me.matl114.hacks.utils.transaction.TransactionDelayManager;
import me.matl114.versioned.api.VDataFlag;
import net.minecraft.entity.EntityStatuses;
import net.minecraft.network.packet.Packet;
import net.minecraft.network.packet.s2c.play.BundleS2CPacket;
import net.minecraft.network.packet.s2c.play.EntityStatusS2CPacket;
import net.minecraft.network.packet.s2c.play.EntityTrackerUpdateS2CPacket;

/** 延后服务端的停飞同步（fall-flying 变为 false 的 metadata），由 {@link ElytraExtra} 持有。只在滑翔时进入延后，触发图腾、断线或重生时强制放行。 */
public class ElytraDelayResetManager extends TransactionDelayManager<ElytraDelayResetManager> {
    private final ElytraExtra extra;

    /** 延后期间是否扣下了烟花移除包，任意线程可读。 */
    @Getter
    private volatile boolean fireworkRemovalHeld;

    public ElytraDelayResetManager(ElytraExtra extra) {
        this.extra = extra;
    }

    // only a true -> false transition is a glide reset
    @Override
    protected boolean canEnterDelay() {
        return mc.player.isFallFlying();
    }

    // 10ms isn't a big deal
    @Override
    protected long getPeekDelayNs() {
        return 10_000_000L;
    }

    // Grim 一定会在玩家自己的停飞 metadata 前发 ping
    @Override
    protected boolean shouldAddPingPacket() {
        return true;
    }

    @Override
    protected boolean isKeyPacket(Packet<?> packet) {
        return Boolean.FALSE.equals(readGlideFlag(packet, mc.player.getId()));
    }

    @Override
    protected boolean shouldForceDelay(PacketStorage.Recv storage) {
        return super.shouldForceDelay(storage)
                || isTotemPop(storage)
                || PacketManager.isDisconnectOrRespawn(storage.packetType());
    }

    private static boolean isTotemPop(PacketStorage.Recv storage) {
        return storage instanceof PacketStorageRecvImpl impl
                && impl.packet() instanceof EntityStatusS2CPacket status
                && status.getStatus() == EntityStatuses.USE_TOTEM_OF_UNDYING
                && status.getEntity(mc.world) == mc.player;
    }

    @Override
    protected void onHoldPacket(PacketStorage.Recv storage, Packet<?> packet) {
        if (storage.getStatus() == PacketQueueStatus.FLUSH && extra.containsFireworkRemoval(packet)) {
            fireworkRemovalHeld = true;
        }
    }

    @Override
    protected void onDelayEnd() {
        fireworkRemovalHeld = false;
    }

    // 包里玩家最终的滑翔标志，没有时为 null
    private static Boolean readGlideFlag(Packet<?> packet, int playerId) {
        Boolean flag = null;
        if (packet instanceof EntityTrackerUpdateS2CPacket update && update.id() == playerId) {
            for (var entry : update.trackedValues()) {
                if (entry.id() == VDataFlag.ID_FLAGS && entry.value() instanceof Byte flags) {
                    flag = (flags & (1 << VDataFlag.FALL_FLYING_FLAG_INDEX)) != 0;
                }
            }
        } else if (packet instanceof BundleS2CPacket bundle) {
            for (var child : bundle.getPackets()) {
                Boolean childFlag = readGlideFlag(child, playerId);
                if (childFlag != null) flag = childFlag;
            }
        }
        return flag;
    }
}
