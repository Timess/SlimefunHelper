package me.matl114.hacks.utils.recipes;

import net.minecraft.item.ItemStack;
import net.minecraft.recipe.input.CraftingRecipeInput;
import net.minecraft.registry.RegistryWrapper;
import net.minecraft.world.World;

public interface SpecialCraftingRule {
    boolean matches(CraftingRecipeInput input, World world);

    ItemStack craft(CraftingRecipeInput input, RegistryWrapper.WrapperLookup registries);
}
