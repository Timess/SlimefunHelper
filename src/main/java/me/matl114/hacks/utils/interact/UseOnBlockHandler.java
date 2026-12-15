package me.matl114.hacks.utils.interact;

import me.matl114.hacks.InteractionTasks;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;
import net.minecraft.util.hit.BlockHitResult;

/** Abstraction of {@code interactBlock}: uses the item in {@code hand} on a block. */
@FunctionalInterface
public non-sealed interface UseOnBlockHandler extends InteractHandler {
    UseOnBlockHandler DEFAULT = InteractionTasks::interactBlock;

    ActionResult interact(Hand hand, BlockHitResult hitResult);
}
