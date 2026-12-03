package me.matl114.hacks.utils.interact;

import javax.annotation.Nullable;
import me.matl114.hacks.InteractionTasks;
import me.matl114.hacks.InvTasks;
import me.matl114.hacks.modules.interact.Interact;
import me.matl114.hacks.modules.inv.InvExtra;
import me.matl114.hacks.utils.InteractUtils;
import me.matl114.hacks.utils.player.InteractResult;
import me.matl114.utils.InventoryUtils;
import net.minecraft.block.BlockState;
import net.minecraft.block.Blocks;
import net.minecraft.block.ShulkerBoxBlock;
import net.minecraft.block.entity.ShulkerBoxBlockEntity;
import net.minecraft.item.BlockItem;
import net.minecraft.screen.slot.Slot;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.math.BlockPos;

public final class ShulkerBoxContainerPlaceManager extends ContainerPlaceManager {
    public ShulkerBoxContainerPlaceManager() {}

    @Override
    protected boolean isContainerBlock(BlockPos pos) {
        return mc.world.getBlockEntity(pos) instanceof ShulkerBoxBlockEntity;
    }

    @Override
    protected boolean canOpen(BlockPos pos, BlockState state) {
        return state.getBlock() instanceof ShulkerBoxBlock && InteractUtils.canShulkerOpen(mc.world, pos, state);
    }

    @Override
    @Nullable
    protected BlockState getBlockPlacement(BlockHitResult hit) {
        return InteractUtils.getBlockPlacement(Blocks.SHULKER_BOX, mc.player, mc.world, hit);
    }

    @Override
    public boolean hasPlaceItem(@Nullable Slot itemSlot) {
        return itemSlot != null
                ? isShulkerBoxItem(itemSlot.getStack())
                : InventoryUtils.findPlayerItem(ShulkerBoxContainerPlaceManager::isShulkerBoxItem, false, false)
                        != null;
    }

    @Override
    protected InteractResult interactPlace(BlockHitResult hit, BlockState targetState, @Nullable Slot itemSlot) {
        Runnable restore;
        if (itemSlot != null) {
            var handler = InvTasks.getCurrentServerScreenHandler(mc.player);
            var screenSlotIndex = handler.getSlotIndex(itemSlot.inventory, itemSlot.getIndex());
            if (screenSlotIndex.isEmpty() || !isShulkerBoxItem(itemSlot.getStack())) {
                return InteractResult.UNREACHABLE_STATE;
            }
            restore = InvExtra.INSTANCE.swapInventorySlotToHand(screenSlotIndex.getAsInt());
        } else {
            var stack = InventoryUtils.findPlayerItem(ShulkerBoxContainerPlaceManager::isShulkerBoxItem, false, false);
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

    private static boolean isShulkerBoxItem(net.minecraft.item.ItemStack stack) {
        return stack.getItem() instanceof BlockItem item && item.getBlock() instanceof ShulkerBoxBlock;
    }
}
