package me.matl114.hacks.utils.inventory;

import java.util.List;
import java.util.Objects;
import net.minecraft.component.ComponentType;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;

public record ReplenishTemplate(ItemStack stackTemplate, int hash) {
    public ReplenishTemplate(ItemStack stack) {
        this(stack.copyWithCount(1), hashTemplate(stack));
    }

    public static ReplenishTemplate of(ItemStack stack) {
        return new ReplenishTemplate(stack);
    }

    /** Template of {@code item} with its default components. */
    public static ReplenishTemplate of(Item item) {
        return new ReplenishTemplate(new ItemStack(item));
    }

    private static int hashTemplate(ItemStack stack) {
        int code = stack.getItem().hashCode();
        for (var re : MUST_MATCH) {
            var r = stack.get(re);
            code = 31 * code + (r == null ? 0 : r.hashCode());
        }
        return code;
    }

    public boolean match(ItemStack stack) {
        return canReplenish(stackTemplate, stack);
    }

    @Override
    public boolean equals(Object o) {
        return o == this || (o instanceof ReplenishTemplate temp && match(temp.stackTemplate));
    }

    private static final List<ComponentType<?>> MUST_MATCH = List.of(
            DataComponentTypes.FIREWORKS,
            DataComponentTypes.CONSUMABLE,
            DataComponentTypes.DEATH_PROTECTION,
            DataComponentTypes.POTION_CONTENTS,
            DataComponentTypes.POTION_DURATION_SCALE,
            DataComponentTypes.OMINOUS_BOTTLE_AMPLIFIER);

    @Override
    public int hashCode() {
        return hash;
    }

    public static boolean canReplenish(ItemStack template, ItemStack realStack) {
        return template.isOf(realStack.getItem())
                && MUST_MATCH.stream().allMatch(s -> Objects.equals(template.get(s), realStack.get(s)));
    }
}
