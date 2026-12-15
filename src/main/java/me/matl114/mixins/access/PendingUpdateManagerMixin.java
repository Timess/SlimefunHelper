package me.matl114.mixins.access;

import it.unimi.dsi.fastutil.longs.Long2ObjectOpenHashMap;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import me.matl114.accessors.access.PendingUpdateManagerAccess;
import me.matl114.utils.collections.IndexEntry;
import net.fabricmc.api.EnvType;
import net.fabricmc.api.Environment;
import net.minecraft.block.BlockState;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.client.network.PendingUpdateManager;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.util.math.BlockPos;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Environment(EnvType.CLIENT)
@Mixin(PendingUpdateManager.class)
public abstract class PendingUpdateManagerMixin implements PendingUpdateManagerAccess {

    @Shadow
    @Final
    private Long2ObjectOpenHashMap<PendingUpdateManager.PendingUpdate> blockPosToPendingUpdate;

    @Shadow
    private int sequence;

    @Shadow
    private boolean pendingSequence;

    /**
     * 位置 -> 该位置每个预测 sequence 的 pending（sequence 升序，每个 sequence 一条），
     * blockState 为这个 sequence 第一次改动之前的状态。与原版条目一一对应：原版条目的 sequence 恒为表中最后一条的 sequence。
     */
    @Unique
    private final Long2ObjectOpenHashMap<List<PendingUpdateManager.PendingUpdate>> sequencePendings =
            new Long2ObjectOpenHashMap<>();

    @Inject(method = "addPendingUpdate", at = @At("HEAD"))
    private void recordSequencePending(BlockPos pos, BlockState state, ClientPlayerEntity player, CallbackInfo ci) {
        List<PendingUpdateManager.PendingUpdate> pendings =
                sequencePendings.computeIfAbsent(pos.asLong(), key -> new ArrayList<>());
        // <pos, seq> 唯一：同一 sequence 只记第一次改动之前的状态；按 sequence 升序插入
        int index = pendings.size();
        while (index > 0 && pendings.get(index - 1).sequence >= this.sequence) {
            if (pendings.get(index - 1).sequence == this.sequence) {
                return;
            }
            index--;
        }
        pendings.add(index, new PendingUpdateManager.PendingUpdate(this.sequence, state, player.getPos()));
    }

    /**
     * 有 pending 时收到服务端方块更新：原版用它覆盖唯一一条记录的状态，作为最早 pending 之前的基准。
     * 这里同样只覆盖最早一条的状态，不新增条目，保持 <pos, seq> 唯一。
     */
    @Inject(method = "hasPendingUpdate", at = @At("HEAD"))
    private void updateSequencePending(BlockPos pos, BlockState state, CallbackInfoReturnable<Boolean> cir) {
        List<PendingUpdateManager.PendingUpdate> pendings = sequencePendings.get(pos.asLong());
        if (pendings != null && !pendings.isEmpty() && blockPosToPendingUpdate.containsKey(pos.asLong())) {
            pendings.getFirst().blockState = state;
        }
    }

    /** 与原版一致：已确认的 sequence 不再 pending。 */
    @Inject(method = "processPendingUpdates", at = @At("HEAD"))
    private void dropProcessedPendings(int maxProcessableSequence, ClientWorld world, CallbackInfo ci) {
        var iterator = sequencePendings.values().iterator();
        while (iterator.hasNext()) {
            List<PendingUpdateManager.PendingUpdate> pendings = iterator.next();
            pendings.removeIf(pending -> pending.sequence <= maxProcessableSequence);
            if (pendings.isEmpty()) {
                iterator.remove();
            }
        }
    }

    /** 该位置 sequence 不小于 {@code sequenceNumber} 的最早一条，即 {@code sequenceNumber} 预测之前的状态。 */
    @Unique
    private static PendingUpdateManager.PendingUpdate firstPendingFrom(
            List<PendingUpdateManager.PendingUpdate> pendings, int sequenceNumber) {
        for (PendingUpdateManager.PendingUpdate pending : pendings) {
            if (pending.sequence >= sequenceNumber) {
                return pending;
            }
        }
        return null;
    }

    @Unique
    public Optional<BlockState> getPendingBlockState(int sequenceNumber, BlockPos pos) {
        List<PendingUpdateManager.PendingUpdate> pendings = sequencePendings.get(pos.asLong());
        PendingUpdateManager.PendingUpdate pending =
                pendings == null ? null : firstPendingFrom(pendings, sequenceNumber);
        return pending == null ? Optional.empty() : Optional.of(pending.blockState);
    }

    @Unique
    public Map<BlockPos, IndexEntry<BlockState>> getPendingBlockStates(int sequenceNumber) {
        Map<BlockPos, IndexEntry<BlockState>> states = new HashMap<>();
        for (var entry : sequencePendings.long2ObjectEntrySet()) {
            PendingUpdateManager.PendingUpdate pending = firstPendingFrom(entry.getValue(), sequenceNumber);
            if (pending != null) {
                states.put(
                        BlockPos.fromLong(entry.getLongKey()), new IndexEntry<>(pending.sequence, pending.blockState));
            }
        }
        return states;
    }

    @Unique
    public void restorePendingUpdate(int seq) {
        dropPendingsFrom(seq);
    }

    @Unique
    public void restorePredictionSequence(int sequence, boolean pendingSequence) {
        this.sequence = sequence;
        this.pendingSequence = pendingSequence;
        // 大于它的 sequence 之后会被重新分配，残留的记录必须清掉
        dropPendingsFrom(sequence + 1);
    }

    /**
     * 撤销 sequence 不小于 {@code seq} 的 pending，并据此修正原版条目：被撤销的预测只会新建原版条目或刷新其 sequence，
     * 不改其方块状态。所以还有剩余记录的位置，把原版条目的 sequence 还原为剩余最后一条的；没有剩余记录的位置，
     * 原版条目是被撤销的预测新建的，直接移除。
     */
    @Unique
    private void dropPendingsFrom(int seq) {
        var iterator = sequencePendings.long2ObjectEntrySet().iterator();
        while (iterator.hasNext()) {
            var entry = iterator.next();
            List<PendingUpdateManager.PendingUpdate> pendings = entry.getValue();
            if (!pendings.removeIf(pending -> pending.sequence >= seq)) {
                continue;
            }
            long pos = entry.getLongKey();
            PendingUpdateManager.PendingUpdate vanilla = blockPosToPendingUpdate.get(pos);
            if (pendings.isEmpty()) {
                iterator.remove();
                if (vanilla != null) {
                    blockPosToPendingUpdate.remove(pos);
                }
            } else if (vanilla != null) {
                vanilla.sequence = pendings.getLast().sequence;
            }
        }
    }
}
