package me.matl114.hacks.utils.interact;

import java.util.Objects;
import me.matl114.hacks.utils.move.Rotation;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;
import net.minecraft.util.hit.BlockHitResult;

/**
 * Result of running one interaction task.
 *
 * <p>{@link Status} only reports a state. {@link UseOnBlock} and {@link UseItem} are successful results that carry
 * every parameter of their interaction, and {@link #interact()} performs it through their {@link #handler()}.
 */
public sealed interface TaskAction permits TaskAction.Status, TaskAction.UseOnBlock, TaskAction.UseItem {
    enum Action {
        SUCCESS,
        PAUSE,
        DROP,
        TERMINATE
    }

    Action action();

    /** The handler that performs the interaction, or {@code null} for a plain {@link Status}. */
    InteractHandler handler();

    /** The hand the interaction uses, or {@code null} for a plain {@link Status}. */
    Hand hand();

    /** Performs the interaction with the carried parameters; a {@link Status} performs nothing. */
    ActionResult interact();

    /** A state with no interaction to perform. */
    record Status(Action action) implements TaskAction {
        public Status {
            Objects.requireNonNull(action, "action");
        }

        @Override
        public InteractHandler handler() {
            return null;
        }

        @Override
        public Hand hand() {
            return null;
        }

        @Override
        public ActionResult interact() {
            return ActionResult.PASS;
        }
    }

    /** Successful result that uses the item in {@code hand} on {@code hitResult}. */
    record UseOnBlock(UseOnBlockHandler handler, Hand hand, BlockHitResult hitResult) implements TaskAction {
        public UseOnBlock {
            handler = Objects.requireNonNullElse(handler, UseOnBlockHandler.DEFAULT);
            hand = Objects.requireNonNullElse(hand, Hand.MAIN_HAND);
            Objects.requireNonNull(hitResult, "hitResult");
        }

        public UseOnBlock(Hand hand, BlockHitResult hitResult) {
            this(UseOnBlockHandler.DEFAULT, hand, hitResult);
        }

        @Override
        public Action action() {
            return Action.SUCCESS;
        }

        @Override
        public ActionResult interact() {
            return handler.interact(hand, hitResult);
        }
    }

    /**
     * Successful result that uses the item in {@code hand} while facing {@code rotation}. {@link Rotation#EMPTY} (or
     * an empty component) puts no requirement on that angle.
     */
    record UseItem(UseHandler handler, Hand hand, Rotation rotation) implements TaskAction {
        public UseItem {
            handler = Objects.requireNonNullElse(handler, UseHandler.DEFAULT);
            hand = Objects.requireNonNullElse(hand, Hand.MAIN_HAND);
            rotation = Objects.requireNonNullElse(rotation, Rotation.EMPTY);
        }

        public UseItem(Hand hand, Rotation rotation) {
            this(UseHandler.DEFAULT, hand, rotation);
        }

        public UseItem(Hand hand) {
            this(UseHandler.DEFAULT, hand, Rotation.EMPTY);
        }

        @Override
        public Action action() {
            return Action.SUCCESS;
        }

        @Override
        public ActionResult interact() {
            return handler.interact(hand, rotation);
        }
    }
}
