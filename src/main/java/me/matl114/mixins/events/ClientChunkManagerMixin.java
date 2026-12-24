package me.matl114.mixins.events;

import com.llamalad7.mixinextras.sugar.Local;
import java.util.Map;
import java.util.function.Consumer;
import me.matl114.events.Listener;
import net.minecraft.client.world.ClientChunkManager;
import net.minecraft.network.PacketByteBuf;
import net.minecraft.network.packet.s2c.play.ChunkData;
import net.minecraft.world.Heightmap;
import net.minecraft.world.chunk.WorldChunk;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(ClientChunkManager.class)
public class ClientChunkManagerMixin {

    @Inject(
            method = "loadChunkFromPacket",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/world/ClientWorld;resetChunkColor(Lnet/minecraft/util/math/ChunkPos;)V",
                            shift = At.Shift.BEFORE))
    private void postChunkPacketDataEvent(
            int chunkX,
            int chunkZ,
            PacketByteBuf packetData,
            Map<Heightmap.Type, long[]> heightmaps,
            Consumer<ChunkData.BlockEntityVisitor> blockEntityConsumer,
            CallbackInfoReturnable<WorldChunk> callback,
            @Local WorldChunk chunk) {
        Listener.getClientChunkCacheReplaceWithPacketDataEvent().broadcast(chunk);
    }
}
