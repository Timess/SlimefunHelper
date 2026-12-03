package me.matl114.events.impl;

import java.util.List;
import java.util.Optional;
import net.minecraft.client.MinecraftClient;
import net.minecraft.item.ItemStack;
import net.minecraft.recipe.Ingredient;
import net.minecraft.recipe.NetworkRecipeId;
import net.minecraft.recipe.RecipeDisplayEntry;
import net.minecraft.recipe.display.SlotDisplayContexts;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.util.context.ContextParameterMap;

public record RecipeClickableImpl(NetworkRecipeId recipeId) implements RecipeClickable {
    public Optional<NetworkRecipeId> getInternalId() {
        return Optional.ofNullable(recipeId);
    }

    @Override
    public List<Ingredient> getIngredients() {
        RecipeDisplayEntry entry =
                MinecraftClient.getInstance().player.getRecipeBook().recipes.get(recipeId);
        if (entry == null) {
            return List.of();
        }
        return entry.craftingRequirements().orElse(List.of());
    }

    @Override
    public ItemStack getResultItem() {
        RecipeDisplayEntry entry =
                MinecraftClient.getInstance().player.getRecipeBook().recipes.get(recipeId);
        if (entry == null) {
            return ItemStack.EMPTY;
        }
        ContextParameterMap contextParameterMap =
                SlotDisplayContexts.createParameters(MinecraftClient.getInstance().world);
        List<ItemStack> stacks = entry.getStacks(contextParameterMap);
        return stacks.isEmpty() ? ItemStack.EMPTY : stacks.get(0);
    }

    @Override
    public void place(ScreenHandler screenHandler, boolean craftAll) {
        MinecraftClient client = MinecraftClient.getInstance();
        if (client.interactionManager != null) {
            client.interactionManager.clickRecipe(screenHandler.syncId, recipeId, true);
        }
    }
}
