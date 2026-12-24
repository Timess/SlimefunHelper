package me.matl114.utils;

import static net.minecraft.component.DataComponentTypes.*;

import com.google.common.collect.ImmutableMap;
import com.google.gson.*;
import com.mojang.serialization.DynamicOps;
import com.mojang.serialization.JsonOps;
import java.util.*;
import java.util.function.Consumer;
import java.util.function.Predicate;
import java.util.function.UnaryOperator;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import javax.annotation.Nonnull;
import me.matl114.bukkit.BukkitItemStackUtils;
import me.matl114.versioned.api.VHideFlag;
import me.matl114.versioned.api.VItem;
import me.matl114.versioned.impl.TooltipHideFlag_v1_21_11;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.network.ClientDynamicRegistryType;
import net.minecraft.component.ComponentType;
import net.minecraft.component.type.*;
import net.minecraft.enchantment.Enchantment;
import net.minecraft.enchantment.Enchantments;
import net.minecraft.entity.EquipmentSlot;
import net.minecraft.entity.attribute.EntityAttribute;
import net.minecraft.entity.attribute.EntityAttributeModifier;
import net.minecraft.entity.attribute.EntityAttributes;
import net.minecraft.item.*;
import net.minecraft.nbt.NbtCompound;
import net.minecraft.nbt.NbtElement;
import net.minecraft.nbt.NbtInt;
import net.minecraft.nbt.NbtString;
import net.minecraft.registry.*;
import net.minecraft.registry.entry.RegistryEntry;
import net.minecraft.text.Style;
import net.minecraft.text.Text;
import net.minecraft.text.TextCodecs;
import net.minecraft.util.Formatting;
import net.minecraft.util.Identifier;
import net.minecraft.util.Unit;
import org.jetbrains.annotations.Nullable;

/** ItemStack component, registry, text, and custom-data helpers. */
public class ItemStackUtils {
    /** Creates a custom item stack builder. */
    public static CustomItemStackBuilder builder() {
        return new CustomItemStackBuilder();
    }

    /** Returns the hide-flag values for the current Minecraft version. */
    public static VHideFlag[] getHideFlags() {
        return TooltipHideFlag_v1_21_11.values();
    }

    /** Creates a predicate that checks whether the stack explicitly overrides the component. */
    public static Predicate<ItemStack> componentPredicate(ComponentType<?> type) {
        return (stack) -> hasInPatch(stack, type);
    }

    /** Creates a predicate that tests the effective component value, including defaults; absent values use nullDefault. */
    public static <T> Predicate<ItemStack> componentPredicate(
            ComponentType<T> type, Predicate<T> test, boolean nullDefault) {
        return (stack) -> {
            var val = stack.get(type);
            if (val != null) {
                return test.test(val);
            } else {
                return nullDefault;
            }
        };
    }

    /** Applies a component-backed tooltip visibility change to an item stack. */
    public interface TooltipsToggle {
        /** Applies the requested tooltip visibility change to the stack. */
        public void apply(ItemStack stack, boolean showInTooltip);

        /** Creates a toggle for a Unit component; showing removes its override and hiding sets Unit.INSTANCE. */
        public static TooltipsToggle byComponent(ComponentType<Unit> type) {
            return ((stack, showInTooltip) -> {
                if (showInTooltip) {
                    stack.remove(type);
                } else {
                    stack.set(type, Unit.INSTANCE);
                }
            });
        }

        /** Creates a toggle for an existing component value; absent components are left unchanged. */
        public static <T> TooltipsToggle onComponent(ComponentType<T> type, ComponentTooltipsToggle<T> toggle) {
            return ((stack, showInTooltips) -> {
                T val = stack.get(type);
                if (val != null) {
                    stack.set(type, toggle.toggle(val, showInTooltips));
                }
            });
        }
    }

    /** Converts a component value for a requested tooltip visibility state. */
    public interface ComponentTooltipsToggle<T> {
        /** Returns a component value for the requested visibility state. */
        T toggle(T val, boolean showInToolTips);
    }

    /** Returns an explicitly patched component value, or null when absent or removed; it does not read defaults. */
    @SuppressWarnings("all")
    public static <T> T getInPatch(ItemStack stack, ComponentType<T> type) {
        if (stack != null && !stack.isEmpty()) {
            var map = stack.components.changedComponents;
            if (map == null) return null;
            var optional = map.get(type);
            return (T) (optional == null ? null : optional.orElse(null));
        }
        return null;
    }

    /** Applies this utility custom-data compatibility heuristic; this is not a general check for any patched component. */
    public static boolean hasInPatch(ItemStack stack) {
        if (stack != null && !stack.isEmpty()) {
            var map = stack.components.changedComponents;
            // add compat to via item 1.20.4
            if (map == null) return false;
            if (map.isEmpty()) return false;
            if (map.size() >= 2) return true;
            if (map.containsKey(CUSTOM_DATA)) {
                // check protocol item
                NbtComponent customData = (NbtComponent) map.get(CUSTOM_DATA).orElse(null);
                if (customData == null || customData.isEmpty()) return false;
                var nbt = customData.nbt;
                Set<String> keys = nbt.getKeys();
                if (keys.size() > 2) return true;
                // we only support Damage , because most of these are from damage
                int val = nbt.get("Damage") instanceof NbtInt nbtInt ? nbtInt.intValue() : 0;
                if (val > 0) return true;
                for (var key : keys) {
                    // viaversion items
                    if (Objects.equals("Damage", key) || key.contains("VV|Protocol")) {
                        continue;
                    }
                    return true;
                }
                return false;
            } else return true;
        }
        return false;
    }

    /** Returns true only when the component has a non-removal value in the stack patch. */
    public static boolean hasInPatch(ItemStack stack, ComponentType<?> type) {
        if (stack != null && !stack.isEmpty()) {
            var map = stack.components.changedComponents;
            if (map == null) return false;
            return map.containsKey(type) && !Objects.equals(Optional.empty(), map.get(type));
        }
        return false;
    }

    /** Sets a component patch value; null removes the patch entry and restores default behavior. */
    public static <T> void setOrRemoveChange(ItemStack stack, ComponentType<T> type, @Nullable T val) {
        if (stack != null && !stack.isEmpty()) {
            var cpmap = stack.components;
            var map = cpmap.changedComponents;
            if (map == null) return;
            boolean shouldChange;
            if (val == null) {
                shouldChange = map.containsKey(type);
            } else {
                var op = map.get(type);
                if (op != null && Objects.equals(val, op.orElse(null))) {
                    shouldChange = false;
                } else shouldChange = true;
            }
            if (shouldChange) {
                // copy before write
                cpmap.onWrite();
                // update the map after copy
                map = cpmap.changedComponents;
                if (val == null) map.remove(type);
                else map.put(type, Optional.of(val));
            }
        }
    }

    /** Records an explicit component removal, overriding the item default. */
    public static <T> void markRemoveAsChange(ItemStack stack, ComponentType<T> type) {
        if (stack != null && !stack.isEmpty()) {
            var cpmap = stack.components;
            var map = cpmap.changedComponents;
            if (map != null) {
                // no need to modify
                if (map.containsKey(type) && map.get(type) == Optional.empty()) return;
                cpmap.onWrite();
                ;
                cpmap.changedComponents.put(type, Optional.empty());
            }
        }
    }

    private static final MinecraftClient mc = MinecraftClient.getInstance();
    private static DynamicRegistryManager staticRegistry;

    /** Returns the identifier of a keyed registry entry. */
    public static <T> Identifier solveDynamic(RegistryEntry<T> entry) {
        return entry.getKey().get().getValue();
    }

    public static class DelegateRegistryWrapperLookup implements RegistryWrapper.WrapperLookup {
        protected static final DelegateRegistryWrapperLookup INSTANCE = new DelegateRegistryWrapperLookup();

        /** Streams all registry keys from the current dynamic registry manager. */
        @Override
        public Stream<RegistryKey<? extends Registry<?>>> streamAllRegistryKeys() {
            return registry().streamAllRegistryKeys();
        }

        /** Looks up a registry wrapper in the current dynamic registry manager. */
        @Override
        public <T> Optional<? extends RegistryWrapper.Impl<T>> getOptional(
                RegistryKey<? extends Registry<? extends T>> registryRef) {
            return registry().getOptional(registryRef);
        }

        /** Creates registry-aware operations using the current dynamic registry manager. */
        public <V> RegistryOps<V> getOps(DynamicOps<V> delegate) {
            return registry().getOps(delegate);
        }
    }

    /** Returns a wrapper lookup that delegates to the current dynamic registry manager. */
    public static RegistryWrapper.WrapperLookup delegate() {
        return DelegateRegistryWrapperLookup.INSTANCE;
    }

    private static DynamicRegistryManager cachedRegistry;

    /** Returns the active server registry manager, or an offline cached or static manager. */
    @Nonnull
    public static DynamicRegistryManager registry() {
        if (mc.getNetworkHandler() != null) {
            return cachedRegistry = mc.getNetworkHandler().getRegistryManager();
        } else {
            // when asking registry() offline, just return the cache value
            if (cachedRegistry != null) {
                return cachedRegistry;
            }
            if (staticRegistry == null) {
                staticRegistry = ClientDynamicRegistryType.createCombinedDynamicRegistries()
                        .getCombinedRegistryManager();
            }
            return staticRegistry;
        }
    }

    private static final Gson GSON = new GsonBuilder().disableHtmlEscaping().create();

    /** Decodes Minecraft text JSON with the current registry; returns null on invalid input or failure. */
    public static Text jsonRawToText(String jsonRaw) {
        try {
            if (jsonRaw == null) return null;
            JsonElement jsonElement = JsonParser.parseString(jsonRaw);
            return jsonElement == null
                    ? null
                    : TextCodecs.CODEC
                            .parse(registry().getOps(JsonOps.INSTANCE), jsonElement)
                            .getOrThrow(JsonParseException::new);
        } catch (Throwable e) {
            return null;
        }
    }

    /** Encodes text as Minecraft JSON with the current registry; returns null on null input or failure. */
    public static String textToJsonRaw(Text text) {
        if (text == null) return null;
        try {
            var re = TextCodecs.CODEC
                    .encodeStart(registry().getOps(JsonOps.INSTANCE), text)
                    .getOrThrow(JsonParseException::new);
            return GSON.toJson(re);
        } catch (Throwable e) {
            return null;
        }
    }

    /** Returns the patched custom name or Text.empty() when absent; the implementation returns non-null despite its Nullable annotation. */
    @Nullable
    public static Text getCustomName(ItemStack stack) {
        var text = getInPatch(stack, CUSTOM_NAME);
        return text == null ? Text.empty() : text;
    }

    /** Sets the custom name; null or empty text removes the override. */
    public static void setCustomName(ItemStack stack, Text text) {
        setOrRemoveChange(stack, CUSTOM_NAME, Objects.equals(text, Text.empty()) ? null : text);
    }

    /** Sets the ordinary enchantment component; the default component removes its override. */
    public static void applyItemEnchant(ItemStack stack, ItemEnchantmentsComponent ench) {
        setOrRemoveChange(stack, ENCHANTMENTS, Objects.equals(ench, ItemEnchantmentsComponent.DEFAULT) ? null : ench);
    }

    /** Returns the patched ordinary enchantments, or the default component when absent. */
    public static ItemEnchantmentsComponent getItemEnchant(ItemStack stack) {
        var itemEnchant = getInPatch(stack, ENCHANTMENTS);
        return itemEnchant == null ? ItemEnchantmentsComponent.DEFAULT : itemEnchant;
    }

    private static final Map<String, EquipmentSlot> NAME_TO_SLOT = new HashMap<>();

    static {
        for (var re : EquipmentSlot.values()) {
            NAME_TO_SLOT.put(re.getName(), re);
        }
    }

    /** Returns the patched attribute modifiers, or the default component when absent. */
    public static AttributeModifiersComponent getEntityModifier(ItemStack stack) {
        var attr = getInPatch(stack, ATTRIBUTE_MODIFIERS);
        return attr == null ? AttributeModifiersComponent.DEFAULT : attr;
    }

    /** Sets the attribute modifiers; the default component removes its override. */
    public static void applyEntityModifier(ItemStack stack, AttributeModifiersComponent data) {
        setOrRemoveChange(
                stack, ATTRIBUTE_MODIFIERS, Objects.equals(data, AttributeModifiersComponent.DEFAULT) ? null : data);
    }

    /** Checks whether the unbreakable component has an explicit non-removal patch value. */
    public static boolean getIsUnbreakable(ItemStack stack) {
        return hasInPatch(stack, UNBREAKABLE);
    }

    /** Sets the unbreakable component; false removes the override rather than recording an explicit removal. */
    public static void setUnbreakable(ItemStack stack, boolean ub) {
        Unit component = getInPatch(stack, UNBREAKABLE);
        if (component == null) {
            setOrRemoveChange(stack, UNBREAKABLE, ub ? Unit.INSTANCE : null);
        } else {
            if (!ub) {
                setOrRemoveChange(stack, UNBREAKABLE, null);
            }
        }
    }

    /** Sets positive damage directly; zero or a negative value removes the damage override. */
    public static void setDamage(ItemStack stack, int damage) {
        if (stack == ItemStack.EMPTY) return;
        if (damage > 0) {
            stack.setDamage(damage);
        } else {
            setOrRemoveChange(stack, DAMAGE, null);
        }
    }

    private static final Style LORE_STYLE =
            Style.EMPTY.withColor(Formatting.DARK_PURPLE).withItalic(true);

    /** Returns a mutable list copy of the patched lore lines; edits to the list do not update the stack. */
    public static List<Text> getLore(ItemStack stack) {
        var itemLore = getInPatch(stack, LORE);
        return itemLore == null ? new ArrayList<>() : new ArrayList<>(itemLore.lines());
    }

    /** Returns the lore component lines without copying; callers should treat the list as read-only. */
    public static List<Text> getLoreReadOnly(ItemStack stack) {
        var itemLore = getInPatch(stack, LORE);
        return itemLore == null ? List.of() : itemLore.lines();
    }

    /** Replaces lore lines; null or an empty list removes the override. */
    public static void setLore(ItemStack itemStack, List<Text> lore) {
        if (lore != null && !lore.isEmpty()) {
            setOrRemoveChange(itemStack, LORE, new LoreComponent(lore));
        } else {
            setOrRemoveChange(itemStack, LORE, null);
        }
    }

    /** Returns lore lines as plain strings without preserving text styling. */
    public static List<String> getLoreString(ItemStack stack) {
        return getLoreReadOnly(stack).stream()
                .map(txt -> txt.getString().replace("§.", ""))
                .collect(Collectors.toCollection(ArrayList::new));
    }

    /** Returns the patched stored enchantments, or the default component when absent. */
    public static ItemEnchantmentsComponent getStoredEnchantment(ItemStack stack) {
        var ench = getInPatch(stack, STORED_ENCHANTMENTS);
        return ench == null ? ItemEnchantmentsComponent.DEFAULT : ench;
    }

    /** Forces the enchantment glint override to true; this method does not provide a disable operation. */
    public static void setEnchantmentGlow(ItemStack stack) {
        setOrRemoveChange(stack, ENCHANTMENT_GLINT_OVERRIDE, Boolean.TRUE);
    }

    /** Sets ordinary enchantments; the default component removes the override. */
    public static void setEnchantment(ItemStack stack, ItemEnchantmentsComponent enchantments) {
        setOrRemoveChange(
                stack,
                ENCHANTMENTS,
                Objects.equals(enchantments, ItemEnchantmentsComponent.DEFAULT) ? null : enchantments);
    }

    /** Sets stored enchantments; the default component removes the override. */
    public static void setStoredEnchantment(ItemStack stack, ItemEnchantmentsComponent enchantments) {
        setOrRemoveChange(
                stack,
                STORED_ENCHANTMENTS,
                Objects.equals(enchantments, ItemEnchantmentsComponent.DEFAULT) ? null : enchantments);
    }

    /** Returns the level of an enchantment in the patched ordinary enchantments. */
    public static int getEnchantmentLevel(ItemStack stack, RegistryKey<Enchantment> enchantment) {
        return getEnchantmentLevel(getItemEnchant(stack), enchantment);
    }

    /** Sets one ordinary enchantment level while preserving the others; non-positive levels remove it. */
    public static void setEnchantmentLevel(ItemStack stack, RegistryKey<Enchantment> enchantment, int level) {
        var ench = getItemEnchant(stack);
        var builder = new ItemEnchantmentsComponent.Builder(ench);
        builder.set(RegistryUtils.getRegistryEntry(registry(), enchantment), level);
        setEnchantment(stack, builder.build());
    }

    /** Returns a copy retaining all component patches, including damage and enchantments. */
    public static ItemStack getCleanedItem(ItemStack stack) {
        return getCleanedItem(stack, true);
    }

    /** Returns a copy while optionally removing the damage override. */
    public static ItemStack getCleanedItem(ItemStack stack, boolean keepDur) {
        return getCleanedItem(stack, keepDur, true);
    }

    /** Returns a copy while optionally removing damage, ordinary enchantments, and stored enchantments. */
    public static ItemStack getCleanedItem(ItemStack stack, boolean keepDur, boolean keepEnchant) {
        return getCleanedItem(stack, true, keepDur, keepEnchant);
    }

    /** When keepNBT is false, rebuilds from the default stack and discards all original components. */
    public static ItemStack getCleanedItem(ItemStack stack, boolean keepNBT, boolean keepDur, boolean keepEnchant) {
        return getCleanedItem(stack, -999, keepNBT, keepDur, keepEnchant);
    }

    /** Copies the stack and optionally changes its count; -999 means keep the original count. */
    public static ItemStack getCleanedItem(
            ItemStack stack, int setAmount, boolean keepNBT, boolean keepDur, boolean keepEnchant) {
        ItemStack cleaned = stack.getItem().getDefaultStack();

        if (!keepNBT) {
            if (setAmount != -999) {
                cleaned.setCount(setAmount);
            }
            return cleaned;
        }
        ItemStack stackCopy = stack.copy();
        if (setAmount != -999) {
            stackCopy.setCount(setAmount);
        }
        if (!keepDur) {
            setOrRemoveChange(stackCopy, DAMAGE, null);
        }
        if (!keepEnchant) {
            setOrRemoveChange(stackCopy, ENCHANTMENTS, null);
            setOrRemoveChange(stackCopy, STORED_ENCHANTMENTS, null);
        }

        return stackCopy;
    }

    /** Compares item type and component patches while optionally ignoring damage, ordinary enchantments, or lore; stack count is ignored. */
    public static boolean matchItemWithout(
            ItemStack stack1, ItemStack stack2, boolean matchDur, boolean matchEnch, boolean matchLore) {

        if (stack1.isEmpty()) {
            return stack2.isEmpty();
        } else if (stack2.isEmpty()) {
            return false;
        } else if (!stack1.isOf(stack2.getItem())) {
            return false;
        }
        {
            // both not empty and with same item
            //            if(matchDur && matchEnch){
            //                return matchLore ? ItemStack.areItemsAndComponentsEqual(stack1, stack2) :
            // matchItemWithoutLore(stack1, stack2);
            //            }else{
            //                // optimize
            //                ItemStack clean1 = getCleanedItem(stack1, matchDur, matchEnch);
            //                ItemStack clean2 = getCleanedItem(stack2, matchDur, matchEnch);
            //                return matchLore ? ItemStack.areItemsAndComponentsEqual(clean1, clean2) :
            // matchItemWithoutLore(clean1, clean2);
            //            }
            if (matchDur && matchEnch && matchLore) {
                return ItemStack.areItemsAndComponentsEqual(stack1, stack2);
            }
            var compound1 = stack1.components.changedComponents;
            var compound2 = stack2.components.changedComponents;
            if (compound1 == null || compound2 == null) {
                return compound1 == compound2;
            }

            Map<ComponentType, Optional> map1 = new HashMap<>(compound1);
            Map<ComponentType, Optional> map2 = new HashMap<>(compound2);
            Optional n1;
            Optional n2;
            if (!matchLore) {
                n1 = map1.remove(LORE);
                n2 = map2.remove(LORE);
                // both having or not having lore
                if (!((n1 == null) ? (n2 == null || n2 == Optional.empty()) : (n2 != null && n2.isPresent()))) {
                    return false;
                }
            }

            if (!matchEnch) {
                n1 = map1.remove(ENCHANTMENTS);
                n2 = map2.remove(ENCHANTMENTS);
                // both having or not having lore
                if (!((n1 == null) ? (n2 == null || n2 == Optional.empty()) : (n2 != null && n2.isPresent()))) {
                    return false;
                }
            }
            if (!matchDur) {
                map1.remove(DAMAGE);
                map2.remove(DAMAGE);
            }
            return map1.equals(map2);
        }
    }

    /** Compares component patches while ignoring lore contents; lore presence must match and stack count is ignored. */
    public static boolean matchItemWithoutLore(ItemStack stack1, ItemStack stack2) {
        if (!stack1.isOf(stack2.getItem())) {
            return false;
        }
        if (stack1.isEmpty()) {
            return stack2.isEmpty();
        } else if (stack2.isEmpty()) {
            return false;
        } else {
            var compound1 = stack1.components.changedComponents;
            var compound2 = stack2.components.changedComponents;
            if (compound1 == null || compound2 == null) {
                return compound1 == compound2;
            }
            Map<ComponentType, Optional> map1 = new HashMap<>(compound1);
            Map<ComponentType, Optional> map2 = new HashMap<>(compound2);
            var n1 = map1.remove(LORE);
            var n2 = map2.remove(LORE);
            // both having or not having lore
            return ((n1 == null) ? (n2 == null || n2 == Optional.empty()) : (n2 != null && n2.isPresent()))
                    && map1.equals(map2);
        }
    }

    /** 参与挖掘速度计算的属性。 */
    private static final List<RegistryEntry<EntityAttribute>> MINING_ATTRIBUTES = List.of(
            EntityAttributes.MINING_EFFICIENCY,
            EntityAttributes.BLOCK_BREAK_SPEED,
            EntityAttributes.SUBMERGED_MINING_SPEED);

    /** 参与挖掘速度计算的附魔。 */
    private static final List<RegistryKey<Enchantment>> MINING_ENCHANTMENTS =
            List.of(Enchantments.EFFICIENCY, Enchantments.AQUA_AFFINITY);

    /**
     * Compares everything on the stacks that affects mining speed when held: the tool component, the levels of
     * mining enchantments, and the main-hand bonuses to mining attributes. Item type, damage and other
     * components are ignored.
     */
    public static boolean matchItemMiningAbility(ItemStack stack1, ItemStack stack2) {
        return stack1 == stack2
                || Objects.equals(stack1.get(TOOL), stack2.get(TOOL))
                        && matchMiningEnchantments(stack1, stack2)
                        && matchMiningAttributes(stack1, stack2);
    }

    /** Compares item type and component patches, ignoring custom data except PublicBukkitValues; stack count is ignored. */
    public static boolean matchVersionedItem(ItemStack stack1, ItemStack stack2) {
        if (!stack1.isOf(stack2.getItem())) {
            return false;
        }
        if (stack1.isEmpty()) {
            return stack2.isEmpty();
        } else if (stack2.isEmpty()) {
            return false;
        } else {
            var compound1 = stack1.components.changedComponents;
            var compound2 = stack2.components.changedComponents;
            Map<ComponentType, Optional> map1 = compound1 == null ? new HashMap<>() : new HashMap<>(compound1);
            Map<ComponentType, Optional> map2 = compound2 == null ? new HashMap<>() : new HashMap<>(compound2);
            var n1 = map1.remove(CUSTOM_DATA);
            var n2 = map2.remove(CUSTOM_DATA);
            // both having or not having lore
            if (map1.equals(map2)) {
                NbtElement nbt1 =
                        (n1 == null || n1.isEmpty()) ? null : ((NbtComponent) n1.get()).nbt.get(BUKKIT_NAMESPACE);
                NbtElement nbt2 =
                        (n2 == null || n2.isEmpty()) ? null : ((NbtComponent) n2.get()).nbt.get(BUKKIT_NAMESPACE);
                return Objects.equals(nbt1, nbt2);
            } else {
                return false;
            }
        }
    }

    private static boolean matchMiningEnchantments(ItemStack stack1, ItemStack stack2) {
        // 空手没有附魔组件，按没有附魔处理
        ItemEnchantmentsComponent ench1 = stack1.getOrDefault(ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        ItemEnchantmentsComponent ench2 = stack2.getOrDefault(ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        if (ench1.equals(ench2)) {
            return true;
        }
        for (RegistryKey<Enchantment> key : MINING_ENCHANTMENTS) {
            RegistryEntry<Enchantment> entry = RegistryUtils.getRegistryEntry(registry(), key);
            if (entry != null && ench1.getLevel(entry) != ench2.getLevel(entry)) {
                return false;
            }
        }
        return true;
    }

    private static boolean matchMiningAttributes(ItemStack stack1, ItemStack stack2) {
        var modifiers1 = getMiningModifiers(stack1);
        var modifiers2 = getMiningModifiers(stack2);
        if (modifiers1.equals(modifiers2)) {
            return true;
        }
        // 修饰符不同但总增幅相同时，挖掘能力仍然一致
        for (RegistryEntry<EntityAttribute> attribute : MINING_ATTRIBUTES) {
            double[] bonus1 = sumModifiers(modifiers1.getOrDefault(attribute, Map.of()));
            double[] bonus2 = sumModifiers(modifiers2.getOrDefault(attribute, Map.of()));
            for (int i = 0; i < bonus1.length; i++) {
                if (Math.abs(bonus1[i] - bonus2[i]) > 1.0E-6) {
                    return false;
                }
            }
        }
        return true;
    }

    /** 主手持有该物品时对挖掘属性的修饰符（含附魔提供的），同一属性下相同 id 只保留最后一个，与实际应用时一致。 */
    private static Map<RegistryEntry<EntityAttribute>, Map<Identifier, EntityAttributeModifier>> getMiningModifiers(
            ItemStack stack) {
        Map<RegistryEntry<EntityAttribute>, Map<Identifier, EntityAttributeModifier>> modifiers = new HashMap<>();
        if (!stack.isEmpty()) {
            stack.applyAttributeModifiers(EquipmentSlot.MAINHAND, (attribute, modifier) -> {
                if (MINING_ATTRIBUTES.contains(attribute)) {
                    modifiers.computeIfAbsent(attribute, k -> new HashMap<>()).put(modifier.id(), modifier);
                }
            });
        }
        return modifiers;
    }

    /** 按运算类型汇总增幅：{加值, 基础倍率, 总倍率}。 */
    private static double[] sumModifiers(Map<Identifier, EntityAttributeModifier> modifiers) {
        double add = 0.0D;
        double multipliedBase = 0.0D;
        double multipliedTotal = 1.0D;
        for (EntityAttributeModifier modifier : modifiers.values()) {
            switch (modifier.operation()) {
                case ADD_VALUE -> add += modifier.value();
                case ADD_MULTIPLIED_BASE -> multipliedBase += modifier.value();
                case ADD_MULTIPLIED_TOTAL -> multipliedTotal *= 1.0D + modifier.value();
            }
        }
        return new double[] {add, multipliedBase, multipliedTotal};
    }

    protected static String BUKKIT_NAMESPACE = "PublicBukkitValues";
    protected static String SLIMEFUN_ID_PATH = "slimefun:slimefun_item";
    protected static boolean isGrassOrShortGrass =
            Registries.ITEM.get(new Identifier("minecraft", "grass")) != Items.AIR;

    /** Creates a vanilla item by path; player_head may use a dollar-suffix profile, and the literal ID null means no Slimefun ID. */
    public static ItemStack newItem(String type, String id) {
        String[] typedString = type.split("[$]");
        String typedStr = typedString[0].toLowerCase(Locale.ROOT);
        if ("grass".equals(typedStr) || "short_grass".equals(typedStr)) {
            typedStr = isGrassOrShortGrass ? "grass" : "short_grass";
        }
        Item typed = Registries.ITEM.get(new Identifier("minecraft", typedStr));

        ItemStack stacked = new ItemStack(typed);
        if (typedString.length == 2) {
            if (typed == Items.PLAYER_HEAD) {
                setOrRemoveChange(
                        stacked, PROFILE, BukkitItemStackUtils.buildPlayerHeadProfileCSCoreLib(typedString[1]));
            }
        }
        if (id != null && !"null".equals(id)) {
            setSfId(stacked, id);
        }
        return stacked.isEmpty() ? null : stacked;
    }

    /** Checks whether the stack has non-empty custom data in its component patch. */
    public static boolean hasCustomData(ItemStack itemStack) {
        NbtComponent customData = getInPatch(itemStack, CUSTOM_DATA);
        return customData != null && !customData.isEmpty();
    }

    private static final NbtCompound EMPTY = new NbtCompound(ImmutableMap.of());

    /** Returns the custom-data NBT without copying; do not mutate the returned object directly. */
    public static NbtCompound getCustomDataReadOnly(ItemStack itemStack) {
        NbtComponent customData = getInPatch(itemStack, CUSTOM_DATA);
        return customData == null ? EMPTY : customData.nbt;
    }

    /** Updates a copy of custom data; a null or empty result removes the patch entry. */
    public static void mapCustomData(ItemStack itemStack, UnaryOperator<NbtCompound> updater) {
        NbtComponent customData = getInPatch(itemStack, CUSTOM_DATA);
        NbtCompound nbtCompound;
        if (customData == null) {
            nbtCompound = new NbtCompound();
        } else {
            nbtCompound = customData.copyNbt();
        }
        nbtCompound = updater.apply(nbtCompound);
        if (nbtCompound == null || nbtCompound.isEmpty()) {
            setOrRemoveChange(itemStack, CUSTOM_DATA, null);
        } else {
            setOrRemoveChange(itemStack, CUSTOM_DATA, new NbtComponent(nbtCompound));
        }
    }

    /** Mutates a copy of custom data; an empty result removes the patch entry. */
    public static void updateCustomData(ItemStack itemStack, Consumer<NbtCompound> updater) {
        NbtComponent customData = getInPatch(itemStack, CUSTOM_DATA);
        NbtCompound nbtCompound;
        if (customData == null) {
            nbtCompound = new NbtCompound();
        } else {
            nbtCompound = customData.copyNbt();
        }
        updater.accept(nbtCompound);
        if (nbtCompound == null || nbtCompound.isEmpty()) {
            setOrRemoveChange(itemStack, CUSTOM_DATA, null);
        } else {
            setOrRemoveChange(itemStack, CUSTOM_DATA, new NbtComponent(nbtCompound));
        }
    }

    /** Returns the PublicBukkitValues child compound without copying, or null when absent. */
    public static NbtCompound getBukkitValueReadOnly(ItemStack stack) {
        NbtCompound compound = getCustomDataReadOnly(stack);
        return getBukkitValue(compound);
    }

    /** Returns the PublicBukkitValues child of the supplied custom-data compound, or null when absent. */
    public static NbtCompound getBukkitValue(@Nonnull NbtCompound nbt) {
        return nbt.get(BUKKIT_NAMESPACE) instanceof NbtCompound cpd ? cpd : null;
    }

    private static NbtCompound createBukkitValue(NbtCompound nbt) {
        NbtCompound nbt0;
        if (nbt.get(BUKKIT_NAMESPACE) instanceof NbtCompound nbt2) {
            return nbt2;
        }
        nbt0 = new NbtCompound();

        nbt.put(BUKKIT_NAMESPACE, nbt0);
        return nbt0;
    }

    /** Reads a Slimefun ID from a PublicBukkitValues compound, not from the outer custom-data compound. */
    public static String getSfIdFromBukkitValues(NbtCompound ntb) {
        return ntb == null
                ? null
                : (ntb.get(SLIMEFUN_ID_PATH) instanceof NbtString nbtString ? nbtString.value() : null);
    }

    /** Reads a Slimefun ID from the outer custom-data compound. */
    public static String getSfId(NbtCompound nbt) {
        NbtCompound bukkitValues = getBukkitValue(nbt);
        if (bukkitValues == null) return null;
        return getSfIdFromBukkitValues(bukkitValues);
    }

    /** Sets or removes the Slimefun ID while preserving other Bukkit values; the string null is stored literally. */
    public static void setSfId(ItemStack stack, String id) {
        if (id == null || id.isEmpty()) {
            mapCustomData(stack, (nbt) -> {
                var nbt0 = getBukkitValue(nbt);
                if (nbt0 != null) {
                    nbt0.remove(SLIMEFUN_ID_PATH);
                    if (nbt0.isEmpty()) {
                        nbt.remove(BUKKIT_NAMESPACE);
                    }
                }
                return nbt;
            });
        } else {
            mapCustomData(stack, (nbt) -> {
                NbtCompound compound = createBukkitValue(nbt);
                compound.putString(SLIMEFUN_ID_PATH, id);
                return nbt;
            });
        }
    }

    /** Reads the Slimefun ID from the stack custom data. */
    public static String getSfId(ItemStack stack) {
        NbtCompound bukkitValues = getBukkitValueReadOnly(stack);
        if (bukkitValues == null) return null;
        return getSfIdFromBukkitValues(bukkitValues);
    }

    /** Returns a new stack with the requested item type, original count, and component patches. */
    public static ItemStack withTypeChange(ItemStack itemStack, Item typeChange) {
        return itemStack.copyComponentsToNewStackIgnoreEmpty((ItemConvertible) typeChange, itemStack.getCount());
    }

    /** Sets the version-specific custom model data component. */
    public static void setCustomModelData(ItemStack stack, int customModelData) {
        setOrRemoveChange(stack, CUSTOM_MODEL_DATA, VItem.getInstance().createModelData(customModelData));
    }

    /** Returns an enchantment level from a component; null components return zero. */
    public static int getEnchantmentLevel(ItemEnchantmentsComponent component, RegistryKey<Enchantment> key) {
        if (component == null) return 0;
        var enchantmentRegistry = ItemStackUtils.registry().getWrapperOrThrow(RegistryKeys.ENCHANTMENT);
        return component.getLevel(enchantmentRegistry.getOrThrow(key));
    }

    //    public static double getAttributeValue(ItemStack stack)
}
