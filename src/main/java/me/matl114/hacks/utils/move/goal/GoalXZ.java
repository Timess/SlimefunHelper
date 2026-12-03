package me.matl114.hacks.utils.move.goal;

import net.minecraft.client.MinecraftClient;
import net.minecraft.util.math.Vec3d;

/** Reach block column (x, z) at any height (Baritone GoalXZ). */
public record GoalXZ(int x, int z) implements IPathGoal {
    @Override
    public Vec3d sample() {
        MinecraftClient mc = MinecraftClient.getInstance();
        double y = mc.player == null ? 0.0D : mc.player.getY();
        return new Vec3d(x + 0.5D, y, z + 0.5D);
    }

    @Override
    public boolean isInGoal(Vec3d playerPos) {
        return (int) Math.floor(playerPos.x) == x && (int) Math.floor(playerPos.z) == z;
    }
}
