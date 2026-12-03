package me.matl114.hacks.utils.recipes;

import net.minecraft.item.ItemStack;
import net.minecraft.recipe.ArmorDyeRecipe;
import net.minecraft.recipe.BannerDuplicateRecipe;
import net.minecraft.recipe.BookCloningRecipe;
import net.minecraft.recipe.CraftingRecipe;
import net.minecraft.recipe.FireworkRocketRecipe;
import net.minecraft.recipe.FireworkStarFadeRecipe;
import net.minecraft.recipe.FireworkStarRecipe;
import net.minecraft.recipe.MapCloningRecipe;
import net.minecraft.recipe.MapExtendingRecipe;
import net.minecraft.recipe.RepairItemRecipe;
import net.minecraft.recipe.ShieldDecorationRecipe;
import net.minecraft.recipe.TippedArrowRecipe;
import net.minecraft.recipe.book.CraftingRecipeCategory;
import net.minecraft.recipe.input.CraftingRecipeInput;
import net.minecraft.registry.RegistryWrapper;
import net.minecraft.world.World;

public final class SpecialCraftingRules {
    private SpecialCraftingRules() {}

    private abstract static class VanillaRule<T extends CraftingRecipe> implements SpecialCraftingRule {
        private final T recipe;

        private VanillaRule(T recipe) {
            this.recipe = recipe;
        }

        @Override
        public boolean matches(CraftingRecipeInput input, World world) {
            return recipe.matches(input, world);
        }

        @Override
        public ItemStack craft(CraftingRecipeInput input, RegistryWrapper.WrapperLookup registries) {
            return recipe.craft(input, registries);
        }
    }

    public static final class ArmorDye extends VanillaRule<ArmorDyeRecipe> {
        public ArmorDye() {
            super(new ArmorDyeRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class BannerDuplicate extends VanillaRule<BannerDuplicateRecipe> {
        public BannerDuplicate() {
            super(new BannerDuplicateRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class BookCloning extends VanillaRule<BookCloningRecipe> {
        public BookCloning() {
            super(new BookCloningRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class FireworkRocket extends VanillaRule<FireworkRocketRecipe> {
        public FireworkRocket() {
            super(new FireworkRocketRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class FireworkStar extends VanillaRule<FireworkStarRecipe> {
        public FireworkStar() {
            super(new FireworkStarRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class FireworkStarFade extends VanillaRule<FireworkStarFadeRecipe> {
        public FireworkStarFade() {
            super(new FireworkStarFadeRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class MapCloning extends VanillaRule<MapCloningRecipe> {
        public MapCloning() {
            super(new MapCloningRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class MapExtending extends VanillaRule<MapExtendingRecipe> {
        public MapExtending() {
            super(new MapExtendingRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class MapLocking implements SpecialCraftingRule {
        @Override
        public boolean matches(CraftingRecipeInput input, World world) {
            return false;
        }

        @Override
        public ItemStack craft(CraftingRecipeInput input, RegistryWrapper.WrapperLookup registries) {
            return ItemStack.EMPTY;
        }
    }

    public static final class NetheriteUpgrade implements SpecialCraftingRule {
        @Override
        public boolean matches(CraftingRecipeInput input, World world) {
            return false;
        }

        @Override
        public ItemStack craft(CraftingRecipeInput input, RegistryWrapper.WrapperLookup registries) {
            return ItemStack.EMPTY;
        }
    }

    public static final class RepairItem extends VanillaRule<RepairItemRecipe> {
        public RepairItem() {
            super(new RepairItemRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class ShieldDecoration extends VanillaRule<ShieldDecorationRecipe> {
        public ShieldDecoration() {
            super(new ShieldDecorationRecipe(CraftingRecipeCategory.MISC));
        }
    }

    public static final class TippedArrow extends VanillaRule<TippedArrowRecipe> {
        public TippedArrow() {
            super(new TippedArrowRecipe(CraftingRecipeCategory.MISC));
        }
    }
}
