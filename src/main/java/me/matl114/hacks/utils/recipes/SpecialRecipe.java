package me.matl114.hacks.utils.recipes;

import java.util.List;
import java.util.Objects;
import java.util.function.Consumer;
import net.minecraft.item.ItemStack;
import net.minecraft.recipe.Ingredient;
import net.minecraft.screen.ScreenHandler;

public record SpecialRecipe(
        String recipeType,
        String recipeId,
        ItemStack workType,
        ItemStack output,
        RecipeIngredient[] ingredient,
        Consumer<ScreenHandler> placer)
        implements WrapRecipe {
    public SpecialRecipe {
        Objects.requireNonNull(recipeType);
        Objects.requireNonNull(recipeId);
        Objects.requireNonNull(workType);
        Objects.requireNonNull(output);
        Objects.requireNonNull(ingredient);
        Objects.requireNonNull(placer);
    }

    @Override
    public List<Ingredient> getIngredients() {
        return List.of();
    }

    @Override
    public ItemStack getResultItem() {
        return null;
    }

    @Override
    public void place(ScreenHandler screenHandler, boolean craftAll) {
        placer.accept(screenHandler);
    }
}
