package me.matl114.hacks.utils.move.travel;

import me.matl114.accessors.hacks.PlayerNoFallStatusAccess;
import me.matl114.hacks.MovTasks;
import net.minecraft.util.math.Vec3d;
import org.jetbrains.annotations.MustBeInvokedByOverriders;

/**
 * Base of the travels that move the player by motion or packets instead of gliding: the void modes and the velocity
 * mode. The arrival may leave the player mid air, so it lands softly.
 */
public abstract class AbstractMotionTravel extends AbstractTravelTask {
    public static final String SPEED = "speed";

    /** Lands the player softly: the arrival may leave it mid air. */
    @Override
    @MustBeInvokedByOverriders
    public void onFinish() {
        super.onFinish();
        if (mc.player != null) {
            mc.player.setOnGround(false);
            PlayerNoFallStatusAccess.of(mc.player).setForceNoFall(true);
        }
    }

    /**
     * Moves the player by {@code delta} with packets, then {@link #checkFinish()}; a zero delta only resends the
     * position.
     *
     * @return true when the travel has ended
     */
    protected final boolean moveAndCheckFinish(Vec3d delta) {
        if (delta.length() == 0) {
            MovTasks.moveToWithPackets(mc.player.getPos(), null);
            return false;
        }
        MovTasks.moveToWithPackets(mc.player.getPos().add(delta), false);
        return checkFinish();
    }
}
