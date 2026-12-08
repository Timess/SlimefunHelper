package me.matl114.hacks.utils.survival;

import java.util.List;
import java.util.concurrent.CancellationException;
import java.util.concurrent.CompletableFuture;
import java.util.function.BooleanSupplier;
import java.util.function.Predicate;
import me.matl114.hacks.utils.inventory.ReplenishTemplate;
import me.matl114.hacks.utils.survival.replenish.TaskList;
import net.minecraft.client.MinecraftClient;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.component.type.FireworksComponent;
import net.minecraft.entity.EquipmentSlot;
import net.minecraft.entity.player.PlayerInventory;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;

/**
 * Waits for landing, mends Elytra, supplies a safe Elytra,
 * supplies totems, then supplies fireworks. The base manager clears any blocks placed by those tasks afterward.
 */
public class ElytraReplenishManager extends ReplenishManager {
    private static final MinecraftClient mc = MinecraftClient.getInstance();
    private static final int SAFE_DURABILITY = 20;
    private static final Predicate<ItemStack> ELYTRA_NEEDS_MENDING = stack -> stack.isOf(Items.ELYTRA)
            && stack.isDamageable()
            && stack.getMaxDamage() - stack.getDamage() < stack.getMaxDamage() * 0.8D;

    public static final int DEFAULT_TOTEM_THRESHOLD = 2;

    public static boolean isSafeElytra(ItemStack stack) {
        if (stack.isEmpty() || !stack.isOf(Items.ELYTRA)) {
            return false;
        }
        if (stack.get(DataComponentTypes.UNBREAKABLE) != null || !stack.isDamageable()) {
            return true;
        }
        return stack.getMaxDamage() - stack.getDamage() > SAFE_DURABILITY;
    }

    private BooleanSupplier landed = () -> true;
    private int totemThreshold;
    private int totemsToSupply;

    public CompletableFuture<Void> start(BooleanSupplier landed, int totemThreshold) {
        if (isRunning()) {
            cancel(new CancellationException("replaced by a new replenish task"));
        }
        this.landed = landed;
        this.totemThreshold = totemThreshold;
        this.totemsToSupply = Math.max(0, totemThreshold - countTotemsInInventory());
        return super.start();
    }

    public CompletableFuture<Void> start(BooleanSupplier landed) {
        return start(landed, DEFAULT_TOTEM_THRESHOLD);
    }

    @Override
    public CompletableFuture<Void> start() {
        return start(() -> true, DEFAULT_TOTEM_THRESHOLD);
    }

    public boolean isReplenishing() {
        return isRunning();
    }

    @Override
    protected void onStart() {
        setTaskSequence(List.of(
                manager -> landed.getAsBoolean() && !mc.player.isFallFlying() && mc.player.isOnGround(),
                ReplenishManager.xpMending(ELYTRA_NEEDS_MENDING),
                ReplenishManager.when(
                        () -> !isSafeElytra(mc.player.getEquippedStack(EquipmentSlot.CHEST))
                                && !hasSafeElytraInInventory(),
                        () -> TaskList.of(
                                ReplenishManager.findItem(ElytraReplenishManager::isSafeElytra, () -> 1), manager -> {
                                    if (!isSafeElytra(mc.player.getEquippedStack(EquipmentSlot.CHEST))
                                            && !hasSafeElytraInInventory()) {
                                        manager.markFailed();
                                    }
                                    return true;
                                })),
                ReplenishManager.when(
                        () -> totemsToSupply > 0 && countTotemsInInventory() < totemThreshold,
                        () -> ReplenishManager.findItem(
                                stack -> stack.isOf(Items.TOTEM_OF_UNDYING),
                                () -> countTotemsInBackpack()
                                        + Math.min(
                                                totemsToSupply,
                                                Math.min(
                                                        totemThreshold - countTotemsInInventory(),
                                                        Math.max(0, countEmptyInventorySlots() - 1))))),
                new FireworkSupplyTask()));
    }

    private static boolean hasSafeElytraInInventory() {
        if (mc.player == null) {
            return false;
        }
        for (int i = 0; i < 36; i++) {
            if (isSafeElytra(mc.player.getInventory().getStack(i))) {
                return true;
            }
        }
        return false;
    }

    private static int countTotemsInBackpack() {
        if (mc.player == null) {
            return 0;
        }
        int count = 0;
        PlayerInventory inventory = mc.player.getInventory();
        for (int i = 0; i < 36; i++) {
            ItemStack stack = inventory.getStack(i);
            if (stack.isOf(Items.TOTEM_OF_UNDYING)) {
                count += stack.getCount();
            }
        }
        return count;
    }

    private static int countTotemsInInventory() {
        if (mc.player == null) {
            return 0;
        }
        PlayerInventory inventory = mc.player.getInventory();
        ItemStack offhand = inventory.getStack(PlayerInventory.OFF_HAND_SLOT);
        return countTotemsInBackpack() + (offhand.isOf(Items.TOTEM_OF_UNDYING) ? offhand.getCount() : 0);
    }

    private static int countEmptyInventorySlots() {
        if (mc.player == null) {
            return 0;
        }
        int count = 0;
        for (int i = 0; i < 36; i++) {
            if (mc.player.getInventory().getStack(i).isEmpty()) {
                count++;
            }
        }
        return count;
    }

    /**
     * Plain firework rocket (no explosions) with the given flight duration; matching ignores components outside
     * {@link ReplenishTemplate} such as custom_data.
     */
    public static ReplenishTemplate fireworkTemplate(int duration) {
        ItemStack stack = new ItemStack(Items.FIREWORK_ROCKET);
        stack.set(DataComponentTypes.FIREWORKS, new FireworksComponent(duration, List.of()));
        return ReplenishTemplate.of(stack);
    }

    private static int countFireworks(ReplenishTemplate template) {
        if (mc.player == null) {
            return 0;
        }
        int count = 0;
        for (int i = 0; i < 36; i++) {
            ItemStack stack = mc.player.getInventory().getStack(i);
            if (template.match(stack)) {
                count += stack.getCount();
            }
        }
        return count;
    }

    private static int countFireworkCapacity(ReplenishTemplate template) {
        if (mc.player == null) {
            return 0;
        }
        int stacks = 0;
        for (int i = 0; i < 36; i++) {
            if (template.match(mc.player.getInventory().getStack(i))) {
                stacks++;
            }
        }
        return 64 * (stacks + Math.max(0, countEmptyInventorySlots() - 1));
    }

    private static int countFireworks() {
        if (mc.player == null) {
            return 0;
        }
        int count = 0;
        for (int i = 0; i < 36; i++) {
            ItemStack stack = mc.player.getInventory().getStack(i);
            if (stack.isOf(Items.FIREWORK_ROCKET)) {
                count += stack.getCount();
            }
        }
        return count;
    }

    private static final class FireworkSupplyTask extends TaskList {
        private int duration = 3;
        private int beforeCount;
        private boolean stepStarted;

        @Override
        public boolean onTick(ReplenishManager manager) {
            ReplenishTemplate template = fireworkTemplate(duration);
            if (!stepStarted) {
                int currentCount = countFireworks(template);
                int requestedCount = countFireworkCapacity(template);
                if (requestedCount <= currentCount) {
                    return true;
                }
                beforeCount = currentCount;
                stepStarted = true;
                setTasks(ReplenishManager.replenishItem(template, requestedCount));
            }
            if (!super.onTick(manager)) {
                return false;
            }
            if (countFireworks(template) > beforeCount || duration == 1) {
                if (countFireworks() == 0) {
                    manager.markFailed();
                }
                return true;
            }
            duration--;
            stepStarted = false;
            return false;
        }
    }
}
