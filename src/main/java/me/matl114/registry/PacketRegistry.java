package me.matl114.registry;

import me.matl114.registry.packet.PlayerPullBowC2SPacket;
import net.minecraft.network.NetworkSide;
import net.minecraft.network.packet.PacketType;
import net.minecraft.util.Identifier;

public class PacketRegistry {

    public static final PacketType<PlayerPullBowC2SPacket> PULL_BOW =
            new PacketType<>(NetworkSide.SERVERBOUND, Identifier.ofVanilla("pull_bow"));
}
