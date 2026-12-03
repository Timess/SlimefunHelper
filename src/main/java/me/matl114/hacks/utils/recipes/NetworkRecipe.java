package me.matl114.hacks.utils.recipes;

import java.util.List;
import java.util.Optional;
import me.matl114.hacks.RecipeTasks;
import net.minecraft.client.MinecraftClient;
import net.minecraft.item.ItemStack;
import net.minecraft.recipe.Ingredient;
import net.minecraft.recipe.NetworkRecipeId;
import net.minecraft.recipe.RecipeDisplayEntry;
import net.minecraft.registry.Registries;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.util.Identifier;
import net.minecraft.util.context.ContextParameterMap;

public record NetworkRecipe(
        RecipeDisplayEntry entry, ItemStack workType, ItemStack output, RecipeIngredient[] ingredient)
        implements WrapRecipe {
    public static NetworkRecipe of(RecipeDisplayEntry entry, ContextParameterMap context) {
        return new NetworkRecipe(
                entry,
                entry.display().craftingStation().getFirst(context),
                entry.display().result().getFirst(context),
                RecipeTasks.transfer3x3RecipeDisplay(entry.display(), context));
    }

    @Override
    public String recipeType() {
        return Registries.ITEM.getId(workType.getItem()).toString();
    }

    @Override
    public String recipeId() {
        return Identifier.ofVanilla(String.valueOf(entry.id().index())).toString();
    }

    @Override
    public void place(ScreenHandler screenHandler, boolean craftAll) {
        MinecraftClient client = MinecraftClient.getInstance();
        if (client.interactionManager != null) {
            client.interactionManager.clickRecipe(screenHandler.syncId, entry.id(), craftAll);
        }
    }

    @Override
    public List<Ingredient> getIngredients() {
        RecipeDisplayEntry entry =
                MinecraftClient.getInstance().player.getRecipeBook().recipes.get(entry().id());
        if (entry == null) {
            return List.of();
        }
        return entry.craftingRequirements().orElse(List.of());
    }

    @Override
    public Optional<NetworkRecipeId> getInternalId() {
        return Optional.ofNullable(entry.id());
    }
}
