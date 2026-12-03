package me.matl114.hacks.utils.interact;

import java.util.function.Predicate;
import javax.annotation.Nullable;
import me.matl114.hacks.InteractionTasks;
import me.matl114.hacks.InvTasks;
import me.matl114.hacks.modules.interact.Interact;
import me.matl114.hacks.modules.inv.InvExtra;
import me.matl114.hacks.utils.InteractUtils;
import me.matl114.hacks.utils.player.InteractResult;
import me.matl114.utils.InventoryUtils;
import net.minecraft.block.AnvilBlock;
import net.minecraft.block.Block;
import net.minecraft.block.BlockState;
import net.minecraft.block.Blocks;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.screen.slot.Slot;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.math.BlockPos;

/** A manager for blocks that open a work screen on use and keep no contents. */
public final class WorkStationPlaceManager extends ContainerPlaceManager {
    private final Predicate<BlockState> stationBlock;
    private final Block placeBlock;
    private final Predicate<ItemStack> placeItem;

    public WorkStationPlaceManager(
            Predicate<BlockState> stationBlock, Block placeBlock, Predicate<ItemStack> placeItem) {
        this.stationBlock = stationBlock;
        this.placeBlock = placeBlock;
        this.placeItem = placeItem;
    }

    public static WorkStationPlaceManager craftingTable() {
        return of(Blocks.CRAFTING_TABLE);
    }

    public static WorkStationPlaceManager anvil() {
        return new WorkStationPlaceManager(
                state -> state.getBlock() instanceof AnvilBlock,
                Blocks.ANVIL,
                stack -> stack.isOf(Items.ANVIL) || stack.isOf(Items.CHIPPED_ANVIL) || stack.isOf(Items.DAMAGED_ANVIL));
    }

    public static WorkStationPlaceManager smithingTable() {
        return of(Blocks.SMITHING_TABLE);
    }

    public static WorkStationPlaceManager stonecutter() {
        return of(Blocks.STONECUTTER);
    }

    public static WorkStationPlaceManager grindstone() {
        return of(Blocks.GRINDSTONE);
    }

    public static WorkStationPlaceManager loom() {
        return of(Blocks.LOOM);
    }

    public static WorkStationPlaceManager cartographyTable() {
        return of(Blocks.CARTOGRAPHY_TABLE);
    }

    private static WorkStationPlaceManager of(Block block) {
        return new WorkStationPlaceManager(state -> state.isOf(block), block, stack -> stack.isOf(block.asItem()));
    }

    @Override
    protected boolean isContainerBlock(BlockPos pos) {
        return stationBlock.test(mc.world.getBlockState(pos));
    }

    @Override
    protected boolean canOpen(BlockPos pos, BlockState state) {
        return stationBlock.test(state) || state.isOf(placeBlock);
    }

    @Override
    @Nullable
    protected BlockState getBlockPlacement(BlockHitResult hit) {
        return InteractUtils.getBlockPlacement(placeBlock, mc.player, mc.world, hit);
    }

    @Override
    public boolean hasPlaceItem(@Nullable Slot itemSlot) {
        return itemSlot != null
                ? placeItem.test(itemSlot.getStack())
                : InventoryUtils.findPlayerItem(placeItem, false, false) != null;
    }

    @Override
    protected InteractResult interactPlace(BlockHitResult hit, BlockState targetState, @Nullable Slot itemSlot) {
        Runnable restore;
        if (itemSlot != null) {
            var handler = InvTasks.getCurrentServerScreenHandler(mc.player);
            var screenSlotIndex = handler.getSlotIndex(itemSlot.inventory, itemSlot.getIndex());
            if (screenSlotIndex.isEmpty() || !placeItem.test(itemSlot.getStack())) {
                return InteractResult.UNREACHABLE_STATE;
            }
            restore = InvExtra.INSTANCE.swapInventorySlotToHand(screenSlotIndex.getAsInt());
        } else {
            var stack = InventoryUtils.findPlayerItem(placeItem, false, false);
            if (stack == null) return InteractResult.UNREACHABLE_STATE;
            restore = InvExtra.INSTANCE.swapItemToHand(stack.index(), false);
        }
        if (restore == null) return InteractResult.UNREACHABLE_STATE;
        try {
            return Interact.INSTANCE.interactPlaceBlock(hit, targetState);
        } finally {
            InteractionTasks.finishInteractGhostHand(Interact.INSTANCE.blockMode.get(), restore);
        }
    }
}
