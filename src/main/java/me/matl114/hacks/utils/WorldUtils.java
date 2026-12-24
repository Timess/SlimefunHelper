package me.matl114.hacks.utils;

import com.mojang.datafixers.util.Either;
import io.netty.buffer.ByteBuf;
import java.util.*;
import java.util.function.BiConsumer;
import java.util.function.Function;
import java.util.stream.Stream;
import lombok.AllArgsConstructor;
import lombok.Getter;
import me.matl114.accessors.access.PendingUpdateManagerAccess;
import me.matl114.hacks.modules.move.PlayerStateManager;
import me.matl114.hacks.modules.task.ServerFeature;
import me.matl114.hacks.utils.world.BlockPredicate;
import me.matl114.utils.ItemStackUtils;
import me.matl114.utils.collections.IndexEntry;
import me.matl114.versioned.api.VRecord;
import net.minecraft.block.BlockState;
import net.minecraft.block.entity.BlockEntity;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.network.PlayerListEntry;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.enchantment.Enchantments;
import net.minecraft.entity.EntityType;
import net.minecraft.entity.EquipmentSlot;
import net.minecraft.entity.attribute.AttributeContainer;
import net.minecraft.entity.attribute.EntityAttributes;
import net.minecraft.entity.effect.StatusEffectUtil;
import net.minecraft.entity.effect.StatusEffects;
import net.minecraft.entity.player.PlayerEntity;
import net.minecraft.fluid.FluidState;
import net.minecraft.fluid.Fluids;
import net.minecraft.item.ItemStack;
import net.minecraft.nbt.NbtCompound;
import net.minecraft.nbt.NbtOps;
import net.minecraft.network.PacketByteBuf;
import net.minecraft.registry.tag.FluidTags;
import net.minecraft.util.Uuids;
import net.minecraft.util.math.*;
import net.minecraft.world.BlockView;
import net.minecraft.world.SpawnHelper;
import net.minecraft.world.World;
import net.minecraft.world.chunk.Chunk;
import net.minecraft.world.chunk.ChunkSection;
import net.minecraft.world.waypoint.TrackedWaypoint;

/** Client-world helpers for prediction, waypoints, chunk data, block breaking, and spawn checks. */
public class WorldUtils {
    private static final MinecraftClient mc = MinecraftClient.getInstance();

    /** Flags used to restore predicted block states without physics updates. */
    public static final int UPDATE_BLOCK_NO_PHYSICS = 2 | 16 | 512;

    /**
     * Runs {@code action} under a temporary pending-update sequence and returns positions whose
     * resulting state differs from the recorded pending state, mapped to the predicted state. The
     * pending sequence and changed blocks are restored before return; the action must not destroy
     * or replace existing block entities.
     */
    public static Map<BlockPos, BlockState> predictSequencedAction(Runnable action) {
        ClientWorld world = mc.world;
        var manager = world.getPendingUpdateManager();
        PendingUpdateManagerAccess access = PendingUpdateManagerAccess.of(manager);
        int previousSequence = manager.getSequence();
        boolean previousPendingSequence = manager.hasPendingSequence();
        int sequence = manager.incrementSequence().getSequence();
        Map<BlockPos, BlockState> predictedStates = new HashMap<>();
        try {
            action.run();
        } finally {
            try {
                Map<BlockPos, IndexEntry<BlockState>> pendingStates = access.getPendingBlockStates(sequence);
                for (var entry : pendingStates.entrySet()) {
                    BlockPos pos = entry.getKey();
                    BlockState previousState = entry.getValue().val();
                    BlockState predictedState = world.getBlockState(pos);
                    if (predictedState != previousState) {
                        predictedStates.put(pos, predictedState);
                        BlockEntity blockEntity = world.getBlockEntity(pos);
                        restorePredictedBlock(world, pos, previousState, blockEntity);
                    }
                }
            } finally {
                try {
                    // 临时 sequence 是新分配的最大值，撤销它的全部 pending
                    access.restorePendingUpdate(sequence);
                } finally {
                    access.restorePredictionSequence(previousSequence, previousPendingSequence);
                }
            }
        }
        return predictedStates;
    }

    /**
     * Temporarily applies the pending block states recorded for {@code sequence}, predicts
     * {@code action}, and restores block states, block entities, and sequence data before returning
     * the predicted changed positions and states. The action must not destroy or replace existing
     * block entities.
     */
    public static Map<BlockPos, BlockState> predictActionAtSequence(int sequence, Runnable action) {
        ClientWorld world = mc.world;
        var manager = world.getPendingUpdateManager();
        PendingUpdateManagerAccess access = PendingUpdateManagerAccess.of(manager);
        int currentSequence = manager.getSequence();
        boolean currentPendingSequence = manager.hasPendingSequence();
        Map<BlockPos, IndexEntry<BlockState>> beforePrediction = access.getPendingBlockStates(sequence);
        Map<BlockPos, BlockEntity> currentBlockEntities = captureBlockEntities(world, beforePrediction.keySet());
        Map<BlockPos, BlockState> currentStates = new HashMap<>();
        try {
            // 回退和还原世界期间关闭预测，避免 setBlockState 产生 pending
            access.restorePredictionSequence(currentSequence, false);
            for (var entry : beforePrediction.entrySet()) {
                BlockPos pos = entry.getKey();
                currentStates.put(pos, world.getBlockState(pos));
                world.setBlockState(pos, entry.getValue().val(), UPDATE_BLOCK_NO_PHYSICS);
            }
            return predictSequencedAction(action);
        } finally {
            try {
                for (var entry : currentStates.entrySet()) {
                    restorePredictedBlock(
                            world, entry.getKey(), entry.getValue(), currentBlockEntities.get(entry.getKey()));
                }
            } finally {
                access.restorePredictionSequence(currentSequence, currentPendingSequence);
            }
        }
    }

    private static Map<BlockPos, BlockEntity> captureBlockEntities(ClientWorld world, Collection<BlockPos> positions) {
        Map<BlockPos, BlockEntity> blockEntities = new HashMap<>();
        for (BlockPos pos : positions) {
            BlockEntity blockEntity = world.getBlockEntity(pos);
            if (blockEntity != null) {
                blockEntities.put(pos.toImmutable(), blockEntity);
            }
        }
        return blockEntities;
    }

    private static void restorePredictedBlock(
            ClientWorld world, BlockPos pos, BlockState state, BlockEntity blockEntity) {
        world.setBlockState(pos, state, UPDATE_BLOCK_NO_PHYSICS);
        if (blockEntity != null
                && blockEntity.supports(state)
                && world.getBlockState(pos) == state
                && (blockEntity.isRemoved() || world.getBlockEntity(pos) != blockEntity)) {
            world.removeBlockEntity(pos);
            world.addBlockEntity(blockEntity);
        }
    }

    /** Returns whether the worlds are identical or have the same dimension registry identifier. */
    public static boolean areWorldEquals(ClientWorld world1, ClientWorld world2) {
        return world1 == world2
                || (world1 != null
                        && world2 != null
                        && Objects.equals(
                                world1.getRegistryKey().getValue(),
                                world2.getRegistryKey().getValue()));
    }

    /** Streams player names from the current network player list. */
    public static Stream<String> getPlayerListNames() {
        return mc.getNetworkHandler().getPlayerList().stream()
                .map(PlayerListEntry::getProfile)
                .map(VRecord::getName);
    }

    /**
     * Streams names associated with tracked waypoint sources. A UUID source contributes its UUID
     * string and, when online, the corresponding player name; a name source contributes the source
     * name and may also contribute a resolved player name.
     */
    public static Stream<String> getWaypointNames() {

        return getWaypointInternal()
                .map(TrackedWaypoint::getSource)
                .flatMap(s -> s.map(
                        uid -> {
                            PlayerListEntry entry = mc.getNetworkHandler().getPlayerListEntry(uid);
                            if (entry != null) {
                                return Stream.of(uid.toString(), VRecord.getName(entry.getProfile()));
                            } else {
                                return Stream.of(uid.toString());
                            }
                        },
                        name -> {
                            PlayerListEntry entry = mc.getNetworkHandler().getPlayerListEntry(name);
                            if (entry != null) {
                                return Stream.of(name, VRecord.getName(entry.getProfile()));
                            } else {
                                return Stream.of(name);
                            }
                        }));
    }

    private static Stream<TrackedWaypoint> getWaypointInternal() {
        List<TrackedWaypoint> waypoints = new ArrayList<>();
        mc.getNetworkHandler().getWaypointHandler().forEachWaypoint(mc.player, waypoints::add);
        return waypoints.stream();
    }

    /** Returns the local player's tracked waypoints translated to this utility's waypoint records. */
    public static Stream<Waypoint> getWaypoints() {
        return getWaypointInternal().map(WorldUtils::translate);
    }

    private static Waypoint translate(TrackedWaypoint s) {
        ByteBuf buf = NetworkUtils.createBytebuf();
        s.writeBuf(buf);
        PacketByteBuf byteBuf = new PacketByteBuf(buf);
        Either<UUID, String> either = byteBuf.readEither(Uuids.PACKET_CODEC, PacketByteBuf::readString);
        net.minecraft.world.waypoint.Waypoint.Config config = (net.minecraft.world.waypoint.Waypoint.Config)
                net.minecraft.world.waypoint.Waypoint.Config.PACKET_CODEC.decode(byteBuf);
        var configNbt = (NbtCompound) net.minecraft.world.waypoint.Waypoint.Config.CODEC
                .encodeStart(NbtOps.INSTANCE, config)
                .getOrThrow();
        int varInt = byteBuf.readVarInt();

        WaypointData data =
                switch (varInt) {
                    case 1 -> new WaypointData.Pos(
                            new Vec3d(byteBuf.readVarInt(), byteBuf.readVarInt(), byteBuf.readVarInt()));
                    case 2 -> new WaypointData.Chunk(new ChunkPos(byteBuf.readVarInt(), byteBuf.readVarInt()));
                    case 3 -> new WaypointData.Direction(byteBuf.readFloat());
                    default -> WaypointData.EMPTY;
                };
        buf.release();
        return new Waypoint(either, configNbt, data);
    }

    /** 扫描区块，返回 {@code predicate} 命中的位置，按扫描顺序（区段由下到上，区段内 y→z→x）排列。见 {@link #scannChunk(Chunk, BlockPredicate, BiConsumer)}。 */
    public static Map<BlockPos, BlockState> scannChunk(Chunk chunk, BlockPredicate predicate) {
        Map<BlockPos, BlockState> stateMap = new LinkedHashMap<>();
        scannChunk(chunk, predicate, stateMap::put);
        return stateMap;
    }

    /**
     * 按区段扫描区块，对每个命中的位置调用 {@code callback}（区段由下到上，区段内 y→z→x）。
     *
     * <p>{@link BlockPredicate#isType} 用作调色板预筛：区段调色板里没有任何状态满足它时整段跳过（纯空气区段的调色板只有空气）；
     * 全局调色板（IdListPalette）无法预筛，会照常逐格扫描。逐格时先过 isType，再调用 {@link BlockPredicate#test}。
     *
     * <p>传给 {@code test} 的是可变位置，只在本次调用内有效，不要保存；传给 {@code callback} 的是不可变副本。
     */
    public static void scannChunk(Chunk chunk, BlockPredicate predicate, BiConsumer<BlockPos, BlockState> callback) {
        ChunkPos chunkPos = chunk.getPos();
        int startX = chunkPos.getStartX();
        int startZ = chunkPos.getStartZ();
        ChunkSection[] sections = chunk.getSectionArray();
        BlockPos.Mutable pos = new BlockPos.Mutable();

        for (int i = 0; i < sections.length; i++) {
            ChunkSection section = sections[i];
            if (section == null || !section.hasAny(predicate::isType)) continue;
            int baseY = ChunkSectionPos.getBlockCoord(chunk.sectionIndexToCoord(i));
            // 按区段存储顺序（y、z、x）读取，直接读区段避免每格重新定位区段
            for (int y = 0; y < 16; y++) {
                for (int z = 0; z < 16; z++) {
                    for (int x = 0; x < 16; x++) {
                        BlockState state = section.getBlockState(x, y, z);
                        if (!predicate.isType(state)) continue;
                        pos.set(startX + x, baseY + y, startZ + z);
                        if (predicate.test(pos, state)) callback.accept(pos.toImmutable(), state);
                    }
                }
            }
        }
    }

    /**
     * Finds the first tracked waypoint whose display name matches {@code lookup}, case-insensitively.
     * If the lookup resolves to an online player, its UUID is also tried; returns {@code null} if
     * no waypoint matches.
     */
    public static Waypoint getWaypoint(String lookup) {
        String optionalUid;
        PlayerListEntry entry = mc.getNetworkHandler().getPlayerListEntry(lookup);
        if (entry != null) {
            optionalUid = VRecord.getId(entry.getProfile()).toString();
        } else {
            optionalUid = null;
        }
        return getWaypoints()
                .filter(s -> lookup.equalsIgnoreCase(s.getDisplayName())
                        || (optionalUid != null && optionalUid.equalsIgnoreCase(s.getDisplayName())))
                .findFirst()
                .orElse(null);
    }

    /**
     * Calculates the player's per-tick block-breaking delta before hardness division. Applies the
     * tool speed, mining efficiency, haste/fatigue, block-break speed, submerged speed, and airborne
     * penalties; {@code attributeSwap} selects the cached attribute snapshot instead of recalculating
     * attributes with the supplied tool.
     */
    public static float getPlayerBlockBreakingSpeedWithCanMineMultiply(
            PlayerEntity player, BlockState state, ItemStack stack, boolean attributeSwap) {
        return getPlayerBlockBreakingSpeedWithCanMineMultiply(player, state, stack, attributeSwap, false);
    }

    /**
     * Same as above; when {@code useEnchantmentLevel} is true (pre-1.21 behavior) the efficiency bonus is
     * read from the enchantment level of {@code stack} and the underwater penalty from the aqua affinity
     * level of the worn armor, instead of the corresponding attributes. The block-break speed attribute
     * still follows {@code attributeSwap}.
     */
    public static float getPlayerBlockBreakingSpeedWithCanMineMultiply(
            PlayerEntity player,
            BlockState state,
            ItemStack stack,
            boolean attributeSwap,
            boolean useEnchantmentLevel) {
        AttributeContainer attributeContainer = attributeSwap
                ? PlayerStateManager.INSTANCE.getOrCreatePlayerStatus(player).getAttribute()
                : AttributeUtils.getAttributeWith(player, Map.of(EquipmentSlot.MAINHAND, stack));
        return getPlayerBlockBreakingSpeedWithCanMineMultiply(
                attributeContainer,
                state,
                stack,
                player.isOnGround(),
                player.isSubmergedIn(FluidTags.WATER),
                getHasteLevel(player),
                getMiningFatigueLevel(player),
                useEnchantmentLevel);
    }

    /** 任意护甲带有水下速掘即为 true，与 1.21 以下原版一致（不限头盔）。 */
    public static boolean hasAquaAffinity(PlayerEntity player) {
        for (EquipmentSlot slot : EquipmentSlot.values()) {
            if (slot.getType() == EquipmentSlot.Type.HUMANOID_ARMOR
                    && ItemStackUtils.getEnchantmentLevel(player.getEquippedStack(slot), Enchantments.AQUA_AFFINITY)
                            > 0) {
                return true;
            }
        }
        return false;
    }

    /** 急迫（含潮涌能量）等级，没有时为 empty。 */
    public static OptionalInt getHasteLevel(PlayerEntity player) {
        return StatusEffectUtil.hasHaste(player)
                ? OptionalInt.of(StatusEffectUtil.getHasteAmplifier(player))
                : OptionalInt.empty();
    }

    /** 挖掘疲劳等级，没有时为 empty。 */
    public static OptionalInt getMiningFatigueLevel(PlayerEntity player) {
        var effect = player.getStatusEffect(StatusEffects.MINING_FATIGUE);
        return effect != null ? OptionalInt.of(effect.getAmplifier()) : OptionalInt.empty();
    }

    public static float getPlayerBlockBreakingSpeedWithCanMineMultiply(
            AttributeContainer attributeContainer,
            BlockState state,
            ItemStack stack,
            boolean onGround,
            boolean isWater,
            OptionalInt hasteLevel,
            OptionalInt miningFatigueLevel) {
        return getPlayerBlockBreakingSpeedWithCanMineMultiply(
                attributeContainer, state, stack, onGround, isWater, hasteLevel, miningFatigueLevel, false);
    }

    /**
     * {@code useEnchantmentLevel} 为 true 时，效率读取 {@code stack} 的附魔，水下减速读取本地玩家护甲的水下速掘；
     * 为 false 时两者都读取属性。
     */
    public static float getPlayerBlockBreakingSpeedWithCanMineMultiply(
            AttributeContainer attributeContainer,
            BlockState state,
            ItemStack stack,
            boolean onGround,
            boolean isWater,
            OptionalInt hasteLevel,
            OptionalInt miningFatigueLevel,
            boolean useEnchantmentLevel) {
        float f = stack.getMiningSpeedMultiplier(state);

        if (f > 1.0F) {
            if (useEnchantmentLevel) {
                int efficiency = ItemStackUtils.getEnchantmentLevel(stack, Enchantments.EFFICIENCY);
                if (efficiency > 0) {
                    f += efficiency * efficiency + 1;
                }
            } else {
                f += attributeContainer.getValue(EntityAttributes.MINING_EFFICIENCY);
            }
        }

        if (hasteLevel.isPresent()) {
            f *= 1.0F + (float) (hasteLevel.getAsInt() + 1) * 0.2F;
        }

        if (miningFatigueLevel.isPresent()) {
            float var10000;
            switch (miningFatigueLevel.getAsInt()) {
                case 0 -> var10000 = 0.3F;
                case 1 -> var10000 = 0.09F;
                case 2 -> var10000 = 0.0027F;
                default -> var10000 = 8.1E-4F;
            }

            float g = var10000;
            f *= g;
        }

        f *= (float) attributeContainer.getValue(EntityAttributes.BLOCK_BREAK_SPEED);
        if (isWater) {
            if (useEnchantmentLevel) {
                if (!hasAquaAffinity(mc.player)) {
                    f /= 5.0F;
                }
            } else {
                f *= (float) attributeContainer.getValue(EntityAttributes.SUBMERGED_MINING_SPEED);
            }
        }

        if (!onGround) {
            f /= 5.0F;
        }
        int i = canToolHarvest(state, stack) ? 30 : 100;
        return f / i;
    }

    /** Calculates the local player's block-breaking delta using their current main-hand stack. */
    public static float calcBlockBreakingDelta(BlockState state, BlockView world, BlockPos pos) {
        return calcBlockBreakingDelta(state, world, pos, mc.player, mc.player.getMainHandStack());
    }

    /** Calculates block-breaking delta for the player/tool pair using the configured attribute-swap option. */
    public static float calcBlockBreakingDelta(
            BlockState state, BlockView world, BlockPos pos, PlayerEntity player, ItemStack tool) {
        return calcBlockBreakingDelta(state, world, pos, player, tool, ServerFeature.INSTANCE.attributeSwap.get());
    }

    /** Calculates block-breaking delta for the player/tool pair using the selected attribute source. */
    public static float calcBlockBreakingDelta(
            BlockState state,
            BlockView world,
            BlockPos pos,
            PlayerEntity player,
            ItemStack tool,
            boolean attributeSwap) {
        var playerBreakSpeed = getPlayerBlockBreakingSpeedWithCanMineMultiply(player, state, tool, attributeSwap);
        return calcBlockBreakingDelta(state, world, pos, playerBreakSpeed);
    }

    public static float calcBlockBreakingDelta(
            BlockState state, PlayerEntity player, ItemStack tool, boolean attributeSwap) {
        var playerBreakSpeed = getPlayerBlockBreakingSpeedWithCanMineMultiply(player, state, tool, attributeSwap);
        return calcBlockBreakingDelta(state, playerBreakSpeed);
    }

    /** Returns zero for unbreakable hardness ({@code -1}); otherwise returns speed divided by hardness. */
    public static float calcBlockBreakingDelta(
            BlockState state, BlockView world, BlockPos pos, float playerBreakSpeed) {
        float f = state.getHardness(world, pos);
        if (f == -1.0F) {
            return 0.0F;
        } else {
            return playerBreakSpeed / f;
        }
    }

    public static float calcBlockBreakingDelta(BlockState state, float playerBreakSpeed) {
        float f = state.getBlock().getHardness();
        if (f == -1.0F) {
            return 0.0F;
        } else {
            return playerBreakSpeed / f;
        }
    }

    private static boolean canToolHarvest(BlockState state, ItemStack stack) {
        return !state.isToolRequired() || stack.isSuitableFor(state);
    }

    /** Converts block coordinates to chunk coordinates and checks whether that client-world chunk is loaded. */
    public static boolean isServerChunkLoaded(BlockPos pos) {
        return isServerChunkLoaded(
                ChunkSectionPos.getSectionCoord(pos.getX()), ChunkSectionPos.getSectionCoord(pos.getZ()));
    }

    /** Converts block X/Z coordinates to chunk coordinates and checks whether that client-world chunk is loaded. */
    public static boolean isServerPosLoaded(int blockPosX, int blockPosZ) {

        return isServerChunkLoaded(
                ChunkSectionPos.getSectionCoord(blockPosX), ChunkSectionPos.getSectionCoord(blockPosZ));
    }

    /** Alias for {@link #isChunkLoaded(int, int)} using chunk coordinates. */
    public static boolean isServerChunkLoaded(int chunkX, int chunkZ) {
        return isChunkLoaded(chunkX, chunkZ);
    }

    /** Converts the block position to chunk coordinates and tests the current client world. */
    public static boolean isChunkLoaded(BlockPos pos) {
        return isChunkLoaded(ChunkSectionPos.getSectionCoord(pos.getX()), ChunkSectionPos.getSectionCoord(pos.getZ()));
    }

    /** Returns whether the current client world's chunk manager has the specified chunk loaded. */
    public static boolean isChunkLoaded(int chunkX, int chunkZ) {
        return mc.world.getChunkManager().isChunkLoaded(chunkX, chunkZ);
    }

    /**
     * Tests whether a water source could be infinite at {@code pos}: at least two horizontal
     * neighbors must be still water, and the block below must be solid or still water.
     */
    public static boolean isInfiniteWater(World world, BlockPos pos) {
        int stillSourceCount = 0;
        for (Direction direction : Direction.Type.HORIZONTAL) {
            FluidState neighborFluid = world.getFluidState(pos.offset(direction));
            if (neighborFluid.isOf(Fluids.WATER) && neighborFluid.isStill()) {
                stillSourceCount++;
            }
        }
        if (stillSourceCount < 2) {
            return false;
        }
        BlockPos downPos = pos.down();
        BlockState downState = world.getBlockState(downPos);
        FluidState downFluid = downState.getFluidState();
        return downState.isSolid() || (downFluid.isOf(Fluids.WATER) && downFluid.isStill());
    }

    /**
     * Checks the support block, entity spawn box, and vanilla clear-for-spawn rules at {@code pos}
     * and the block above it for the requested entity type.
     */
    public static boolean canEntitySpawnAt(World world, BlockPos pos, EntityType<?> type) {
        BlockState state = world.getBlockState(pos);
        BlockState upState = world.getBlockState(pos.up());
        BlockState downState = world.getBlockState(pos.down());
        Vec3d spawnerCenter = pos.toBottomCenterPos();
        return downState.allowsSpawning(world, pos.down(), type)
                && world.isSpaceEmpty(type.getSpawnBox(spawnerCenter.x, spawnerCenter.y, spawnerCenter.z))
                && SpawnHelper.isClearForSpawn(world, pos, state, state.getFluidState(), type)
                && SpawnHelper.isClearForSpawn(world, pos.up(), upState, upState.getFluidState(), type);
    }

    /** A tracked waypoint source, its serialized configuration, and decoded position/direction data. */
    @Getter
    @AllArgsConstructor
    public static class Waypoint {
        /** UUID or source name used to identify the waypoint owner. */
        Either<UUID, String> source;
        /** Waypoint configuration encoded through Minecraft's waypoint config codec. */
        NbtCompound config;
        /** Decoded location, chunk, direction, or empty waypoint payload. */
        WaypointData data;

        /** Returns the UUID string or source name carried by this waypoint. */
        public String getDisplayName() {
            return getSource().map(UUID::toString, Function.identity());
        }
    }

    /** Decoded payload variants for position, chunk, direction, or empty tracked waypoints. */
    public static sealed interface WaypointData
            permits WaypointData.Pos, WaypointData.Chunk, WaypointData.Direction, WaypointData.Empty {
        /** Returns the stable type label used by the decoded waypoint variant. */
        public String getTypeName();

        /** A waypoint at a world-space position. */
        public record Pos(Vec3d pos) implements WaypointData {

            @Override
            public String getTypeName() {
                return "Pos";
            }
        }

        /** A waypoint identifying a chunk. */
        public record Chunk(ChunkPos pos) implements WaypointData {
            @Override
            public String getTypeName() {
                return "Chunk";
            }
        }

        /** A direction-only waypoint carrying its stored azimuth. */
        public record Direction(float azimuth) implements WaypointData {

            @Override
            public String getTypeName() {
                return "Direction";
            }
        }

        /** Waypoint payload type for data values not represented by another variant. */
        public record Empty() implements WaypointData {
            @Override
            public String getTypeName() {
                return "Empty";
            }
        }

        /** Shared empty waypoint payload. */
        public static WaypointData EMPTY = new Empty();
    }
}
