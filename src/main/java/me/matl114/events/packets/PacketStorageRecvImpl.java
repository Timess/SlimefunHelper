package me.matl114.events.packets;

import java.util.function.Consumer;
import net.minecraft.network.ClientConnection;
import net.minecraft.network.packet.Packet;
import net.minecraft.network.packet.PacketType;

public class PacketStorageRecvImpl implements PacketStorage.Recv {
    private final Packet<?> packet;
    private final long timestampNanos;
    private final ClientConnection connection;
    // 处理包的原始操作，由调用方注入（例如 WrapOperation 的 original.call）
    private final Consumer<Packet<?>> callback;
    private PacketQueueStatus status = PacketQueueStatus.FLUSH;

    public PacketStorageRecvImpl(
            Packet<?> packet, long timestampNanos, ClientConnection connection, Consumer<Packet<?>> callback) {
        this.packet = packet;
        this.timestampNanos = timestampNanos;
        this.connection = connection;
        this.callback = callback;
    }

    public Packet<?> packet() {
        return packet;
    }

    @Override
    public long timestampNanos() {
        return timestampNanos;
    }

    public ClientConnection connection() {
        return connection;
    }

    public Consumer<Packet<?>> callback() {
        return callback;
    }

    @Override
    public PacketType<?> packetType() {
        return packet.getPacketId();
    }

    @Override
    public PacketQueueStatus getStatus() {
        return status;
    }

    @Override
    public void setStatus(PacketQueueStatus status) {
        this.status = status;
    }

    @Override
    public void handle() {
        try {
            callback.accept(packet);
        } catch (Throwable throwable) {
        }
    }

    @Override
    public String toString() {
        return "PacketStorageRecvImpl{packet=" + packet + ", timestampNanos=" + timestampNanos + ", status=" + status
                + "}";
    }
}
