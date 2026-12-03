package me.matl114.hacks.utils.recipes;

import java.util.Arrays;
import java.util.List;
import me.matl114.events.impl.RecipeClickable;
import net.minecraft.item.ItemConvertible;
import net.minecraft.item.ItemStack;
import net.minecraft.recipe.Ingredient;

public interface WrapRecipe extends RecipeEntry, RecipeClickable {
    default List<Ingredient> getIngredients() {
        return Arrays.stream(ingredient())
                .map(s -> Ingredient.ofItems(
                        Arrays.stream(s.matchingStack()).map(ItemStack::getItem).toArray(ItemConvertible[]::new)))
                .toList();
    }

    default ItemStack getResultItem() {
        return this.output();
    }

    ItemStack workType();
}
