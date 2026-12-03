package me.matl114.hacks.utils.recipes;

import me.matl114.managers.config.ConfigEnum;
import net.minecraft.item.BannerItem;
import net.minecraft.item.DyeItem;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.recipe.input.CraftingRecipeInput;
import net.minecraft.registry.RegistryWrapper;
import net.minecraft.world.World;

public enum SpecialCraftingType implements ConfigEnum {
    BANNER_DUPLICATE(
            "crafting_special_bannerduplicate",
            "two matching banners",
            new SpecialCraftingRules.BannerDuplicate(),
            Items.WHITE_BANNER,
            true),
    BOOK_CLONING(
            "crafting_special_bookcloning",
            "written book + blank books",
            new SpecialCraftingRules.BookCloning(),
            Items.WRITTEN_BOOK,
            false),
    FIREWORK_ROCKET(
            "crafting_special_firework_rocket",
            "paper + 1-3 gunpowder + optional firework stars",
            new SpecialCraftingRules.FireworkRocket(),
            Items.FIREWORK_ROCKET,
            true),
    FIREWORK_STAR_FADE(
            "crafting_special_firework_star_fade",
            "firework star + dye",
            new SpecialCraftingRules.FireworkStarFade(),
            Items.FIREWORK_STAR,
            false),
    MAP_CLONING(
            "crafting_special_mapcloning",
            "filled map + empty maps",
            new SpecialCraftingRules.MapCloning(),
            Items.FILLED_MAP,
            false),
    MAP_LOCKING(
            "cartography_map_locking",
            "filled map + glass pane",
            new SpecialCraftingRules.MapLocking(),
            Items.FILLED_MAP,
            false),
    MAP_EXTENDING(
            "crafting_special_mapextending",
            "filled map + 8 paper",
            new SpecialCraftingRules.MapExtending(),
            Items.FILLED_MAP,
            true),
    NETHERITE_UPGRADE(
            "smithing_netherite_upgrade",
            "netherite upgrade template + diamond equipment + netherite ingot",
            new SpecialCraftingRules.NetheriteUpgrade(),
            Items.NETHERITE_SWORD,
            false);

    private final String recipeId;
    private final String inputRule;
    private final SpecialCraftingRule rule;
    private final Item displayOutput;
    private final boolean needsPaper;

    SpecialCraftingType(
            String recipeId, String inputRule, SpecialCraftingRule rule, Item displayOutput, boolean needsPaper) {
        this.recipeId = recipeId;
        this.inputRule = inputRule;
        this.rule = rule;
        this.displayOutput = displayOutput;
        this.needsPaper = needsPaper;
    }

    public String recipeId() {
        return recipeId;
    }

    public String inputRule() {
        return inputRule;
    }

    public Item displayOutput() {
        return displayOutput;
    }

    public boolean needsPaper() {
        return needsPaper;
    }

    public boolean requiresManualPlacement() {
        return this == FIREWORK_ROCKET || this == NETHERITE_UPGRADE;
    }

    public boolean requiresFullBatch() {
        return this != BOOK_CLONING;
    }

    public boolean isCartography() {
        return this == MAP_EXTENDING || this == MAP_CLONING || this == MAP_LOCKING;
    }

    public boolean isProduct(ItemStack stack, RegistryWrapper.WrapperLookup registries) {
        if (stack.isEmpty()) {
            return false;
        }
        return switch (this) {
            case BANNER_DUPLICATE -> stack.getItem() instanceof BannerItem;
            case FIREWORK_STAR_FADE -> stack.isOf(Items.FIREWORK_STAR);
            default -> stack.isOf(displayOutput);
        };
    }

    public boolean matches(CraftingRecipeInput input, World world) {
        return rule.matches(input, world);
    }

    public ItemStack craft(CraftingRecipeInput input, RegistryWrapper.WrapperLookup registries) {
        return rule.craft(input, registries);
    }

    public static boolean isDye(ItemStack stack) {
        return stack.getItem() instanceof DyeItem;
    }

    public static boolean isBanner(ItemStack stack) {
        return stack.getItem() instanceof BannerItem;
    }

    @Override
    public String getConfigEnumType() {
        return "special-crafting-type";
    }
}
