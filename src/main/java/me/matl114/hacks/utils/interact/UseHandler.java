package me.matl114.hacks.utils.interact;

import me.matl114.hacks.InteractionTasks;
import me.matl114.hacks.utils.move.Rotation;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;

/**
 * Abstraction of {@code interactItem}: uses the item in {@code hand} while facing {@code rotation}. An empty component
 * of {@code rotation} puts no requirement on that angle.
 */
@FunctionalInterface
public non-sealed interface UseHandler extends InteractHandler {
    UseHandler DEFAULT = InteractionTasks::interactItem;

    ActionResult interact(Hand hand, Rotation rotation);
}
