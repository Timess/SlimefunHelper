package me.matl114.events.channels;

import java.util.List;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import net.minecraft.network.NetworkSide;
import net.minecraft.network.packet.Packet;

public class PacketEventChannel extends EventChannelDispatcher<Packet<?>> {
    public PacketEventChannel() {
        super((v) -> Listener.getMappedPacketClass(v.getClass()));
    }

    public EventChannel<Packet<?>> getPacketSendChannel() {
        return getChannel(Boolean.FALSE);
    }

    public EventChannel<Packet<?>> getPacketReceiveChannel() {
        return getChannel(Boolean.TRUE);
    }

    @Override
    @SuppressWarnings({"unchecked", "rawtypes"})
    protected List<EntryPoint<Event<Packet<?>>>> getEffectiveChannels(Event<Packet<?>> express) {
        var effective = super.getEffectiveChannels(express);
        if (express.context.getPacketId() == null) {
            return effective;
        }
        var directionChannel = channels.get(express.context.getPacketId().side() == NetworkSide.CLIENTBOUND);
        if (directionChannel == null || directionChannel.isEmpty()) {
            return effective;
        }
        if (effective.size() == 1) {
            return List.of((EntryPoint) directionChannel, effective.get(0));
        }
        return List.of((EntryPoint) directionChannel, effective.get(0), effective.get(1));
    }

    public <W extends Packet<?>> EventChannel<W> getChannel(Class<W> val) {
        return super.getChannel((Object) val);
    }
}
