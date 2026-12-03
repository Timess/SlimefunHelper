package me.matl114.events.impl;

import java.util.List;
import java.util.Optional;
import net.minecraft.item.ItemStack;
import net.minecraft.recipe.Ingredient;
import net.minecraft.recipe.NetworkRecipeId;
import net.minecraft.screen.ScreenHandler;

public interface RecipeClickable {
    default Optional<NetworkRecipeId> getInternalId() {
        return Optional.empty();
    }

    public List<Ingredient> getIngredients();

    public ItemStack getResultItem();

    public void place(ScreenHandler screenHandler, boolean craftAll);

    default void place(ScreenHandler screenHandler) {
        place(screenHandler, true);
    }
}
