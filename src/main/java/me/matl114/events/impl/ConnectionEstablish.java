package me.matl114.events.impl;

import net.minecraft.network.ClientConnection;
import net.minecraft.network.listener.ClientPacketListener;
import net.minecraft.network.packet.c2s.handshake.ConnectionIntent;

/**
 * 客户端发起连接：ClientConnection 调用 connect 发出握手时广播，包括服务器列表 ping（STATUS）。
 *
 * @param intent 握手包里的 intent：STATUS 是服务器列表 ping，LOGIN / TRANSFER 是要进入游戏的连接
 * @param prePlayStateListener 进入 PLAY 之前使用的监听器
 */
public record ConnectionEstablish(
        ClientConnection connection,
        String address,
        int port,
        ConnectionIntent intent,
        ClientPacketListener prePlayStateListener) {
    /** 是否是要进入游戏的连接（LOGIN 或 TRANSFER），不是服务器列表 ping。 */
    public boolean isJoiningGame() {
        return intent == ConnectionIntent.LOGIN || intent == ConnectionIntent.TRANSFER;
    }
}
