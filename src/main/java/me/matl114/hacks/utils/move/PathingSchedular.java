package me.matl114.hacks.utils.move;

import com.mojang.datafixers.util.Pair;
import java.util.*;
import java.util.function.*;
import javax.annotation.Nonnull;
import javax.annotation.Nullable;
import lombok.Getter;
import lombok.Setter;
import lombok.experimental.Accessors;
import me.matl114.accessors.access.ChunkAccess;
import me.matl114.accessors.interfaces.TileInventory;
import me.matl114.events.Event;
import me.matl114.events.impl.Render3D;
import me.matl114.hacks.modules.interact.Interact;
import me.matl114.hacks.modules.interact.InteractExtra;
import me.matl114.hacks.modules.interact.SequencedActionManager;
import me.matl114.hacks.modules.inv.InvExtra;
import me.matl114.hacks.modules.inv.KitReplenish;
import me.matl114.hacks.modules.survival.SchedularSettings;
import me.matl114.hacks.utils.RenderUtils;
import me.matl114.hacks.utils.config.Vec3;
import me.matl114.hacks.utils.move.goal.GoalDirection;
import me.matl114.hacks.utils.move.goal.GoalNear;
import me.matl114.hacks.utils.move.goal.IPathGoal;
import me.matl114.hacks.utils.render.RenderCollectors;
import me.matl114.hacks.utils.survival.StorageManager;
import me.matl114.hooks.BaritoneHooks;
import me.matl114.managers.Tasks;
import me.matl114.utils.InventoryUtils;
import me.matl114.utils.ItemStackUtils;
import me.matl114.utils.MathUtils;
import me.matl114.utils.algorithms.StateMachine;
import me.matl114.utils.collections.IndexEntry;
import me.matl114.utils.config.ValueAccessor;
import me.matl114.utils.render.RenderCollector;
import me.matl114.utils.world.ContainerPosition;
import net.minecraft.block.ChestBlock;
import net.minecraft.block.ShapeContext;
import net.minecraft.block.ShulkerBoxBlock;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.inventory.Inventory;
import net.minecraft.item.BlockItem;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.screen.slot.SlotActionType;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.math.*;
import net.minecraft.world.chunk.Chunk;

@Accessors(fluent = true)
public class PathingSchedular {
    static final MinecraftClient mc = MinecraftClient.getInstance();
    public static IndexEntry<PathingSchedular> currentWorkingInstance = null;
    private static final int PATH_STOP_SEARCH_RADIUS = 4;
    private static final int PATH_STOP_SEARCH_VERTICAL = 6;

    public static void ensureStart(PathingSchedular schedular) {
        if (currentWorkingInstance != null && currentWorkingInstance.val() != schedular) {
            currentWorkingInstance.val().engine.end();
            currentWorkingInstance = null;
        }
        currentWorkingInstance = new IndexEntry<>(Tasks.getTick(), schedular);
        schedular.engine.start();
    }

    public static void ensureEnd(PathingSchedular schedular) {
        if (currentWorkingInstance != null && currentWorkingInstance.val() == schedular) {
            schedular.engine.end();
            currentWorkingInstance = null;
        }
    }

    public PathingSchedular() {
        engine = SchedularSettings.INSTANCE.createEngine();
        machine = new StateMachine(
                State.NONE.ordinal(),
                this::update,
                this::onStateNone,
                this::onStateInitializeAndExploreEnvironment,
                this::onStateReplenish,
                this::onStateProcess,
                this::onStateDischarge,
                this::onStateExpandStorage);
        machine.registerListener(State.NONE.ordinal(), this::onResetStateToNone);
        machine.registerListener(State.INITIALIZE_EXPLORE.ordinal(), this::onSwitchInitialize);
    }

    public void reset() {
        machine.setState(State.NONE.ordinal());
    }

    @Nullable
    @Setter
    BooleanSupplier active;

    @Nullable
    @Setter
    Supplier<IPathGoal> processGoal;

    @Nullable
    @Setter
    BooleanSupplier replenish;

    @Nullable
    @Setter
    BooleanSupplier discharge;

    @Nullable
    @Setter
    Predicate<HandledScreen<?>> replenishAction;
    //    @Nullable
    //    @Setter
    //    Predicate<HandledScreen<?>> dischargeAction;
    @Nullable
    @Setter
    Predicate<ItemStack> dischargePlayerInventory;

    @Nullable
    @Setter
    Supplier<Iterable<ContainerPosition>> containerSourceOverride;

    // centre of the container scan (scannChestRange around it); null, or supplying null, scans around the player
    @Nullable
    @Setter
    Supplier<BlockPos> storageOrigin;

    // false: containers are not scanned, explored, stored into, expanded or taken from; a storage state in progress
    // is left at once (its container screen closed). Null: always active
    @Nullable
    @Setter
    BooleanSupplier storageActive;

    private boolean isStorageActive() {
        return storageActive == null || storageActive.getAsBoolean();
    }

    @Nullable
    @Setter
    BiPredicate<ContainerPosition, Inventory> replenishmentSourcePredicate;

    @Nullable
    @Setter
    BiPredicate<ContainerPosition, Inventory> dischargeSourcePredicate;

    final StateMachine machine;

    @Nonnull
    @Setter
    @Getter
    PathingEngine engine;

    @Setter
    boolean enable;

    ClientPlayerEntity player;

    @Nonnull
    BlockPos startPos = BlockPos.ORIGIN;

    @Setter
    @Getter
    HashSet<ContainerPosition> replenishSource = new HashSet<>();

    @Setter
    @Getter
    HashSet<ContainerPosition> dischargeSource = new HashSet<>();

    @Setter
    @Getter
    HashSet<ContainerPosition> optionalHasShulkerBoxOrChestSource = new HashSet<>();

    @Getter
    final StorageManager storageManager = new StorageManager();

    final HashSet<ContainerPosition> classifiedSource = new HashSet<>();
    boolean storageScanned = false;

    // walking to a container: it is given up when Baritone shows no reaction to it (engine.isGoalUnreachable), or, as a
    // fallback, when Baritone is idle (not searching or walking) while the player is out of interact range and has
    // not got closer for CONTAINER_REACH_IDLE_TICKS; a long walk or dig toward it is never cut short
    private static final int CONTAINER_REACH_IDLE_TICKS = 100;
    private static final double CONTAINER_REACH_PROGRESS = 0.3D;
    private ContainerPosition reachTarget;
    private int reachStallTicks;
    private double reachBestDistance;

    RenderCollector<Box> renderCollector = RenderCollectors.createBoxCollector(true, false, false);

    @Setter
    @Getter
    boolean autoAfk = false;

    private BooleanSupplier canMine = () -> false;

    public PathingSchedular mine(boolean bool) {
        canMine = () -> bool;
        return this;
    }

    public PathingSchedular mine(BooleanSupplier supplier) {
        canMine = supplier;
        return this;
    }

    public int update(StateMachine machine, int state) {
        if (!enable) {
            machine.markForEndState();
            return State.NONE.ordinal();
        }
        if (!isStorageActive()
                && (state == State.INITIALIZE_EXPLORE.ordinal()
                        || state == State.REPLENISH.ordinal()
                        || state == State.DISCHARGE.ordinal()
                        || state == State.REPLENISH_CHEST_OR_SHULKER.ordinal())) {
            if (mc.currentScreen instanceof HandledScreen<?> screen && screen instanceof TileInventory) {
                screen.close();
            }
            currentDischargeActionTarget = null;
            currentReplenishActionTarget = null;
            currentExpansionActionTarget = null;
            currentWaitingOpenContainer = null;
            resetContainerReach();
            return State.PROCESS.ordinal();
        }
        return state;
    }

    public void onResetStateToNone(boolean bl) {
        if (bl) {
            replenishSource.clear();
            dischargeSource.clear();
            optionalHasShulkerBoxOrChestSource.clear();
            storageManager.clear();
            classifiedSource.clear();
            storageScanned = false;
            renderCollector.clear();
            startPos = BlockPos.ORIGIN;
            currentDischargeActionTarget = null;
            currentReplenishActionTarget = null;
            currentWaitingOpenContainer = null;
            currentExpansionActionTarget = null;
            resetContainerReach();
            engine.sumitGoal(null);
        }
    }

    /**
     * Walks toward {@code target} until it is within interact range. Returns false and marks the container
     * unreachable once Baritone shows no reaction to it (see {@link PathingEngine#isGoalUnreachable()}), or once
     * Baritone has stayed idle without the player getting closer for CONTAINER_REACH_IDLE_TICKS; true while it is in
     * range or still being approached.
     */
    private boolean reachContainer(ContainerPosition target) {
        BlockPos pos = target.getFirst().getPos();
        if (InteractExtra.INSTANCE.isWithinInteractRange(player.getPos(), pos)) {
            // in range: opening may take a while, which is not a walking stall
            resetContainerReach();
            return true;
        }
        // submit first: the failure state below must belong to this container's goal, not a previous one
        pathToOrNearStop(pos, 1.5);
        double distance = player.getPos().distanceTo(pos.toCenterPos());
        if (!Objects.equals(reachTarget, target)) {
            reachTarget = target;
            reachStallTicks = 0;
            reachBestDistance = distance;
        } else if (distance < reachBestDistance - CONTAINER_REACH_PROGRESS) {
            reachBestDistance = distance;
            reachStallTicks = 0;
        } else if (engine.isPathing()) {
            // Baritone is searching or walking (or digging) toward it: not stuck
            reachStallTicks = 0;
        } else {
            reachStallTicks++;
        }
        if (engine.isGoalUnreachable() || reachStallTicks > CONTAINER_REACH_IDLE_TICKS) {
            storageManager.markUnreachable(target);
            SchedularSettings.INSTANCE.logUnreachableContainer(pos);
            resetContainerReach();
            engine.sumitGoal(null);
            return false;
        }
        return true;
    }

    private void resetContainerReach() {
        reachTarget = null;
        reachStallTicks = 0;
        reachBestDistance = 0.0D;
    }

    public int onStateNone(StateMachine machine) {
        startPos = player.getSteppingPos().add(0, 1, 0);
        if (enable) {
            // storage off: no scan yet (onStateProcess scans once storage is turned on)
            return isStorageActive() ? State.INITIALIZE_EXPLORE.ordinal() : State.PROCESS.ordinal();
        }
        return State.NONE.ordinal();
    }

    // a freshly crafted shulker box carries no container component at all, which also means empty
    private boolean isEmptyShulkerBox(ItemStack stack) {
        return stack.getItem() instanceof BlockItem bi
                && bi.getBlock() instanceof ShulkerBoxBlock
                && (!ItemStackUtils.hasInPatch(stack, DataComponentTypes.CONTAINER)
                        || stack.get(DataComponentTypes.CONTAINER)
                                .streamNonEmpty()
                                .findFirst()
                                .isEmpty());
    }

    private void analysisContainer(ContainerPosition pos, Inventory handledScreen) {
        if (replenishmentSourcePredicate != null && replenishmentSourcePredicate.test(pos, handledScreen)) {
            replenishSource.add(pos);
        }
        if (dischargeSourcePredicate != null && dischargeSourcePredicate.test(pos, handledScreen)) {
            dischargeSource.add(pos);
        } else {
            boolean hasNoEmpty = false;
            for (var re : InventoryUtils.iterable(handledScreen)) {
                if (!re.isEmpty()) {
                    hasNoEmpty = true;
                    break;
                }
            }
            if (!hasNoEmpty) {
                dischargeSource.add(pos);
            }
        }
        if (SchedularSettings.INSTANCE.enableAutoExpandShulker.get()
                && InventoryUtils.findItem(handledScreen, this::isEmptyShulkerBox, false) != null) {
            optionalHasShulkerBoxOrChestSource.add(pos);
        }
        if (SchedularSettings.INSTANCE.enableAutoExpandChest.get()
                && InventoryUtils.findItem(handledScreen, Items.CHEST) != null) {
            optionalHasShulkerBoxOrChestSource.add(pos);
        }
    }

    public void onSwitchInitialize(boolean bl) {}

    private boolean isContainerStillValid(ContainerPosition pos) {
        return storageManager.contains(pos);
    }

    public int onStateInitializeAndExploreEnvironment(StateMachine machine) {
        if (!storageScanned) {
            boolean needCalculateReplenishment = false;
            if (replenish != null) {
                needCalculateReplenishment = SchedularSettings.INSTANCE.enableAutoReplenish.get();
            }
            boolean needCalculateDischarge = false;
            if (discharge != null) {
                needCalculateDischarge = SchedularSettings.INSTANCE.enableAutoDischarge.get();
            }
            if (needCalculateReplenishment || needCalculateDischarge) {
                if (containerSourceOverride != null) {
                    storageManager.addStorages(containerSourceOverride.get());
                } else {
                    BlockPos origin = storageOrigin != null ? storageOrigin.get() : null;
                    Vec3d currentPos = origin != null ? origin.toBottomCenterPos() : player.getPos();
                    Vec3 expansion = SchedularSettings.INSTANCE.scannChestRange.get();
                    Box box = new Box(currentPos, currentPos).expand(expansion.x(), expansion.y(), expansion.z());
                    Vec3d pos0 = box.getMinPos();
                    Vec3d pos1 = box.getMaxPos();
                    ChunkPos chunk0 = MathUtils.toChunkPos(pos0);
                    ChunkPos chunk1 = MathUtils.toChunkPos(pos1);
                    for (var x = chunk0.x; x <= chunk1.x; x++) {
                        for (var z = chunk0.z; z <= chunk1.z; z++) {
                            Chunk chunk = mc.world.getChunkManager().getWorldChunk(x, z);
                            if (chunk != null) {
                                for (var re : ChunkAccess.of(chunk).blockEntityEntries()) {
                                    BlockPos pos = re.getKey();
                                    ContainerPosition containerPosition = ContainerPosition.resolve(mc.world, pos);
                                    if (box.intersects(containerPosition.getBoundingBox())) {
                                        storageManager.addStorage(containerPosition);
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // the cached contents (ChestHistory) may be stale: other players, hoppers or the user may have changed a
            // container since it was last opened, so every container is re-opened once at the start of a session
            storageManager.invalidateAll();
            storageScanned = true;
        }
        for (ContainerPosition pos : storageManager.accessibleStream().toList()) {
            if (!classifiedSource.contains(pos)) {
                analysisContainer(pos, storageManager.getCachedInventory(pos));
                classifiedSource.add(pos);
            }
        }
        ContainerPosition target = storageManager.nearest(storageManager.exploreStream());
        if (target == null && !storageManager.hasPendingExplore()) {
            if (mc.currentScreen instanceof HandledScreen<?> screen && screen instanceof TileInventory) {
                screen.close();
            }
            return State.PROCESS.ordinal();
        }
        if (target == null) {
            machine.markForEndState();
            return State.INITIALIZE_EXPLORE.ordinal();
        }
        if (mc.currentScreen instanceof HandledScreen<?> screen && screen instanceof TileInventory) {
            screen.close();
        }
        // an unreachable container leaves the explore stream; the next tick takes the next one
        if (reachContainer(target)
                && InteractExtra.INSTANCE.isWithinInteractRange(
                        mc.player.getPos(), target.getFirst().getPos())) {
            storageManager.explore(target);
        }
        machine.markForEndState();
        return State.INITIALIZE_EXPLORE.ordinal();
    }

    ContainerPosition currentReplenishActionTarget;

    public int onStateReplenish(StateMachine machine) {
        if (currentReplenishActionTarget != null && !isContainerStillValid(currentReplenishActionTarget)) {
            replenishSource.remove(currentReplenishActionTarget);
            currentReplenishActionTarget = null;
        }
        if (replenishSource != null && !replenishSource.isEmpty()) {
            if (currentReplenishActionTarget == null) {
                currentReplenishActionTarget = storageManager.nearest(storageManager
                        .queryContainers(stack -> !stack.isEmpty())
                        .filter(replenishSource::contains));
            }
        }
        if (currentReplenishActionTarget != null) {
            BlockPos leftPos = currentReplenishActionTarget.getFirst().getPos();
            if (mc.currentScreen instanceof TileInventory tile
                    && Objects.equals(tile.getContainerPosition(), currentReplenishActionTarget)) {
                HandledScreen<?> screen = tile.castHandled();
                if (replenishAction != null) {
                    if (!replenishAction.test(screen)) {
                        replenishSource.remove(currentReplenishActionTarget);
                        currentReplenishActionTarget = null;
                        screen.close();
                    }
                } else {
                    Inventory topInventory = InventoryUtils.getTopInventory(screen);
                    if (topInventory.isEmpty()) {
                        replenishSource.remove(currentReplenishActionTarget);
                        currentReplenishActionTarget = null;
                        screen.close();
                    } else {
                        int actionLimit = SchedularSettings.INSTANCE.defaultInventoryActionPerTick.get();
                        for (var re = 0; re < topInventory.size(); ++re) {
                            if (!topInventory.getStack(re).isEmpty()) {
                                mc.interactionManager.clickSlot(
                                        screen.getScreenHandler().syncId, re, 0, SlotActionType.QUICK_MOVE, mc.player);
                                if (--actionLimit == 0) {
                                    break;
                                }
                            }
                        }
                    }
                }
            } else if (!reachContainer(currentReplenishActionTarget)) {
                replenishSource.remove(currentReplenishActionTarget);
                currentReplenishActionTarget = null;
            } else if (InteractExtra.INSTANCE.isWithinInteractRange(player.getPos(), leftPos)) {
                storageManager.explore(currentReplenishActionTarget);
            }
            machine.markForEndState();
            return State.PROCESS.ordinal();
        }
        if (storageManager.exploreStream().findAny().isPresent()) {
            machine.markForEndState();
            return State.INITIALIZE_EXPLORE.ordinal();
        }
        SchedularSettings.INSTANCE.logNoContainer();
        machine.markForEndState();
        if (SchedularSettings.INSTANCE.containerSourceHotReload.get()) {
            SchedularSettings.INSTANCE.logReloadContainer();
            return State.NONE.ordinal();
        } else {
            return State.PROCESS.ordinal();
        }
    }

    public int onStateProcess(StateMachine machine) {
        if (isStorageActive() && !storageScanned) {
            // the scan was skipped while storage was off: scan before any storage action
            return State.INITIALIZE_EXPLORE.ordinal();
        }
        if (!isStorageActive()) {
            IPathGoal goalBlock = processGoal != null ? processGoal.get() : null;
            engine.sumitGoal(goalBlock);
            machine.markForEndState();
            return State.PROCESS.ordinal();
        }
        if (discharge != null && discharge.getAsBoolean()) {
            return State.DISCHARGE.ordinal();
        }
        if (replenish != null && replenish.getAsBoolean()) {
            return State.REPLENISH.ordinal();
        }
        IPathGoal goalBlock = processGoal != null ? processGoal.get() : null;
        if (goalBlock != null) {
            engine.sumitGoal(goalBlock);
        } else {
            if (autoAfk) {
                pathToOrNearStop(startPos, 1.0);
            } else {
                engine.sumitGoal(null);
            }
        }
        machine.markForEndState();
        return State.PROCESS.ordinal();
    }

    ContainerPosition currentDischargeActionTarget;

    private Predicate<ItemStack> dischargeStackPredicate() {
        return dischargePlayerInventory != null
                ? dischargePlayerInventory
                : stack -> !stack.isEmpty() && stack.getMaxDamage() == 0;
    }

    private boolean hasDischargeableInventoryStack(Predicate<ItemStack> stackPredicate) {
        Predicate<IndexEntry<ItemStack>> combinedPlayerInventoryFinder =
                entry -> entry.index() >= SchedularSettings.INSTANCE.hotbarProtectRange.get()
                        && stackPredicate.test(entry.val());
        return InventoryUtils.findInventory(mc.player.getInventory(), combinedPlayerInventoryFinder, false) != null;
    }

    private ContainerPosition findDischargeActionTarget(Predicate<ItemStack> stackPredicate) {
        if (dischargeSource == null || dischargeSource.isEmpty()) {
            return null;
        }
        return storageManager.nearest(storageManager
                .queryContainers(stack -> stack.isEmpty()
                        || (stack.getCount() < stack.getMaxCount()
                                && InventoryUtils.streamInventory(mc.player.getInventory())
                                        .filter(stackPredicate)
                                        .anyMatch(sample -> ItemStack.areItemsAndComponentsEqual(stack, sample))))
                .filter(dischargeSource::contains));
    }

    /** Returns whether storage, exploration, or enabled expansion can accept a dischargeable inventory stack. */
    public boolean canStoreMore() {
        if (mc.player == null) {
            return false;
        }
        Predicate<ItemStack> stackPredicate = dischargeStackPredicate();
        if (!hasDischargeableInventoryStack(stackPredicate)) {
            return false;
        }
        if (findDischargeActionTarget(stackPredicate) != null
                || storageManager.exploreStream().findAny().isPresent()) {
            return true;
        }
        boolean expansionEnabled = SchedularSettings.INSTANCE.enableAutoExpandChest.get()
                || SchedularSettings.INSTANCE.enableAutoExpandShulker.get();
        if (!expansionEnabled) {
            return false;
        }
        return InventoryUtils.findPlayerItem(this::canUseToExpandStorage, false, false) != null
                || (optionalHasShulkerBoxOrChestSource != null && !optionalHasShulkerBoxOrChestSource.isEmpty());
    }

    /** Average centre of the known storage containers in the current world, or null when none is known. */
    @Nullable
    public Vec3d storageCenter() {
        MinecraftClient client = MinecraftClient.getInstance();
        if (client.world == null) {
            return null;
        }
        double x = 0.0D;
        double y = 0.0D;
        double z = 0.0D;
        int count = 0;
        for (ContainerPosition storage : storageManager.getStorages()) {
            if (!Objects.equals(storage.world(), client.world.getRegistryKey())) {
                continue;
            }
            Vec3d center = storage.getCenterPosition();
            x += center.x;
            y += center.y;
            z += center.z;
            count++;
        }
        return count == 0 ? null : new Vec3d(x / count, y / count, z / count);
    }

    public int onStateDischarge(StateMachine machine) {
        if (currentDischargeActionTarget != null && !isContainerStillValid(currentDischargeActionTarget)) {
            dischargeSource.remove(currentDischargeActionTarget);
            currentDischargeActionTarget = null;
        }
        Predicate<ItemStack> stackPredicate = dischargeStackPredicate();
        if (!hasDischargeableInventoryStack(stackPredicate)) {
            // everything is stored: close the container this discharge opened, or the caller stays blocked by it
            if (mc.currentScreen instanceof HandledScreen<?> screen && screen instanceof TileInventory) {
                screen.close();
            }
            currentDischargeActionTarget = null;
            machine.markForEndState();
            return State.PROCESS.ordinal();
        }

        if (dischargeSource != null && !dischargeSource.isEmpty()) {
            if (currentDischargeActionTarget == null) {
                currentDischargeActionTarget = findDischargeActionTarget(stackPredicate);
            }
            if (currentDischargeActionTarget != null) {
                BlockPos leftPos = currentDischargeActionTarget.getFirst().getPos();
                if (mc.currentScreen instanceof TileInventory tile
                        && Objects.equals(tile.getContainerPosition(), currentDischargeActionTarget)) {
                    HandledScreen<?> screen = tile.castHandled();
                    Inventory topInventory = InventoryUtils.getTopInventory(screen);
                    Inventory downInventory = InventoryUtils.getBottomInventory(screen);
                    int size = topInventory.size();
                    int op = SchedularSettings.INSTANCE.defaultInventoryActionPerTick.get();
                    boolean hasOp = false;
                    for (int i = 0; i < downInventory.size(); ++i) {
                        ItemStack stack = downInventory.getStack(i);
                        if (!stack.isEmpty() && stackPredicate.test(stack)) {
                            if (InventoryUtils.findItem(
                                            topInventory,
                                            item -> item.isEmpty()
                                                    || (item.getCount() < item.getMaxCount()
                                                            && ItemStack.areItemsAndComponentsEqual(item, stack)),
                                            true)
                                    != null) {
                                mc.interactionManager.clickSlot(
                                        screen.getScreenHandler().syncId,
                                        i + size,
                                        0,
                                        SlotActionType.QUICK_MOVE,
                                        mc.player);
                                hasOp = true;
                                if (--op == 0) {
                                    break;
                                }
                            }
                        }
                    }
                    boolean canHasOp = InventoryUtils.findItem(
                                    topInventory, item -> item.isEmpty() || item.getCount() < item.getMaxCount(), true)
                            != null;
                    if (canHasOp) {
                        if (!hasOp) {
                            currentDischargeActionTarget = null;
                            screen.close();
                        }
                    } else {
                        dischargeSource.remove(currentDischargeActionTarget);
                        currentDischargeActionTarget = null;
                        screen.close();
                    }
                } else if (!reachContainer(currentDischargeActionTarget)) {
                    dischargeSource.remove(currentDischargeActionTarget);
                    currentDischargeActionTarget = null;
                } else if (InteractExtra.INSTANCE.isWithinInteractRange(player.getPos(), leftPos)) {
                    storageManager.explore(currentDischargeActionTarget);
                }
                return State.DISCHARGE.ordinal();
            }
        }
        if (storageManager.exploreStream().findAny().isPresent()) {
            machine.markForEndState();
            return State.INITIALIZE_EXPLORE.ordinal();
        }
        // containers in reach that were never scanned (placed later, or outside the scan range) come before a box
        if (addContainersInReach()) {
            machine.markForEndState();
            return State.INITIALIZE_EXPLORE.ordinal();
        }
        if (dischargeSource != null && !dischargeSource.isEmpty()) {
            SchedularSettings.INSTANCE.logNoSuitableContainer();
        } else {
            SchedularSettings.INSTANCE.logNoContainer();
        }
        machine.markForEndState();
        if (SchedularSettings.INSTANCE.enableAutoExpandChest.get()
                || SchedularSettings.INSTANCE.enableAutoExpandShulker.get()) {
            SchedularSettings.INSTANCE.logExpandContainer();
            return State.REPLENISH_CHEST_OR_SHULKER.ordinal();
        }
        if (SchedularSettings.INSTANCE.containerSourceHotReload.get()) {
            SchedularSettings.INSTANCE.logReloadContainer();
            return State.NONE.ordinal();
        } else {
            return State.PROCESS.ordinal();
        }
    }

    /**
     * Adds the containers within interact range of the player that the StorageManager does not manage yet (it only
     * takes valid containers that can be opened); true when one was added, so it is explored next.
     */
    private boolean addContainersInReach() {
        if (mc.world == null || player == null) {
            return false;
        }
        Vec3d playerPos = player.getPos();
        double reach = InteractExtra.INSTANCE.getBlockReachDistance() + 1.0D;
        ChunkPos chunk0 = MathUtils.toChunkPos(playerPos.add(-reach, 0.0D, -reach));
        ChunkPos chunk1 = MathUtils.toChunkPos(playerPos.add(reach, 0.0D, reach));
        boolean added = false;
        for (int x = chunk0.x; x <= chunk1.x; x++) {
            for (int z = chunk0.z; z <= chunk1.z; z++) {
                Chunk chunk = mc.world.getChunkManager().getWorldChunk(x, z);
                if (chunk == null) {
                    continue;
                }
                for (var entry : ChunkAccess.of(chunk).blockEntityEntries()) {
                    BlockPos pos = entry.getKey();
                    if (!InteractExtra.INSTANCE.isWithinInteractRange(playerPos, pos)) {
                        continue;
                    }
                    ContainerPosition containerPosition = ContainerPosition.resolve(mc.world, pos);
                    if (!storageManager.contains(containerPosition) && storageManager.addStorage(containerPosition)) {
                        added = true;
                    }
                }
            }
        }
        return added;
    }

    private int findHotbarSlot(ItemStack stackToFind) {
        for (int slot = 0; slot < 9; slot++) {
            if (ItemStack.areItemsAndComponentsEqual(mc.player.getInventory().getStack(slot), stackToFind)) {
                return slot;
            }
        }
        return -1;
    }

    private boolean canUseToExpandStorage(ItemStack stack) {
        if (SchedularSettings.INSTANCE.enableAutoExpandShulker.get() && isEmptyShulkerBox(stack)) {
            return true;
        }
        if (SchedularSettings.INSTANCE.enableAutoExpandChest.get()
                && stack.getItem() instanceof BlockItem bi
                && bi.getBlock() instanceof ChestBlock) {
            return true;
        }
        return false;
    }

    ContainerPosition currentExpansionActionTarget;
    BlockPos currentWaitingOpenContainer;
    int waitingOpenTicks;
    private static final int PLACE_WAIT_TICKS = 10;

    public int onStateExpandStorage(StateMachine machine) {
        if (currentExpansionActionTarget != null && !isContainerStillValid(currentExpansionActionTarget)) {
            optionalHasShulkerBoxOrChestSource.remove(currentExpansionActionTarget);
            currentExpansionActionTarget = null;
        }
        if (currentWaitingOpenContainer != null) {
            if (mc.world.getBlockEntity(currentWaitingOpenContainer) != null) {
                if (mc.currentScreen instanceof TileInventory tileInventory
                        && tileInventory.getContainerPosition() != null
                        && tileInventory.getContainerPosition().contains(currentWaitingOpenContainer)) {
                    currentWaitingOpenContainer = null;
                    storageManager.addStorage(tileInventory.getContainerPosition());
                    dischargeSource.add(tileInventory.getContainerPosition());
                    machine.markForEndState();
                    return State.DISCHARGE.ordinal();
                } else {
                    BlockPos pos = currentWaitingOpenContainer;
                    if (!SequencedActionManager.INSTANCE.isWaitingBlockResponse(pos)) {
                        Interact.INSTANCE.interactBlock(pos);
                    }
                }
                return State.REPLENISH_CHEST_OR_SHULKER.ordinal();
            } else if (++waitingOpenTicks > PLACE_WAIT_TICKS) {
                // placement was rejected or never arrived: try again (another spot may be found)
                currentWaitingOpenContainer = null;
            } else {
                machine.markForEndState();
                return State.REPLENISH_CHEST_OR_SHULKER.ordinal();
            }
        }
        // explorable containers within interact range go into the StorageManager first; a box is placed only after
        if (addContainersInReach()) {
            machine.markForEndState();
            return State.INITIALIZE_EXPLORE.ordinal();
        }
        IndexEntry<ItemStack> container = InventoryUtils.findPlayerItem(this::canUseToExpandStorage, false, false);
        if (container != null) {
            boolean isShulker = isEmptyShulkerBox(container.val());
            Pair<BlockPos, BlockHitResult> searchPos = (isShulker
                            ? KitReplenish.INSTANCE.searchAvailableShulkerPosition()
                            : KitReplenish.INSTANCE.searchAvailableChestLikePosition(false))
                    .findFirst()
                    .orElse(null);
            if (searchPos != null) {
                // Keep the expansion item in a hotbar cache slot and hold it for placement.
                ItemStack expansionStack = container.val().copy();
                Runnable hotbarSwap = InvExtra.INSTANCE.swapItemToHotbarCache(container.index());
                if (hotbarSwap != null) {
                    int hotbarSlot = findHotbarSlot(expansionStack);
                    if (hotbarSlot >= 0) {
                        InventoryUtils.setSelectedSlot(hotbarSlot);
                        Interact.INSTANCE.interactBlock(searchPos.getSecond());
                        currentWaitingOpenContainer = searchPos.getFirst();
                        waitingOpenTicks = 0;
                    }
                }
                machine.markForEndState();
            } else {
                engine.sumitGoal(new GoalDirection(Direction.NORTH));
            }
            machine.markForEndState();
            return State.REPLENISH_CHEST_OR_SHULKER.ordinal();
        } else {
            if (currentExpansionActionTarget != null && !isContainerStillValid(currentExpansionActionTarget)) {
                optionalHasShulkerBoxOrChestSource.remove(currentExpansionActionTarget);
                currentExpansionActionTarget = null;
            }
            if (optionalHasShulkerBoxOrChestSource != null && !optionalHasShulkerBoxOrChestSource.isEmpty()) {
                if (currentExpansionActionTarget == null) {
                    currentExpansionActionTarget = storageManager.nearest(optionalHasShulkerBoxOrChestSource.stream());
                }
                if (mc.currentScreen instanceof TileInventory tileInventory
                        && Objects.equals(tileInventory.getContainerPosition(), currentExpansionActionTarget)) {
                    HandledScreen<?> screen = tileInventory.castHandled();
                    Inventory topInventory = InventoryUtils.getTopInventory(screen);
                    int size = topInventory.size();
                    boolean hasExpansion = false;
                    for (int i = 0; i < size; i++) {
                        ItemStack stack = topInventory.getStack(i);
                        if (canUseToExpandStorage(stack)) {
                            hasExpansion = true;
                            takeExpansionItem(screen, i, size);
                            break;
                        }
                    }
                    if (!hasExpansion) {
                        optionalHasShulkerBoxOrChestSource.remove(currentExpansionActionTarget);
                        currentExpansionActionTarget = null;
                    }
                } else {
                    BlockPos leftPos = currentExpansionActionTarget.getFirst().getPos();
                    pathToOrNearStop(leftPos, 1.5);
                    if (InteractExtra.INSTANCE.isWithinInteractRange(player.getPos(), leftPos)) {
                        storageManager.explore(currentExpansionActionTarget);
                    }
                }
                machine.markForEndState();
                return State.REPLENISH_CHEST_OR_SHULKER.ordinal();
            } else {
                SchedularSettings.INSTANCE.logNoContainer();
                machine.markForEndState();
                return State.PROCESS.ordinal();
            }
        }
    }

    /**
     * Moves the chest / shulker box in container slot {@code slot} into the player inventory. A full inventory
     * (the usual case: expansion starts when nothing is left to store into) cannot take it by quick-move, so it is
     * swapped with a stack the discharge would store anyway: pick the box up, click that stack (cursor now holds it)
     * and put it down into the freed container slot.
     */
    private void takeExpansionItem(HandledScreen<?> screen, int slot, int topSize) {
        int syncId = screen.getScreenHandler().syncId;
        Inventory bottom = InventoryUtils.getBottomInventory(screen);
        boolean hasEmpty = false;
        int swapSlot = -1;
        Predicate<ItemStack> storable = dischargePlayerInventory != null
                ? dischargePlayerInventory
                : stack -> !stack.isEmpty() && stack.getMaxDamage() == 0;
        for (int j = 0; j < bottom.size(); ++j) {
            ItemStack stack = bottom.getStack(j);
            if (stack.isEmpty()) {
                hasEmpty = true;
                break;
            }
            if (swapSlot < 0 && storable.test(stack)) {
                swapSlot = j;
            }
        }
        if (hasEmpty || swapSlot < 0) {
            mc.interactionManager.clickSlot(syncId, slot, 0, SlotActionType.QUICK_MOVE, mc.player);
            return;
        }
        mc.interactionManager.clickSlot(syncId, slot, 0, SlotActionType.PICKUP, mc.player);
        mc.interactionManager.clickSlot(syncId, topSize + swapSlot, 0, SlotActionType.PICKUP, mc.player);
        mc.interactionManager.clickSlot(syncId, slot, 0, SlotActionType.PICKUP, mc.player);
    }

    public static IPathGoal pathToOrNearStopGoal(BlockPos pos, double distance) {
        if (pos == null) {
            return null;
        }
        BlockPos stopPos = findNearbyStandableStop(pos);
        if (stopPos != null) {
            if (stopPos.toCenterPos().squaredDistanceTo(mc.player.getPos()) < MathUtils.s2(distance)) {
                return null;
            }
            return new GoalNear(stopPos, distance);
        }
        Box blockBox = new Box(pos);
        if (blockBox.squaredMagnitude(mc.player.getEyePos()) < MathUtils.s2(distance)) {
            return null;
        }
        return new GoalNear(pos, distance);
    }

    public void pathToOrNearStop(BlockPos pos, double distance) {
        engine.sumitGoal(pathToOrNearStopGoal(pos, distance));
    }

    @Nullable
    private static BlockPos findNearbyStandableStop(BlockPos targetPos) {
        return findNearbyStandableStop(targetPos, pos -> true);
    }

    @Nullable
    public static BlockPos findNearbyStandableStop(BlockPos targetPos, Predicate<BlockPos> acceptable) {
        if (mc.world == null || mc.player == null) {
            return null;
        }
        int maxY = Math.min(mc.world.getTopYInclusive() - 2, targetPos.getY() + PATH_STOP_SEARCH_VERTICAL);
        int minY = mc.world.getBottomY();
        if (maxY < minY) {
            return null;
        }
        BlockPos.Mutable supportPos = new BlockPos.Mutable();
        BlockPos.Mutable standPos = new BlockPos.Mutable();
        double bestScore = Double.POSITIVE_INFINITY;
        BlockPos bestPos = null;
        for (int radius = 0; radius <= PATH_STOP_SEARCH_RADIUS; radius++) {
            for (int dx = -radius; dx <= radius; dx++) {
                for (int dz = -radius; dz <= radius; dz++) {
                    if (Math.max(Math.abs(dx), Math.abs(dz)) != radius) {
                        continue;
                    }
                    int x = targetPos.getX() + dx;
                    int z = targetPos.getZ() + dz;
                    for (int y = maxY; y >= minY; y--) {
                        supportPos.set(x, y, z);
                        standPos.set(x, y + 1, z);
                        if (!isValidLandingSpot(supportPos, standPos) || !acceptable.test(standPos)) {
                            continue;
                        }
                        double score =
                                standPos.toCenterPos().squaredDistanceTo(targetPos.toCenterPos()) + radius * 0.01;
                        if (score < bestScore) {
                            bestScore = score;
                            bestPos = standPos.toImmutable();
                        }
                        break;
                    }
                }
            }
            if (bestPos != null) {
                return bestPos;
            }
        }
        return null;
    }

    /** Whether a player can stand with feet at {@code standPos}: a solid block below and two passable blocks. */
    public static boolean isStandablePos(BlockPos standPos) {
        return standPos != null && isValidLandingSpot(standPos.down(), standPos);
    }

    private static boolean isValidLandingSpot(BlockPos supportPos, BlockPos standPos) {
        if (mc.world == null || mc.player == null) {
            return false;
        }
        if (supportPos.getY() < mc.world.getBottomY() || standPos.getY() >= mc.world.getTopYInclusive()) {
            return false;
        }
        var supportState = mc.world.getBlockState(supportPos);
        if (supportState.isAir() || supportState.isLiquid()) {
            return false;
        }
        var supportShape = supportState.getCollisionShape(mc.world, supportPos, ShapeContext.of(mc.player));
        if (supportShape.isEmpty()) {
            return false;
        }
        if (!isPassableForPath(standPos)) {
            return false;
        }
        BlockPos abovePos = new BlockPos(standPos.getX(), standPos.getY() + 1, standPos.getZ());
        return isPassableForPath(abovePos);
    }

    private static boolean isPassableForPath(BlockPos pos) {
        if (mc.world == null || mc.player == null) {
            return false;
        }
        var state = mc.world.getBlockState(pos);
        if (state.isLiquid()) {
            return false;
        }
        return state.getCollisionShape(mc.world, pos, ShapeContext.of(mc.player))
                .isEmpty();
    }

    public boolean canRun() {
        return currentWorkingInstance == null
                || currentWorkingInstance.val() == this
                || currentWorkingInstance.index() < Tasks.getTick() - 10;
    }

    public boolean isPathing() {
        return engine.isPathing();
    }

    /** Whether {@code goal} is the current goal and Baritone found no path to it. */
    public boolean isGoalUnreachable(IPathGoal goal) {
        return Objects.equals(engine.getCurrentGoal(), goal) && engine.isGoalUnreachable();
    }

    /**
     * Whether a discharge can still find a place for the items: storage not scanned yet, containers left to
     * explore, a current or known discharge container, or a chest / empty shulker box to expand the storage.
     */
    public boolean hasDischargeContainer() {
        if (!storageScanned || currentDischargeActionTarget != null || !dischargeSource.isEmpty()) {
            return true;
        }
        if (storageManager.hasPendingExplore()
                || storageManager.exploreStream().findAny().isPresent()) {
            return true;
        }
        if (!SchedularSettings.INSTANCE.enableAutoExpandChest.get()
                && !SchedularSettings.INSTANCE.enableAutoExpandShulker.get()) {
            return false;
        }
        return currentWaitingOpenContainer != null
                || !optionalHasShulkerBoxOrChestSource.isEmpty()
                || InventoryUtils.findPlayerItem(this::canUseToExpandStorage, false, false) != null;
    }

    public boolean isProcessing() {
        return machine.getState() == State.PROCESS.ordinal();
    }

    public static boolean isCurrentPathing() {
        return currentWorkingInstance != null && currentWorkingInstance.val().isPathing();
    }

    public void disable() {
        enable = false;
        ensureEnd(this);
        reset();
    }

    public void tickPathing(ClientPlayerEntity player) {
        renderCollector.clear();
        if (active != null) {
            enable = active.getAsBoolean();
        }
        if (!enable) {
            disable();
            return;
        }
        if (canRun()) {
            engine.setCanMine(canMine.getAsBoolean());
            ensureStart(this);
        } else {
            engine.sumitGoal(null);
            return;
        }
        if (this.player != player) {
            this.player = player;
            machine.setState(State.NONE.ordinal());
        }
        storageManager.tick();
        if (SchedularSettings.INSTANCE.holdReset.get().isAllPressed()) {
            reset();
            SchedularSettings.INSTANCE.logHoldReset();
        } else if (SchedularSettings.INSTANCE.pause.get()) {
            SchedularSettings.INSTANCE.logPause();
            engine.sumitGoal(null);
        } else {
            machine.step();
        }
        replenishSource.removeIf(pos -> !storageManager.contains(pos));
        dischargeSource.removeIf(pos -> !storageManager.contains(pos));
        optionalHasShulkerBoxOrChestSource.removeIf(pos -> !storageManager.contains(pos));
        classifiedSource.removeIf(pos -> !storageManager.contains(pos));
        if (SchedularSettings.INSTANCE.enableRender.get()) {
            int replenishColor =
                    SchedularSettings.INSTANCE.colorReplenishment.get().withAlpha(255);
            int dischargeColor = SchedularSettings.INSTANCE.colorDischarge.get().withAlpha(255);
            int supportColor =
                    SchedularSettings.INSTANCE.colorShulkerSupport.get().withAlpha(255);
            int goalColor = SchedularSettings.INSTANCE.colorGoal.get().withAlpha(255);
            for (var pos : replenishSource) {
                renderCollector.submit(pos.getBoundingBox(), replenishColor);
            }
            for (var pos : dischargeSource) {
                renderCollector.submit(pos.getBoundingBox(), dischargeColor);
            }
            for (var pos : optionalHasShulkerBoxOrChestSource) {
                renderCollector.submit(pos.getBoundingBox(), supportColor);
            }
            IPathGoal goal = engine.getCurrentGoal();
            if (goal != null) {
                Vec3d sample = goal.sample();
                if (sample != null) {
                    renderCollector.submit(new Box(sample.add(-0.4, 0, -0.4), sample.add(0.4, 0.8, 0.4)), goalColor);
                }
            }
        }
    }

    public void renderPathing(Event<Render3D> event) {
        if (!SchedularSettings.INSTANCE.enableRender.get()) {
            return;
        }
        RenderUtils.startDrawVirtual(event.context.stack());
        try {
            renderCollector.render3D(event.context.stack(), event.context.partialTicks());
        } finally {
            RenderUtils.stopDrawVirtual(event.context.stack());
        }
    }

    static enum State {
        NONE,
        INITIALIZE_EXPLORE,
        REPLENISH,
        PROCESS,
        DISCHARGE,
        REPLENISH_CHEST_OR_SHULKER;
    }

    public interface PathingEngine {
        void tick();

        void sumitGoal(IPathGoal pos);

        IPathGoal getCurrentGoal();

        void start();

        void end();

        boolean isPathing();

        /**
         * True once the submitted goal counts as unreachable: Baritone has shown no reaction to it (no rotation
         * override, no WASD control) for NO_REACTION_MILLIS of real time since it was submitted or last reacted.
         * Cleared by submitting a different goal.
         */
        default boolean isGoalUnreachable() {
            return false;
        }

        void setCanMine(boolean canMine);
    }

    public static class NonePathingEngine implements PathingEngine {
        IPathGoal currentGoal = null;
        boolean canMine;

        @Override
        public void tick() {}

        @Override
        public void sumitGoal(IPathGoal pos) {}

        @Override
        public IPathGoal getCurrentGoal() {
            return currentGoal;
        }

        @Override
        public void start() {}

        @Override
        public void end() {}

        @Override
        public boolean isPathing() {
            return false;
        }

        @Override
        public void setCanMine(boolean canMine) {
            this.canMine = canMine;
        }
    }

    public static class BaritonePathingEngine implements PathingEngine {
        // a submitted goal Baritone shows no reaction to (no rotation override, no WASD control) for this long in
        // real time counts as unreachable: it is not resubmitted again until another goal is submitted
        static final long NO_REACTION_MILLIS = 5000L;
        // a goal Baritone dropped (idle, goal not reached) is resubmitted at most this often
        static final long RESUBMIT_MILLIS = 250L;
        IPathGoal lastSumitGoal = null;
        boolean canMine = false;
        boolean storedValue;
        boolean started = false;
        long submitMillis;
        long lastReactionMillis;

        @Override
        public void tick() {}

        /** Baritone steers the player: it overrides the move rotation or drives the movement keys. */
        private static boolean isBaritoneReacting(BaritoneHooks hooks) {
            if (mc.player == null) {
                return false;
            }
            if (hooks.isBaritoneControllingMovement()) {
                return true;
            }
            Rotation rotation = hooks.getBaritoneCurrentMoveRot(mc.player);
            return rotation.yaw() != null || rotation.pitch() != null;
        }

        private void observeReaction(BaritoneHooks hooks, long now) {
            if (lastSumitGoal != null && isBaritoneReacting(hooks)) {
                lastReactionMillis = now;
            }
        }

        @Override
        public void sumitGoal(IPathGoal pos) {
            if (pos != null && pos.isInGoal(mc.player.getPos())) {
                pos = null;
            }
            BaritoneHooks hooks = BaritoneHooks.getInstance();
            long now = System.currentTimeMillis();
            if (Objects.equals(pos, lastSumitGoal)) {
                if (pos == null) {
                    if (!hooks.isBaritoneGoalPathingActive()) {
                        return;
                    }
                } else {
                    observeReaction(hooks, now);
                    if (now - lastReactionMillis >= NO_REACTION_MILLIS) {
                        // given up: no reaction for NO_REACTION_MILLIS since the submit / the last reaction
                        return;
                    }
                    if (hooks.isBaritoneGoalPathingActive() || now - submitMillis < RESUBMIT_MILLIS) {
                        return;
                    }
                }
            } else {
                // a new goal: the no-reaction time counts from its submit
                lastReactionMillis = now;
            }
            lastSumitGoal = pos;
            submitMillis = now;
            hooks.setBaritoneCurrentGoal(pos);
        }

        @Override
        public boolean isGoalUnreachable() {
            if (lastSumitGoal == null) {
                return false;
            }
            long now = System.currentTimeMillis();
            observeReaction(BaritoneHooks.getInstance(), now);
            return now - lastReactionMillis >= NO_REACTION_MILLIS;
        }

        @Override
        public IPathGoal getCurrentGoal() {
            return lastSumitGoal;
        }

        @Override
        public void start() {
            if (!started) {
                started = true;
                ValueAccessor<Boolean> bl = BaritoneHooks.getInstance().getSetting("allowBreak");
                storedValue = bl.getValue();
                bl.setValue(canMine);
            }
        }

        @Override
        public void end() {
            if (started) {
                started = false;
                ValueAccessor<Boolean> bl = BaritoneHooks.getInstance().getSetting("allowBreak");
                bl.setValue(storedValue);
            }
        }

        @Override
        public boolean isPathing() {
            return lastSumitGoal != null && BaritoneHooks.getInstance().isBaritoneGoalPathingActive();
        }

        @Override
        public void setCanMine(boolean canMine) {
            if (this.canMine == canMine) {
                return;
            }
            this.canMine = canMine;
            if (started) {
                ValueAccessor<Boolean> bl = BaritoneHooks.getInstance().getSetting("allowBreak");
                bl.setValue(canMine);
            }
        }
    }
}
