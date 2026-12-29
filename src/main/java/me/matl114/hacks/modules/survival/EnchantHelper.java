package me.matl114.hacks.modules.survival;

import com.mojang.datafixers.util.Pair;
import java.util.*;
import java.util.function.Consumer;
import me.matl114.accessors.access.HandledScreenAccess;
import me.matl114.accessors.gui.ScreenAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.events.impl.BlockUpdate;
import me.matl114.gui.basic.ButtonAction;
import me.matl114.gui.basic.DrawableWidget;
import me.matl114.gui.basic.DynamicSubScreenWidget;
import me.matl114.gui.basic.ExecutableWidget;
import me.matl114.gui.basic.SubScreenWidget;
import me.matl114.gui.basic.TextAlign;
import me.matl114.gui.basic.TooltipHandler;
import me.matl114.gui.complex.tree.VerticalTreeView;
import me.matl114.gui.elements.RawTextElement;
import me.matl114.gui.elements.SlotElement;
import me.matl114.gui.interfaces.ElementFactory;
import me.matl114.hacks.InvTasks;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.modules.interact.InteractExtra;
import me.matl114.hacks.modules.inv.AutoOpenScreen;
import me.matl114.hacks.utils.config.ItemStackTemplate;
import me.matl114.hacks.utils.survival.EnchantPathCalculator;
import me.matl114.hacks.utils.survival.EnchantPathCalculator.BookPlan;
import me.matl114.hacks.utils.survival.EnchantPathCalculator.CostMetric;
import me.matl114.hacks.utils.survival.EnchantPathCalculator.Leaf;
import me.matl114.hacks.utils.survival.EnchantPathCalculator.Merge;
import me.matl114.hacks.utils.survival.EnchantPathCalculator.Node;
import me.matl114.hacks.utils.survival.EnchantPathCalculator.Result;
import me.matl114.hacks.utils.survival.StorageManager;
import me.matl114.hacks.utils.survival.ToolCategory;
import me.matl114.managers.Configs;
import me.matl114.managers.config.ConfigEnum;
import me.matl114.managers.config.EnumRef;
import me.matl114.managers.config.FlagRef;
import me.matl114.managers.config.NBTRef;
import me.matl114.utils.InventoryUtils;
import me.matl114.utils.ItemStackUtils;
import me.matl114.utils.RegistryUtils;
import me.matl114.utils.collections.IndexEntry;
import me.matl114.utils.collections.TreeNode;
import me.matl114.utils.config.ValueAccessor;
import me.matl114.utils.inventory.ItemStackSample;
import me.matl114.utils.world.ContainerPosition;
import me.matl114.versioned.api.VItem;
import net.minecraft.block.AnvilBlock;
import net.minecraft.client.gui.screen.ingame.AnvilScreen;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.component.type.ItemEnchantmentsComponent;
import net.minecraft.enchantment.Enchantment;
import net.minecraft.enchantment.EnchantmentHelper;
import net.minecraft.enchantment.Enchantments;
import net.minecraft.inventory.Inventory;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.registry.RegistryKey;
import net.minecraft.registry.entry.RegistryEntry;
import net.minecraft.screen.AnvilScreenHandler;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.screen.slot.SlotActionType;
import net.minecraft.text.Text;
import net.minecraft.util.math.BlockPos;
import org.jetbrains.annotations.Nullable;

public class EnchantHelper extends BaseModule {
    public enum Mode implements ConfigEnum {
        STATIC,
        DYNAMIC;

        @Override
        public String getConfigEnumType() {
            return "enchantment_helper_calculation_mode";
        }

        public CostMetric metric() {
            return this == STATIC ? CostMetric.LEVELS : CostMetric.EXPERIENCE;
        }
    }

    private static final int TITLE_Y = 0;
    private static final int TITLE_H = 10;
    private static final int TREE_Y = 12;
    private static final int NODE_W = 22;
    private static final int NODE_H = 29;
    private static final int MIN_PANEL_WIDTH = 120;
    private static final int LOCK_W = 24;
    private static final int MODE_W = 48;
    private static final int AUTO_W = 44;
    private static final int LOCK_H = 12;
    private static final int LOCK_Y = -14;
    private static final int LINE_COLOR = 0xFFA0A0A0;
    private static final int TITLE_COLOR = 0xFFFFFFFF;
    private static final int WARNING_TITLE_COLOR = 0xFFFFFF55;
    private static final int COST_COLOR = 0xFF55FF55;
    private static final int EXPENSIVE_COLOR = 0xFFFF5555;

    private static final String VISUALIZATION_STATE_KEY = "enchant-visualization-state";
    private static final String VISUALIZATION_PANELS_KEY = "enchant-visualization-panels";

    private static final ModulePath LEGACY_ROOT = makePath(Configs.SURVIVAL_CONFIG, "survival-inv-utils.auto-enchant");

    public final ModulePath root = makePath(Configs.SURVIVAL_CONFIG, "survival-inv-utils.enchant-helper");
    public final ModulePath autoEnchantRoot = root.add("auto-enchant");
    public final ModulePath visualizationRoot = root.add("enchant-visualization");

    {
        portConfigs(LEGACY_ROOT, root, "sword-template");
        portConfigs(LEGACY_ROOT, root, "axe-template");
        portConfigs(LEGACY_ROOT, root, "mace-template");
        portConfigs(LEGACY_ROOT, root, "helmet-template");
        portConfigs(LEGACY_ROOT, root, "chestplate-template");
        portConfigs(LEGACY_ROOT, root, "leggings-template");
        portConfigs(LEGACY_ROOT, root, "boots-template");
        portConfigs(LEGACY_ROOT, root, "tool-template");
        portConfigs(LEGACY_ROOT.addEnable(), autoEnchantRoot.addEnable());
    }

    public final EnumRef<Mode> calculationMode = builder(root.add("calculation-mode"), Mode.class)
            .defaultValue(Mode.STATIC)
            .build();

    public final FlagRef autoEnchantEnable =
            flagBuilder(autoEnchantRoot.addEnable()).build();
    public final FlagRef autoReplenish =
            flagBuilder(autoEnchantRoot.add("auto-replenish")).build();
    public final FlagRef ignoreRenamed =
            flagBuilder(autoEnchantRoot.add("ignore-renamed")).build();
    public final FlagRef autoReplenishAnvil =
            flagBuilder(autoEnchantRoot.add("auto-replenish-anvil")).build();
    public final FlagRef autoOpen =
            flagBuilder(autoEnchantRoot.add("auto-open")).build();
    public final FlagRef visualizationEnable =
            flagBuilder(visualizationRoot.addEnable()).build();

    public final NBTRef<ItemStackTemplate> swordTemplate = builder(root.add("sword-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_SWORD))
            .build();

    public final NBTRef<ItemStackTemplate> bowTemplate = builder(root.add("bow-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.BOW))
            .build();

    public final NBTRef<ItemStackTemplate> axeTemplate = builder(root.add("axe-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_AXE))
            .build();

    public final NBTRef<ItemStackTemplate> maceTemplate = builder(root.add("mace-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.MACE))
            .build();

    public final NBTRef<ItemStackTemplate> helmetTemplate = builder(
                    root.add("helmet-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_HELMET))
            .build();

    public final NBTRef<ItemStackTemplate> chestplateTemplate = builder(
                    root.add("chestplate-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_CHESTPLATE))
            .build();

    public final NBTRef<ItemStackTemplate> elytraTemplate = builder(
                    root.add("elytra-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.ELYTRA))
            .build();

    public final NBTRef<ItemStackTemplate> leggingsTemplate = builder(
                    root.add("leggings-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_LEGGINGS))
            .build();

    public final NBTRef<ItemStackTemplate> bootsTemplate = builder(root.add("boots-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_BOOTS))
            .build();

    public final NBTRef<ItemStackTemplate> toolTemplate = builder(root.add("tool-template"), ItemStackTemplate.class)
            .defaultValue(new ItemStackTemplate(Items.NETHERITE_PICKAXE))
            .build();

    private ItemStack pendingFirst = ItemStack.EMPTY;
    private ItemStack pendingSecond = ItemStack.EMPTY;
    private boolean clicking = false;
    private boolean supplyClickQueued;
    private boolean visualizationLocked;
    private ItemStack lockedVisualizationTemplate = ItemStack.EMPTY;
    private final StorageManager storageManager = new StorageManager();
    private final List<ItemStack> neededBooks = new ArrayList<>();
    private final List<ItemStack> supplyAvailable = new ArrayList<>();
    private @Nullable Node supplyRoot;
    private boolean anvilRequested;
    private int anvilToken;
    private boolean anvilSession;
    private @Nullable Need lastNeed;
    private @Nullable Need lastLoggedNeed;
    /** Need already sent to the supply once; a second miss for the same need stops instead of looping. */
    private @Nullable Need lastRequestedNeed;

    private Set<ItemStackSample> lastPlanInventory = Set.of();
    private boolean lastPlanCreative;
    private boolean lastPlanIgnoreRenamed;
    private @Nullable Mode lastPlanMode;
    private @Nullable EnchantPathCalculator.Merge lastPlanStep;
    private @Nullable Need lastPlanNeed;

    public EnchantHelper() {
        super("EnchantHelper");
    }

    @Override
    public void addCustomWidgets(
            Consumer<DrawableWidget> acceptor, int dx, int dy, int dblank, ElementFactory factory) {
        super.addCustomWidgets(acceptor, dx, dy, dblank, factory);
        acceptor.accept(factory.createTitle("widget.interact.interact-block.use-argument", 0, dblank, dx, dy));
        acceptor.accept(factory.createExecuteButton(
                () -> Text.translatableWithFallback("widget.enchant-helper.set-best-enchantments", "一键设置最佳附魔"),
                List::of,
                ButtonAction.run(this::setBestEnchantments),
                () -> mc.getNetworkHandler() != null,
                0,
                dblank,
                dx,
                dy));
    }

    private void setBestEnchantments() {
        if (mc.getNetworkHandler() == null) {
            return;
        }
        setTemplate(
                swordTemplate,
                Items.NETHERITE_SWORD,
                enchantment(Enchantments.SHARPNESS, 5),
                enchantment(Enchantments.LOOTING, 3),
                enchantment(Enchantments.FIRE_ASPECT, 2),
                enchantment(Enchantments.SWEEPING_EDGE, 3),
                enchantment(Enchantments.KNOCKBACK, 2),
                enchantment(Enchantments.UNBREAKING, 3),
                enchantment(Enchantments.MENDING, 1));
        setTemplate(
                bowTemplate,
                Items.BOW,
                enchantment(Enchantments.POWER, 5),
                enchantment(Enchantments.PUNCH, 2),
                enchantment(Enchantments.FLAME, 1),
                enchantment(Enchantments.INFINITY, 1),
                enchantment(Enchantments.UNBREAKING, 3));
        setTemplate(
                axeTemplate,
                Items.NETHERITE_AXE,
                enchantment(Enchantments.SHARPNESS, 5),
                enchantment(Enchantments.EFFICIENCY, 5),
                enchantment(Enchantments.UNBREAKING, 3),
                enchantment(Enchantments.MENDING, 1));
        setTemplate(
                maceTemplate,
                Items.MACE,
                enchantment(Enchantments.DENSITY, 5),
                enchantment(Enchantments.FIRE_ASPECT, 2),
                enchantment(Enchantments.UNBREAKING, 3),
                enchantment(Enchantments.MENDING, 1));
        setTemplate(
                helmetTemplate,
                Items.NETHERITE_HELMET,
                armorEnchantments(
                        enchantment(Enchantments.RESPIRATION, 3), enchantment(Enchantments.AQUA_AFFINITY, 1)));
        setTemplate(chestplateTemplate, Items.NETHERITE_CHESTPLATE, armorEnchantments());
        setTemplate(
                elytraTemplate,
                Items.ELYTRA,
                enchantment(Enchantments.UNBREAKING, 3),
                enchantment(Enchantments.MENDING, 1));
        setTemplate(leggingsTemplate, Items.NETHERITE_LEGGINGS, armorEnchantments());
        setTemplate(
                bootsTemplate,
                Items.NETHERITE_BOOTS,
                armorEnchantments(
                        enchantment(Enchantments.FEATHER_FALLING, 4), enchantment(Enchantments.DEPTH_STRIDER, 3)));
        setTemplate(
                toolTemplate,
                Items.NETHERITE_PICKAXE,
                enchantment(Enchantments.EFFICIENCY, 5),
                enchantment(Enchantments.SILK_TOUCH, 1),
                enchantment(Enchantments.UNBREAKING, 3),
                enchantment(Enchantments.MENDING, 1));
    }

    @SafeVarargs
    private static IndexEntry<RegistryKey<Enchantment>>[] armorEnchantments(
            IndexEntry<RegistryKey<Enchantment>>... additional) {
        @SuppressWarnings("unchecked")
        IndexEntry<RegistryKey<Enchantment>>[] result = new IndexEntry[additional.length + 3];
        result[0] = enchantment(Enchantments.PROTECTION, 4);
        result[1] = enchantment(Enchantments.UNBREAKING, 3);
        result[2] = enchantment(Enchantments.MENDING, 1);
        System.arraycopy(additional, 0, result, 3, additional.length);
        return result;
    }

    private static IndexEntry<RegistryKey<Enchantment>> enchantment(RegistryKey<Enchantment> enchantment, int level) {
        return new IndexEntry<>(level, enchantment);
    }

    @SafeVarargs
    private static void setTemplate(
            NBTRef<ItemStackTemplate> ref, Item item, IndexEntry<RegistryKey<Enchantment>>... enchantments) {
        ItemStack stack = new ItemStack(item);
        ItemEnchantmentsComponent.Builder builder =
                new ItemEnchantmentsComponent.Builder(ItemEnchantmentsComponent.DEFAULT);
        for (IndexEntry<RegistryKey<Enchantment>> enchantment : enchantments) {
            RegistryEntry<Enchantment> entry =
                    RegistryUtils.getRegistryEntry(ItemStackUtils.registry(), enchantment.val());
            if (entry != null) {
                builder.add(entry, enchantment.index());
            }
        }
        ItemStackUtils.applyItemEnchant(stack, builder.build());
        ref.set(new ItemStackTemplate(VItem.getInstance().toNbt(stack, ItemStackUtils.registry())));
    }

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(
                Listener.getPostInitializeScreen().getChannel(HandledScreen.class), this::onHandledScreenInitialized);
        registerListener(Listener.getPostTick(), this::onTick);
        registerListener(Listener.getBlockUpdateListener(), this::onBlockUpdate);
        registerListener(Listener.getWorldSwitchPoint(), event -> {
            storageManager.clear();
            neededBooks.clear();
            supplyAvailable.clear();
            supplyRoot = null;
            anvilToken++;
            anvilRequested = false;
            anvilSession = false;
        });
    }

    private void onBlockUpdate(Event<BlockUpdate> event) {
        BlockUpdate update = event.context();
        if (!checkNull()
                && update.world() == mc.world
                && autoEnchantEnable.get()
                && autoReplenishAnvil.get()
                && !autoOpen.get()
                && update.oldState().getBlock() instanceof AnvilBlock
                && update.newState().isAir()
                && AutoOpenScreen.INSTANCE != null) {
            var manager = AutoOpenScreen.INSTANCE.getAnvilManager();
            if (!anvilRequested && manager.hasPlaceItem(null)) {
                anvilToken++;
                anvilRequested = true;
                int token = anvilToken;
                manager.requestPlace(null, false, null, null, handler -> {
                    if (token != anvilToken) return;
                    anvilRequested = false;
                    if (handler == null && anvilSession) {
                        tickOpenAnvil();
                    }
                });
            }
        }
    }

    private void onHandledScreenInitialized(Event<HandledScreen<?>> event) {
        if (event.context instanceof AnvilScreen anvil) {
            var metadata = ScreenAccess.of(anvil).getMetadata();
            VisualizationPanels panels = new VisualizationPanels(anvil);
            metadata.put(this, VISUALIZATION_PANELS_KEY, panels);
            Pair<View, View> state =
                    metadata.getOrPut(this, VISUALIZATION_STATE_KEY, () -> new Pair<>(new View(), new View()));
            updateVisualization(anvil);
            panels.apply(state);
        }
    }

    private void onTick() {
        if (clicking) return;
        if (checkNull()) {
            clearPlanCache();
            resetPending();
            return;
        }
        ScreenHandler serverHandler = InvTasks.getCurrentHandler();
        if (!(serverHandler instanceof AnvilScreenHandler)) {
            clearPlanCache();
        }
        if (mc.currentScreen instanceof AnvilScreen anvil) {
            var metadata = ScreenAccess.of(anvil).getMetadata();
            VisualizationPanels panels = metadata.get(this, VISUALIZATION_PANELS_KEY);
            if (panels != null) {
                Pair<View, View> state =
                        metadata.getOrPut(this, VISUALIZATION_STATE_KEY, () -> new Pair<>(new View(), new View()));
                if (updateVisualization(anvil)) {
                    panels.apply(state);
                }
            }
        }
        if (!autoEnchantEnable.get()) {
            storageManager.clear();
            anvilSession = false;
            neededBooks.clear();
            supplyAvailable.clear();
            supplyRoot = null;
            anvilToken++;
            anvilRequested = false;
            resetPending();
            lastRequestedNeed = null;
            return;
        }
        syncStorages();
        boolean inSupply = !neededBooks.isEmpty();
        if (inSupply) {
            tickBookSupply();
            resetPending();
            return;
        }
        if (!(serverHandler instanceof AnvilScreenHandler)) {
            resetPending();
            boolean autoOpenReady = autoOpen.get() && InvTasks.getCurrentHandler() == mc.player.playerScreenHandler;
            if ((anvilSession && !inSupply) || autoOpenReady) {
                if (!tickOpenAnvil()) {
                    anvilSession = false;
                }
            }
            return;
        }
        anvilSession = true;
        AnvilScreenHandler handler = (AnvilScreenHandler) serverHandler;
        List<Integer> sourceSlots = sourceSlotIndexes(handler);
        if (!handler.getCursorStack().isEmpty()) {
            return;
        }
        List<ItemStack> books = new ArrayList<>();
        for (int slotIndex : sourceSlots) {
            ItemStack stack = handler.getSlot(slotIndex).getStack();
            if (stack.isOf(Items.ENCHANTED_BOOK) && stack.getCount() == 1) {
                books.add(stack.copy());
            }
        }
        Set<ItemStackSample> inventorySnapshot = inventorySnapshot(sourceSlots, handler);
        boolean creative = mc.interactionManager.getCurrentGameMode().isCreative();
        EnchantPathCalculator.Merge step;
        Mode mode = calculationMode.get();
        if (lastPlanInventory.equals(inventorySnapshot)
                && lastPlanCreative == creative
                && lastPlanIgnoreRenamed == ignoreRenamed.get()
                && lastPlanMode == mode) {
            step = lastPlanStep;
            lastNeed = lastPlanNeed;
        } else {
            step = findNextStep(sourceSlots, handler, books);
            lastPlanInventory = inventorySnapshot;
            lastPlanCreative = creative;
            lastPlanIgnoreRenamed = ignoreRenamed.get();
            lastPlanMode = mode;
            lastPlanStep = step;
            lastPlanNeed = lastNeed;
        }
        if (step == null) {
            if (lastNeed != null) {
                if (autoReplenish.get() && !sameNeed(lastRequestedNeed, lastNeed)) {
                    lastRequestedNeed = lastNeed;
                    requestBooks(lastNeed.tool(), lastNeed.template(), creative, handler);
                } else {
                    if (!sameNeed(lastLoggedNeed, lastNeed)) {
                        String names = lastNeed.uncovered().stream()
                                .map(entry -> entry.value().description().getString())
                                .reduce((first, second) -> first + ", " + second)
                                .orElse("");
                        log(Text.translatable("message.enchant-helper.missing-books", names));
                        lastLoggedNeed = lastNeed;
                    }
                    anvilSession = false;
                }
            } else {
                anvilSession = false;
            }
            return;
        }
        lastRequestedNeed = null;
        if (step.left().stack().getCount() != 1 || step.right().stack().getCount() != 1) {
            return;
        }
        if (!mc.interactionManager.getCurrentGameMode().isCreative() && step.cost() > mc.player.experienceLevel) {
            anvilSession = false;
            clearPlanCache();
            return;
        }
        pendingFirst = step.left().stack().copy();
        pendingSecond = step.right().stack().copy();
        queueCraft(handler);
    }

    private boolean updateVisualization(AnvilScreen anvil) {
        Pair<View, View> state = ScreenAccess.of(anvil)
                .getMetadata()
                .getOrPut(this, VISUALIZATION_STATE_KEY, () -> new Pair<>(new View(), new View()));
        boolean enabled = visualizationEnable.get();
        ItemStack slot = anvil.getScreenHandler().getSlot(0).getStack().copy();
        ItemStack matchedTemplate = findTemplateFor(slot);
        ItemStack template = matchedTemplate == null ? ItemStack.EMPTY : matchedTemplate.copy();
        boolean creative = mc.interactionManager.getCurrentGameMode().isCreative();
        Mode mode = calculationMode.get();
        boolean invalid = slot.isEmpty()
                || template.isEmpty()
                || hasInternalConflictingEnchantments(template)
                || hasInternalConflictingEnchantments(slot)
                || hasConflictingEnchantments(slot, template);

        View right = state.getSecond();
        boolean changed = false;
        if (!right.hasKey
                || !areEnchantmentEquals(right.lastItemStack, slot)
                || !areEnchantmentEquals(right.lastTemplate, template)
                || right.lastCreative != creative
                || right.lastMode != mode
                || right.lastEnabled != enabled) {
            right.hasKey = true;
            right.lastItemStack = slot.copy();
            right.lastTemplate = template.copy();
            right.lastCreative = creative;
            right.lastMode = mode;
            right.lastEnabled = enabled;
            right.invalid = invalid;
            right.result = enabled && !invalid
                    ? EnchantPathCalculator.fromCurrent(slot, template, creative, mode.metric())
                    : null;
            right.root = right.result == null ? null : toTreeNode(right.result.root());
            changed = true;
        }

        View left = state.getFirst();
        ItemStack leftTemplate = visualizationLocked ? lockedVisualizationTemplate : template;
        if (!left.hasKey
                || !areEnchantmentEquals(left.lastItemStack, slot)
                || !areEnchantmentEquals(left.lastTemplate, leftTemplate)
                || left.lastCreative != creative
                || left.lastMode != mode
                || left.lastEnabled != enabled) {
            left.hasKey = true;
            left.lastTemplate = leftTemplate.copy();
            left.lastItemStack = slot.copy();
            left.lastCreative = creative;
            left.lastMode = mode;
            left.lastEnabled = enabled;
            left.invalid = invalid || hasInternalConflictingEnchantments(leftTemplate);
            left.result = enabled && !left.invalid
                    ? EnchantPathCalculator.fromBlank(leftTemplate, creative, mode.metric())
                    : null;
            left.root = left.result == null ? null : toTreeNode(left.result.root());
            changed = true;
        }
        return changed;
    }

    private static TreeNode<Node> toTreeNode(Node node) {
        if (node instanceof Merge merge) {
            return new TreeNode<>(merge, List.of(toTreeNode(merge.left()), toTreeNode(merge.right())));
        }
        return new TreeNode<>(node);
    }

    private static Text blankTitle(@Nullable Result result) {
        if (result == null) {
            return Text.translatable("widget.enchant-helper.visualization.impossible");
        }
        if (result.root() instanceof Leaf) {
            return Text.translatable("widget.enchant-helper.visualization.complete");
        }
        return Text.translatable("widget.enchant-helper.visualization.blank-title", result.totalCost());
    }

    private static Text currentTitle(@Nullable Result result) {
        if (result == null) {
            return Text.translatable("widget.enchant-helper.visualization.impossible");
        }
        if (result.root() instanceof Leaf) {
            return Text.translatable("widget.enchant-helper.visualization.complete");
        }
        return Text.translatable("widget.enchant-helper.visualization.current-title", result.totalCost());
    }

    private static float clamp(float scale) {
        return Math.max(0.3f, Math.min(1.0f, scale));
    }

    private static final class View {
        private @Nullable TreeNode<Node> root;
        private @Nullable Result result;
        private ItemStack lastItemStack = ItemStack.EMPTY;
        private ItemStack lastTemplate = ItemStack.EMPTY;
        private boolean lastCreative;
        private @Nullable Mode lastMode;
        private boolean lastEnabled;
        private boolean invalid;
        private boolean hasKey;
    }

    private final class VisualizationPanels {
        private final AnvilScreen screen;
        private final HandledScreenAccess access;
        private final DynamicSubScreenWidget left;
        private final DynamicSubScreenWidget right;
        private int leftWidth = MIN_PANEL_WIDTH;
        private int rightWidth = MIN_PANEL_WIDTH;

        private VisualizationPanels(AnvilScreen screen) {
            this.screen = screen;
            access = HandledScreenAccess.of(screen);
            left = new DynamicSubScreenWidget(
                    ValueAccessor.ofIgnore(this::leftX),
                    ValueAccessor.ofIgnore(access::getScreenY),
                    ValueAccessor.of(this::leftScale));
            right = new DynamicSubScreenWidget(
                    ValueAccessor.ofIgnore(this::rightX),
                    ValueAccessor.ofIgnore(access::getScreenY),
                    ValueAccessor.of(this::rightScale));
            left.addTo(screen);
            right.addTo(screen);
        }

        private void apply(Pair<View, View> state) {
            left.clearChildren();
            right.clearChildren();
            leftWidth = MIN_PANEL_WIDTH;
            rightWidth = MIN_PANEL_WIDTH;
            if (isShown(state.getFirst())) {
                leftWidth = rebuildPanel(left, state.getFirst(), true);
            }
            if (isShown(state.getSecond())) {
                rightWidth = rebuildPanel(right, state.getSecond(), false);
            }
            left.refreshScreenSize();
            right.refreshScreenSize();
        }

        private boolean isShown(View view) {
            return view.lastEnabled;
        }

        private int rebuildPanel(DynamicSubScreenWidget panel, View view, boolean leftSide) {
            VerticalTreeView<Node> tree = new VerticalTreeView<>(0, TREE_Y, this::createNodeWidget, NODE_W, NODE_H);
            tree.setSiblingGap(0);
            tree.setLevelGap(3);
            tree.setLineColor(LINE_COLOR);
            tree.setRoot(view.root);

            int panelWidth = Math.max(tree.contentWidth(), MIN_PANEL_WIDTH);
            if (leftSide) {
                ExecutableWidget.instance(0, LOCK_Y, LOCK_W, LOCK_H)
                        .setElementHandler(ELEMENT_FACTORY
                                .createToggleButton(
                                        () -> Text.translatable("widget.enchant-helper.visualization.lock-button"),
                                        List::of,
                                        ValueAccessor.of(() -> visualizationLocked, value -> {
                                            visualizationLocked = value;
                                            lockedVisualizationTemplate =
                                                    value ? view.lastTemplate.copy() : ItemStack.EMPTY;
                                            if (!value) {
                                                view.hasKey = false;
                                            }
                                        }))
                                .withActiveActionCondition(element -> !view.invalid))
                        .addToSub(panel);
                ELEMENT_FACTORY
                        .createExecuteButton(
                                () -> calculationMode.get().getDisplay(),
                                List::of,
                                ButtonAction.run(() -> calculationMode.next()),
                                LOCK_W + 2,
                                LOCK_Y,
                                MODE_W,
                                LOCK_H)
                        .addToSub(panel);
                ELEMENT_FACTORY
                        .createToggleButton(
                                () -> Text.translatable("widget.enchant-helper.visualization.auto-button"),
                                List::of,
                                ValueAccessor.of(autoEnchantEnable::get, autoEnchantEnable::set),
                                LOCK_W + 2 + MODE_W + 2,
                                LOCK_Y,
                                AUTO_W,
                                LOCK_H)
                        .addToSub(panel);
            }

            boolean unreachable =
                    view.result != null && !view.result.unreachable().isEmpty();
            List<Text> titleTooltips = unreachable
                    ? List.of(Text.translatable(
                            "widget.enchant-helper.visualization.unreachable",
                            view.result.unreachable().stream()
                                    .map(entry -> entry.value().description().getString())
                                    .reduce((first, second) -> first + ", " + second)
                                    .orElse("")))
                    : List.of();
            Text title = view.invalid
                    ? Text.translatable("widget.enchant-helper.visualization.no-template-or-conflict")
                    : leftSide ? blankTitle(view.result) : currentTitle(view.result);
            ELEMENT_FACTORY
                    .createElement(
                            new RawTextElement(title, unreachable ? WARNING_TITLE_COLOR : TITLE_COLOR, TextAlign.LEFT),
                            unreachable ? TooltipHandler.of(titleTooltips) : null,
                            null,
                            0,
                            TITLE_Y,
                            panelWidth,
                            TITLE_H)
                    .addToSub(panel);
            if (view.root != null) {
                tree.addToSub(panel);
            }
            return panelWidth;
        }

        private DrawableWidget createNodeWidget(Node node) {
            SubScreenWidget sub = SubScreenWidget.instance(0, 0, NODE_W, NODE_H);
            ELEMENT_FACTORY
                    .createElement(new SlotElement(node.stack()), null, null, 2, 0, 18, 18)
                    .addToSub(sub);
            if (node instanceof Merge merge) {
                int cost = merge.cost();
                int repairCost = merge.stack().getOrDefault(DataComponentTypes.REPAIR_COST, 0);
                List<Text> tooltips = List.of(
                        Text.translatable("widget.enchant-helper.visualization.step-cost", cost),
                        Text.translatable("widget.enchant-helper.visualization.repair-cost", repairCost));
                ELEMENT_FACTORY
                        .createElement(
                                new RawTextElement(
                                        Text.literal(String.valueOf(cost)),
                                        cost < EnchantPathCalculator.TOO_EXPENSIVE ? COST_COLOR : EXPENSIVE_COLOR,
                                        TextAlign.MIDDLE),
                                TooltipHandler.of(tooltips),
                                null,
                                0,
                                19,
                                NODE_W,
                                9)
                        .addToSub(sub);
            }
            return sub;
        }

        private int leftX() {
            return access.getScreenX() - 4 - Math.round(leftWidth * leftScale());
        }

        private float leftScale() {
            return clamp((access.getScreenX() - 8) / (float) leftWidth);
        }

        private int rightX() {
            return access.getScreenX() + access.getScreenBackgroundX() + 4;
        }

        private float rightScale() {
            int screenX = access.getScreenX();
            int backgroundWidth = access.getScreenBackgroundX();
            return clamp((screen.width - (screenX + backgroundWidth) - 8) / (float) rightWidth);
        }
    }

    private void queueCraft(AnvilScreenHandler handler) {
        clicking = true;
        for (int input = 0; input < 2; input++) {
            int slot = input;
            InvTasks.getClickExecutor().execute(() -> {
                if (InvTasks.getCurrentHandler() != handler) return false;
                ItemStack expected = slot == 0 ? pendingFirst : pendingSecond;
                ItemStack current = handler.getSlot(slot).getStack();
                boolean clicked = false;
                if (!current.isEmpty() && !areEnchantmentEquals(current, expected)) {
                    mc.interactionManager.clickSlot(handler.syncId, slot, 0, SlotActionType.QUICK_MOVE, mc.player);
                    clicked = true;
                }
                if (!areEnchantmentEquals(handler.getSlot(slot).getStack(), expected)) {
                    boolean click2 = moveToInputSlot(handler, expected, sourceSlotIndexes(handler));
                    clicked |= click2;
                }
                return clicked;
            });
        }
        InvTasks.getClickExecutor().execute(() -> {
            if (InvTasks.getCurrentHandler() != handler) return false;
            ItemStack first = handler.getSlot(0).getStack();
            ItemStack second = handler.getSlot(1).getStack();
            if (!areEnchantmentEquals(first, pendingFirst) || !areEnchantmentEquals(second, pendingSecond)) {
                boolean clicked = false;
                if (!first.isEmpty()) {
                    mc.interactionManager.clickSlot(handler.syncId, 0, 0, SlotActionType.QUICK_MOVE, mc.player);
                    clicked = true;
                }
                if (!second.isEmpty()) {
                    mc.interactionManager.clickSlot(handler.syncId, 1, 0, SlotActionType.QUICK_MOVE, mc.player);
                    clicked = true;
                }
                return clicked;
            }
            if (handler.getSlot(2).getStack().isEmpty()) return false;
            int cost = handler.getLevelCost();
            boolean creative = mc.interactionManager.getCurrentGameMode().isCreative();
            if (cost > 0
                    && (creative
                            || (cost < EnchantPathCalculator.TOO_EXPENSIVE && mc.player.experienceLevel >= cost))) {
                mc.interactionManager.clickSlot(handler.syncId, 2, 0, SlotActionType.QUICK_MOVE, mc.player);
                return true;
            }
            return false;
        });
        InvTasks.getClickExecutor().execute(() -> {
            clicking = false;
            resetPending();
            return false;
        });
    }

    private void resetPending() {
        pendingFirst = ItemStack.EMPTY;
        pendingSecond = ItemStack.EMPTY;
    }

    private static boolean areEnchantmentEquals(ItemStack first, ItemStack second) {
        return first.getItem() == second.getItem()
                && Objects.equals(
                        first.get(DataComponentTypes.ENCHANTMENTS), second.get(DataComponentTypes.ENCHANTMENTS))
                && Objects.equals(
                        first.get(DataComponentTypes.STORED_ENCHANTMENTS),
                        second.get(DataComponentTypes.STORED_ENCHANTMENTS));
    }

    private @Nullable EnchantPathCalculator.Merge findNextStep(
            List<Integer> sourceSlots, ScreenHandler handler, List<ItemStack> books) {
        boolean creative = mc.interactionManager.getCurrentGameMode().isCreative();
        Need firstNeed = null;
        lastNeed = null;
        for (NBTRef<ItemStackTemplate> ref : templates()) {
            ItemStack desired = ref.get().itemStack();
            if (desired.isEmpty()
                    || desired.isOf(Items.ENCHANTED_BOOK)
                    || desired.isOf(Items.AIR)
                    || desired.getOrDefault(DataComponentTypes.ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT)
                            .isEmpty()) {
                continue;
            }
            ToolCategory desiredCategory = ToolCategory.of(desired);
            if (desiredCategory == null) {
                continue;
            }
            for (int slotIndex : sourceSlots) {
                ItemStack target = handler.getSlot(slotIndex).getStack();
                if (!target.isEmpty()
                        && target.getCount() == 1
                        && !target.isOf(Items.ENCHANTED_BOOK)
                        && ToolCategory.of(target) == desiredCategory
                        && (!ignoreRenamed.get() || !target.contains(DataComponentTypes.CUSTOM_NAME))
                        && !hasConflictingEnchantments(target, desired)) {
                    BookPlan plan = EnchantPathCalculator.planWithBooks(
                            target,
                            books,
                            desired,
                            creative,
                            calculationMode.get().metric());
                    if (plan.result() != null) {
                        EnchantPathCalculator.Merge step =
                                EnchantPathCalculator.nextStep(plan.result().root());
                        if (step != null) {
                            return step;
                        }
                    }
                    if (!plan.complete() && firstNeed == null) {
                        firstNeed = new Need(target.copy(), desired.copy(), List.copyOf(plan.uncovered()));
                    }
                }
            }
        }
        lastNeed = firstNeed;
        return null;
    }

    private static boolean hasConflictingEnchantments(ItemStack target, ItemStack desired) {
        ItemEnchantmentsComponent current = EnchantmentHelper.getEnchantments(target);
        ItemEnchantmentsComponent template =
                desired.getOrDefault(DataComponentTypes.ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        for (var entry : template.getEnchantmentEntries()) {
            RegistryEntry<Enchantment> missing = entry.getKey();
            if (current.getLevel(missing) >= entry.getIntValue()) {
                continue;
            }
            for (RegistryEntry<Enchantment> existing : current.getEnchantments()) {
                if (!existing.equals(missing) && !Enchantment.canBeCombined(missing, existing)) {
                    return true;
                }
            }
        }
        return false;
    }

    private static boolean hasInternalConflictingEnchantments(ItemStack stack) {
        List<RegistryEntry<Enchantment>> enchantments =
                List.copyOf(EnchantmentHelper.getEnchantments(stack).getEnchantments());
        for (int first = 0; first < enchantments.size(); first++) {
            for (int second = first + 1; second < enchantments.size(); second++) {
                if (!Enchantment.canBeCombined(enchantments.get(first), enchantments.get(second))) {
                    return true;
                }
            }
        }
        return false;
    }

    private static Set<ItemStackSample> inventorySnapshot(List<Integer> sourceSlots, ScreenHandler handler) {
        Set<ItemStackSample> snapshot = new HashSet<>();
        for (int slotIndex : sourceSlots) {
            ItemStack stack = handler.getSlot(slotIndex).getStack();
            if (!stack.isEmpty()
                    && (stack.contains(DataComponentTypes.ENCHANTMENTS)
                            || stack.contains(DataComponentTypes.STORED_ENCHANTMENTS))) {
                snapshot.add(ItemStackSample.of(stack));
            }
        }
        return Set.copyOf(snapshot);
    }

    private void clearPlanCache() {
        lastPlanInventory = Set.of();
        lastPlanCreative = false;
        lastPlanMode = null;
        lastPlanStep = null;
        lastPlanNeed = null;
    }

    private static boolean sameNeed(@Nullable Need first, @Nullable Need second) {
        return first != null
                && second != null
                && areEnchantmentEquals(first.tool(), second.tool())
                && areEnchantmentEquals(first.template(), second.template())
                && first.uncovered().equals(second.uncovered());
    }

    public List<NBTRef<ItemStackTemplate>> templates() {
        return List.of(
                swordTemplate,
                bowTemplate,
                axeTemplate,
                maceTemplate,
                helmetTemplate,
                chestplateTemplate,
                elytraTemplate,
                leggingsTemplate,
                bootsTemplate,
                toolTemplate);
    }

    public @Nullable ItemStack findTemplateFor(ItemStack stack) {
        if (stack.isEmpty()) {
            return null;
        }
        ToolCategory category = ToolCategory.of(stack);
        if (category == null) {
            return null;
        }
        for (NBTRef<ItemStackTemplate> ref : templates()) {
            ItemStack desired = ref.get().itemStack();
            if (desired.isEmpty() || desired.isOf(Items.ENCHANTED_BOOK) || desired.isOf(Items.AIR)) {
                continue;
            }
            if (ToolCategory.of(desired) == category) {
                return desired;
            }
        }
        return null;
    }

    private static List<Integer> sourceSlotIndexes(ScreenHandler handler) {
        List<Integer> result = new ArrayList<>(handler.slots.size() - 1);
        for (int slot = 0; slot < handler.slots.size(); slot++) {
            if (slot != 2) {
                result.add(slot);
            }
        }
        return result;
    }

    private boolean moveToInputSlot(ScreenHandler handler, ItemStack expected, List<Integer> sourceSlots) {
        for (int source : sourceSlots) {
            if (source < 3) continue;
            ItemStack candidate = handler.getSlot(source).getStack();
            if (areEnchantmentEquals(candidate, expected)) {
                mc.interactionManager.clickSlot(handler.syncId, source, 0, SlotActionType.QUICK_MOVE, mc.player);
                return true;
            }
        }
        return false;
    }

    private record Need(ItemStack tool, ItemStack template, List<RegistryEntry<Enchantment>> uncovered) {}

    private void syncStorages() {
        if (mc.player == null || mc.world == null) {
            return;
        }
        for (ContainerPosition pos : List.copyOf(storageManager.getStorages())) {
            if (!InteractExtra.INSTANCE.isWithinInteractRange(
                    mc.player.getPos(), pos.getFirst().getPos())) {
                storageManager.removeStorage(pos);
            }
        }
        for (BlockPos blockPos : InteractExtra.INSTANCE.getCurrentInteractBlocksAround(mc.player.getPos())) {
            ContainerPosition container = ContainerPosition.resolve(mc.world, blockPos);
            if (container != null) {
                if (storageManager.addStorage(container)) {
                    storageManager.invalidate(container);
                }
            }
        }
        storageManager.tick();
    }

    private void requestBooks(ItemStack tool, ItemStack template, boolean creative, ScreenHandler handler) {
        Result plan = EnchantPathCalculator.fromCurrent(
                tool, template, creative, calculationMode.get().metric());
        if (plan == null) return;
        supplyRoot = plan.root();
        supplyAvailable.clear();
        for (int slot = 0; slot < 2; slot++) {
            addSupplyAvailable(handler.getSlot(slot).getStack());
        }
        for (int slot = 0; slot < 36; slot++) {
            addSupplyAvailable(mc.player.getInventory().getStack(slot));
        }
        rebuildSupplyTargets();
    }

    private void addSupplyAvailable(ItemStack stack) {
        for (int count = 0; count < stack.getCount(); count++) {
            supplyAvailable.add(stack.copyWithCount(1));
        }
    }

    private void rebuildSupplyTargets() {
        neededBooks.clear();
        if (supplyRoot != null) {
            collectMissingNodes(supplyRoot, new ArrayList<>(supplyAvailable));
        }
    }

    private boolean collectMissingNodes(Node node, List<ItemStack> available) {
        for (int index = 0; index < available.size(); index++) {
            if (areEnchantmentEquals(available.get(index), node.stack())) {
                available.remove(index);
                return true;
            }
        }
        if (node instanceof Merge merge) {
            boolean leftPresent = collectMissingNodes(merge.left(), available);
            boolean rightPresent = collectMissingNodes(merge.right(), available);
            if (!leftPresent || !rightPresent) {
                neededBooks.add(node.stack().copyWithCount(1));
            }
            return leftPresent && rightPresent;
        }
        if (node.stack().isOf(Items.ENCHANTED_BOOK)) {
            neededBooks.add(node.stack().copyWithCount(1));
        }
        return false;
    }

    private void removeNeededBook(ItemStack stack) {
        addSupplyAvailable(stack);
        rebuildSupplyTargets();
    }

    private boolean isNeededBook(ItemStack stack) {
        return stack != null
                && !stack.isEmpty()
                && neededBooks.stream().anyMatch(needed -> areEnchantmentEquals(needed, stack));
    }

    private void tickBookSupply() {
        if (supplyClickQueued) return;
        if (freeInventorySlots() == 0) {
            finishBookSupply();
            return;
        }
        ScreenHandler serverHandler = InvTasks.getCurrentHandler();
        if (serverHandler != mc.player.playerScreenHandler) {
            Inventory inventory = InventoryUtils.getTopInventory(serverHandler);
            // at most one click per tick
            for (int slot = 0; slot < inventory.size(); slot++) {
                ItemStack stack = inventory.getStack(slot);
                if (!isNeededBook(stack)) continue;
                // quick move empties the slot's stack instance, so match against a copy taken before the click
                ItemStack taken = stack.copy();
                int sourceSlot = slot;
                supplyClickQueued = true;
                InvTasks.getClickExecutor().execute(() -> {
                    supplyClickQueued = false;
                    if (mc.player == null
                            || mc.interactionManager == null
                            || InvTasks.getCurrentHandler() != serverHandler
                            || !areEnchantmentEquals(
                                    serverHandler.getSlot(sourceSlot).getStack(), taken)) {
                        return false;
                    }
                    mc.interactionManager.clickSlot(
                            serverHandler.syncId, sourceSlot, 0, SlotActionType.QUICK_MOVE, mc.player);
                    removeNeededBook(taken);
                    if (neededBooks.isEmpty()) finishBookSupply();
                    return true;
                });
                return;
            }
            // nothing needed left in this container; continue looking elsewhere
        }

        ContainerPosition target = storageManager.nearest(storageManager.queryContainers(this::isNeededBook));
        if (target == null) {
            target = storageManager.nearest(storageManager.exploreStream());
            if (target == null) {
                if (!storageManager.isExploring()) {
                    log(Text.translatable("message.enchant-helper.replenish-incomplete"));
                    finishBookSupply();
                }
                return;
            }
        }
        if (InteractExtra.INSTANCE.isWithinInteractRange(
                mc.player.getPos(), target.getFirst().getPos())) {
            storageManager.explore(target);
        }
    }

    private void finishBookSupply() {
        neededBooks.clear();
        supplyAvailable.clear();
        supplyRoot = null;
        InvTasks.closeServerScreen();
    }

    private int freeInventorySlots() {
        int free = 0;
        for (int slot = 0; slot < 36; slot++) {
            if (mc.player.getInventory().getStack(slot).isEmpty()) free++;
        }
        return free;
    }

    private boolean tickOpenAnvil() {
        var manager = AutoOpenScreen.INSTANCE.getAnvilManager();
        if (InvTasks.getCurrentHandler() instanceof AnvilScreenHandler || manager.isWaitingOpen()) return true;
        // only dedupe this module's own request; other modules' requests simply queue ahead in the manager
        if (anvilRequested) return true;
        boolean existing = manager.searchBlocks().findAny().isPresent();
        if (!existing
                && !(autoReplenishAnvil.get()
                        && manager.hasPlaceItem(null)
                        && manager.searchPlaces().findAny().isPresent())) return false;
        anvilRequested = true;
        int token = anvilToken;
        Consumer<ScreenHandler> done = handler -> {
            if (token != anvilToken) return;
            anvilRequested = false;
            if (handler == null) {
                log(Text.translatable("message.enchant-helper.no-anvil"));
                anvilSession = false;
            }
        };
        if (existing) manager.requestOpen(manager.searchBlocks().findFirst().get(), null, done);
        else manager.placeOrOpen(false, null, null, done);
        return true;
    }
}
