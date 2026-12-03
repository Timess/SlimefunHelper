package me.matl114.hacks.utils.survival.replenish;

import static me.matl114.hacks.utils.survival.ReplenishManager.findNearestDrop;

import java.util.Objects;
import java.util.function.Predicate;
import java.util.function.Supplier;
import me.matl114.hacks.utils.survival.ReplenishManager;
import net.minecraft.entity.ItemEntity;
import net.minecraft.item.ItemStack;
import net.minecraft.util.math.Vec3d;

/**
 * Moves onto the drop matching the predicate that is nearest to {@code center} (within {@code radius} of it);
 * done as soon as none is left. A null center means nothing to pick up.
 */
public class PickItemTask implements Task {

    private final Supplier<Vec3d> center;
    private final double radius;
    private final Predicate<ItemStack> predicate;

    public PickItemTask(Supplier<Vec3d> center, double radius, Predicate<ItemStack> predicate) {
        this.center = Objects.requireNonNull(center, "center");
        this.radius = radius;
        this.predicate = Objects.requireNonNull(predicate, "predicate");
    }

    @Override
    public boolean onTick(ReplenishManager manager) {
        Vec3d from = center.get();
        ItemEntity nearest = from == null ? null : findNearestDrop(from, radius, predicate);
        if (nearest != null) {
            manager.submitAdjustGoal(nearest.getPos());
            return false;
        }
        return true;
    }
}
