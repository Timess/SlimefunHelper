package me.matl114.registry.packet;

import me.matl114.registry.PacketRegistry;
import net.minecraft.network.listener.ServerPlayPacketListener;
import net.minecraft.network.packet.Packet;
import net.minecraft.network.packet.PacketType;

public class PlayerPullBowC2SPacket implements Packet<ServerPlayPacketListener> {
    @Override
    public PacketType<? extends Packet<ServerPlayPacketListener>> getPacketId() {
        return PacketRegistry.PULL_BOW;
    }

    @Override
    public void apply(ServerPlayPacketListener listener) {
        throw new UnsupportedOperationException("棍木");
    }
}
