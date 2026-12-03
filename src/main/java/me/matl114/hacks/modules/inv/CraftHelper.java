package me.matl114.hacks.modules.inv;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Predicate;
import me.matl114.accessors.access.HandledScreenAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.gui.basic.DynamicSubScreenWidget;
import me.matl114.gui.elements.SlotElement;
import me.matl114.hacks.InvTasks;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.utils.HotKeyUtils;
import me.matl114.hacks.utils.recipes.SpecialCraftingType;
import me.matl114.hacks.utils.tasks.TimerExecutor;
import me.matl114.managers.Configs;
import me.matl114.managers.TaskManagers;
import me.matl114.managers.config.EnumRef;
import me.matl114.managers.config.FlagRef;
import me.matl114.managers.config.IntRef;
import me.matl114.managers.config.KeyBindRef;
import me.matl114.managers.input.MultiKeyBind;
import me.matl114.utils.InventoryUtils;
import me.matl114.utils.ItemStackUtils;
import me.matl114.utils.RegistryUtils;
import me.matl114.utils.algorithms.LimitedSpeedExecutor;
import me.matl114.utils.config.ValueAccessor;
import net.minecraft.client.gui.screen.Screen;
import net.minecraft.client.gui.screen.ingame.CraftingScreen;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.gui.screen.ingame.InventoryScreen;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.enchantment.EnchantmentHelper;
import net.minecraft.enchantment.Enchantments;
import net.minecraft.entity.player.PlayerInventory;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.recipe.CraftingRecipe;
import net.minecraft.recipe.input.CraftingRecipeInput;
import net.minecraft.screen.AbstractCraftingScreenHandler;
import net.minecraft.screen.CartographyTableScreenHandler;
import net.minecraft.screen.PlayerScreenHandler;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.screen.SmithingScreenHandler;
import net.minecraft.screen.slot.Slot;
import net.minecraft.screen.slot.SlotActionType;

public class CraftHelper extends BaseModule {
    public static final String QUICK_CRAFT = "quick-craft";
    private static final Set<Item> NETHERITE_UPGRADE_BASES = Set.of(
            Items.DIAMOND_SWORD,
            Items.DIAMOND_PICKAXE,
            Items.DIAMOND_AXE,
            Items.DIAMOND_SHOVEL,
            Items.DIAMOND_HOE,
            Items.DIAMOND_HELMET,
            Items.DIAMOND_CHESTPLATE,
            Items.DIAMOND_LEGGINGS,
            Items.DIAMOND_BOOTS,
            Items.DIAMOND_HORSE_ARMOR,
            Items.DIAMOND_SPEAR,
            Items.DIAMOND_NAUTILUS_ARMOR);

    public final ModulePath craftHelper = makePath(Configs.INV_CONFIG, "craft-helper");
    private final ModulePath enablePath = craftHelper.add("enable");
    private final AtomicBoolean autoTaskRunning = new AtomicBoolean(false);
    private final TimerExecutor submitTimer = new TimerExecutor();
    private ScreenHandler batchSessionHandler;
    private int batchesDone;
    private boolean gridDirty;

    public CraftHelper() {
        super("CraftHelper");
        bindFlag(enable);
        bindFlag(dropCraft);
        bindFlag(onlyMaxEnchanted);
    }

    public final FlagRef enable = flagBuilder(enablePath).build();
    public final FlagRef dropCraft = flagBuilder(craftHelper.add("drop-craft")).build();
    public final FlagRef showToggleButton = flagBuilder(craftHelper.add("show-toggle-button"))
            .defaultValue(true)
            .build();

    public final FlagRef allowInventoryGrid = flagBuilder(craftHelper.add("allow-inventory-grid"))
            .defaultValue(true)
            .build();

    public final FlagRef onlyMaxEnchanted =
            flagBuilder(craftHelper.add("only-max-enchanted")).build();

    public final KeyBindRef enableHotkey = hotkey(craftHelper.add("hotkey"), new MultiKeyBind())
            .registerHotkey(HotKeyUtils.asNonInputHandler(HotKeyUtils.wrapFlagAsToggle(enablePath.toPath(), enable)))
            .build();

    public final EnumRef<SpecialCraftingType> craftType = builder(
                    craftHelper.add("craft-type"), SpecialCraftingType.class)
            .defaultValue(SpecialCraftingType.FIREWORK_ROCKET)
            .build();

    public final IntRef maxGroups = intBuilder(craftHelper.add("max-groups"))
            .defaultValue(64)
            .validator(Configs.intRange(1, 4096))
            .build();

    public final IntRef batchesPerTick = intBuilder(craftHelper.add("batches-per-tick"))
            .defaultValue(1)
            .validator(Configs.intRange(1, 64))
            .build();

    // Several clicks sent in one tick carry the same revision, so the server answers each later one with a full
    // resync of an intermediate state; those arrive a few ticks later. Wait them out before planning the next round
    // (single player needed about 4 ticks; raise it with network latency).
    public final IntRef submitCooldown = intBuilder(craftHelper.add("submit-cooldown"))
            .defaultValue(5)
            .validator(Configs.intRange(0, 200))
            .build();

    public final IntRef gunpowderPerRocket = intBuilder(craftHelper.add("gunpowder-per-rocket"))
            .defaultValue(3)
            .validator(Configs.intRange(1, 3))
            .build();

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(Listener.getPostGameTick(), this::onTick);
        registerListener(
                Listener.getPostInitializeScreen().getChannel(HandledScreen.class),
                this::onCraftHelperScreenInitialize);
        TaskManagers.getToggleManager().register(TaskManagers.PREFIX_BUTTON_TOGGLE + "." + "craft-helper", enable);
        TaskManagers.getToggleManager()
                .register(TaskManagers.PREFIX_BUTTON_TOGGLE + "." + "craft-helper-drop-craft", dropCraft);
        TaskManagers.getTaskManager().register(TaskManagers.PREFIX_BUTTON_TASKS + "." + QUICK_CRAFT, this::quickCraft);
        TaskManagers.getTaskManager()
                .register(TaskManagers.PREFIX_BUTTON_TASKS + "." + "craft-helper-auto-save", this::autoSave);
        TaskManagers.getTaskManager()
                .register(TaskManagers.PREFIX_BUTTON_TASKS + "." + "craft-helper-auto-take", this::autoTake);
    }

    private void onCraftHelperScreenInitialize(Event<Screen> event) {
        if (checkNull() || !showToggleButton.get()) {
            return;
        }
        if (event.context instanceof CraftingScreen craftingScreen) {
            addCraftingScreenButton(craftingScreen);
        } else if (event.context instanceof InventoryScreen inventoryScreen
                && !mc.interactionManager.getCurrentGameMode().isCreative()) {
            addInventoryScreenButton(inventoryScreen);
        }
    }

    private void addCraftingScreenButton(CraftingScreen screen) {
        HandledScreenAccess access = HandledScreenAccess.of(screen);
        DynamicSubScreenWidget subScreen =
                new DynamicSubScreenWidget(ValueAccessor.ofIgnore(access::getScreenX), ValueAccessor.ofIgnore(0));
        // CraftingScreen: FastCraft has drop at (120, h/2-72), lock/craft at (95|120, h/2-25), icon at (150, top+56).
        // Toggle sits left of the drop button (above lock); the target icon sits right of the output slot, above
        // FastCraft's icon (below it is the player inventory).
        addCraftHelperWidgets(subScreen, access, 95, screen.height / 2 - 72, 150, 36, false);
        access.addDrawableChildTo(subScreen);
    }

    private void addInventoryScreenButton(InventoryScreen screen) {
        HandledScreenAccess access = HandledScreenAccess.of(screen);
        DynamicSubScreenWidget subScreen =
                new DynamicSubScreenWidget(ValueAccessor.ofIgnore(access::getScreenX), ValueAccessor.ofIgnore(0));
        // InventoryScreen: FastCraft has drop/craft/lock in the x=150 column (h/2-72, h/2-38, h/2-25) and its icon at
        // (132, top+55), left of that column. Toggle sits right of the drop button, outside the screen (x=178); the
        // target icon mirrors FastCraft's icon on the right side, below the toggle, at the same height (top+55).
        addCraftHelperWidgets(subScreen, access, 178, screen.height / 2 - 72, 180, 55, true);
        access.addDrawableChildTo(subScreen);
    }

    private void addCraftHelperWidgets(
            DynamicSubScreenWidget subScreen,
            HandledScreenAccess access,
            int toggleX,
            int toggleY,
            int iconX,
            int iconYOffset,
            boolean inventoryScreen) {
        Runnable toggle = HotKeyUtils.wrapFlagAsToggle(enablePath.toPath(), enable);
        ELEMENT_FACTORY
                .createToggleButton(
                        "widget.craft-helper.toggle",
                        ValueAccessor.of(enable::get, bl -> {
                            if (bl != enable.get()) {
                                toggle.run();
                            }
                        }),
                        toggleX,
                        toggleY,
                        24,
                        12)
                .addToSub(subScreen);

        SlotElement targetIcon =
                new SlotElement(() -> new ItemStack(craftType.get().displayOutput())).setSlotFrame(false);
        if (inventoryScreen) {
            targetIcon.setInSlot(false);
        }
        ELEMENT_FACTORY
                .createElement(targetIcon, null, null, iconX, access.getScreenY() + iconYOffset, 18, 18)
                .setRenderHandler(targetIcon.withRenderCondition(v -> enable.get()))
                .addToSub(subScreen);
    }

    private Item cartographyMaterial(SpecialCraftingType type) {
        return switch (type) {
            case MAP_EXTENDING -> Items.PAPER;
            case MAP_CLONING -> Items.MAP;
            case MAP_LOCKING -> Items.GLASS_PANE;
            default -> Items.AIR;
        };
    }

    public void onTick(Event<ClientPlayerEntity> event) {
        if (!enable.get()
                || checkNull()
                || !submitTimer.canRun(submitCooldown.get())
                || !autoTaskRunning.compareAndSet(false, true)) {
            return;
        }
        boolean queued = runAutoTask(event.context());
        if (!queued) {
            autoTaskRunning.set(false);
        }
    }

    private int queueSmithingUpgrade(ScreenHandler handler) {
        if (!(handler instanceof SmithingScreenHandler) || !isSameHandler(handler)) {
            return 0;
        }
        LimitedSpeedExecutor executor = InvTasks.getClickExecutor();
        int outputIndex = 3;
        if (!handler.getSlot(outputIndex).getStack().isEmpty()) {
            executor.execute(() -> quickMoveOutput(handler, outputIndex));
            return 1;
        }

        int queued = 0;
        queued += queueClearSlotIfInvalid(handler, 0, this::isNetheriteUpgradeTemplate, executor);
        queued += queueClearSlotIfInvalid(handler, 1, this::isNetheriteUpgradeBase, executor);
        queued += queueClearSlotIfInvalid(handler, 2, stack -> stack.isOf(Items.NETHERITE_INGOT), executor);
        queued += queueMoveSourceIfEmpty(handler, 0, this::isNetheriteUpgradeTemplate, executor);
        queued += queueMoveSourceIfEmpty(handler, 1, this::isNetheriteUpgradeBase, executor);
        queued += queueMoveSourceIfEmpty(handler, 2, stack -> stack.isOf(Items.NETHERITE_INGOT), executor);
        return queued;
    }

    private int queueCartography(
            ScreenHandler handler, CartographyTableScreenHandler cartographyHandler, SpecialCraftingType type) {
        if (!isSameHandler(handler)) {
            return 0;
        }
        LimitedSpeedExecutor executor = InvTasks.getClickExecutor();
        int outputIndex = handler.slots.indexOf(cartographyHandler.getSlot(2));
        if (outputIndex >= 0 && !handler.getSlot(outputIndex).getStack().isEmpty()) {
            executor.execute(() -> quickMoveOutput(handler, outputIndex));
            return 1;
        }

        int mapIndex = handler.slots.indexOf(cartographyHandler.getSlot(0));
        int materialIndex = handler.slots.indexOf(cartographyHandler.getSlot(1));
        if (mapIndex < 0 || materialIndex < 0) {
            return 0;
        }
        Slot mapSlot = handler.getSlot(mapIndex);
        Slot materialSlot = handler.getSlot(materialIndex);
        Predicate<ItemStack> materialPredicate = cartographyMaterialPredicate(type);
        int queued = 0;
        Predicate<ItemStack> mapPredicate = cartographyMapPredicate(type);
        if (!mapSlot.getStack().isEmpty() && !mapPredicate.test(mapSlot.getStack())) {
            queued += queueClearSlotIfInvalid(handler, mapIndex, mapPredicate, executor);
        }
        if (!materialSlot.getStack().isEmpty() && !materialPredicate.test(materialSlot.getStack())) {
            queued += queueClearSlotIfInvalid(handler, materialIndex, materialPredicate, executor);
        }
        queued += queueMoveSourceIfEmpty(handler, mapIndex, mapPredicate, executor);
        queued += queueMoveSourceIfEmpty(handler, materialIndex, materialPredicate, executor);
        return queued;
    }

    private Predicate<ItemStack> cartographyMaterialPredicate(SpecialCraftingType type) {
        Item material = cartographyMaterial(type);
        return stack -> stack.isOf(material);
    }

    private Predicate<ItemStack> cartographyMapPredicate(SpecialCraftingType type) {
        if (type != SpecialCraftingType.MAP_LOCKING) {
            return stack -> stack.isOf(Items.FILLED_MAP);
        }
        return stack -> stack.isOf(Items.FILLED_MAP) && !stack.contains(DataComponentTypes.MAP_POST_PROCESSING);
    }

    private int queueClearSlotIfInvalid(
            ScreenHandler handler, int slotIndex, Predicate<ItemStack> predicate, LimitedSpeedExecutor executor) {
        if (slotIndex < 0 || slotIndex >= handler.slots.size()) {
            return 0;
        }
        Slot slot = handler.getSlot(slotIndex);
        if (slot.getStack().isEmpty() || predicate.test(slot.getStack())) {
            return 0;
        }
        executor.execute(() -> {
            if (!isSameHandler(handler) || !handler.getCursorStack().isEmpty()) {
                return false;
            }
            if (!handler.getSlot(slotIndex).getStack().isEmpty()) {
                mc.interactionManager.clickSlot(handler.syncId, slotIndex, 0, SlotActionType.QUICK_MOVE, mc.player);
                return true;
            }
            return false;
        });
        return 1;
    }

    private int queueMoveSourceIfEmpty(
            ScreenHandler handler,
            int destinationIndex,
            Predicate<ItemStack> predicate,
            LimitedSpeedExecutor executor) {
        if (destinationIndex < 0
                || destinationIndex >= handler.slots.size()
                || (!handler.getSlot(destinationIndex).getStack().isEmpty()
                        && predicate.test(handler.getSlot(destinationIndex).getStack()))) {
            return 0;
        }
        executor.execute(() -> {
            if (!isSameHandler(handler) || !handler.getCursorStack().isEmpty()) {
                return false;
            }
            Slot source = findPlayerSource(handler, predicate);
            if (source == null) {
                return false;
            }
            mc.interactionManager.clickSlot(
                    handler.syncId, handler.slots.indexOf(source), 0, SlotActionType.QUICK_MOVE, mc.player);
            return true;
        });
        return 1;
    }

    private boolean quickMoveOutput(ScreenHandler handler, int outputIndex) {
        FastCraft fastCraft = InvTasks.getFastCraft();
        return fastCraft != null && fastCraft.craftAtSlotIndex(handler, outputIndex, dropCraft.get());
    }

    private boolean isNetheriteUpgradeTemplate(ItemStack stack) {
        return stack.isOf(Items.NETHERITE_UPGRADE_SMITHING_TEMPLATE);
    }

    private boolean isNetheriteUpgradeBase(ItemStack stack) {
        if (!NETHERITE_UPGRADE_BASES.contains(stack.getItem())) {
            return false;
        }
        return !onlyMaxEnchanted.get() || hasMaxEnchantment(stack);
    }

    private boolean hasMaxEnchantment(ItemStack stack) {
        var registry = ItemStackUtils.registry();
        var protection = RegistryUtils.getRegistryEntry(registry, Enchantments.PROTECTION);
        var unbreaking = RegistryUtils.getRegistryEntry(registry, Enchantments.UNBREAKING);
        return (protection != null && EnchantmentHelper.getLevel(protection, stack) >= 4)
                || (unbreaking != null && EnchantmentHelper.getLevel(unbreaking, stack) >= 3);
    }

    private boolean runAutoTask(ClientPlayerEntity player) {
        ScreenHandler handler = InvTasks.getCurrentHandler(player);
        resetBatchSession(handler);
        if (handler == null || !handler.getCursorStack().isEmpty() || mc.interactionManager == null) {
            return false;
        }

        SpecialCraftingType type = craftType.get();
        if (handler instanceof SmithingScreenHandler && type == SpecialCraftingType.NETHERITE_UPGRADE) {
            int queued = queueSmithingUpgrade(handler);
            queueRelease(queued > 0);
            return queued > 0;
        }
        if (handler instanceof CartographyTableScreenHandler cartographyHandler && type.isCartography()) {
            int queued = queueCartography(handler, cartographyHandler, type);
            queueRelease(queued > 0);
            return queued > 0;
        }

        if (!supportsAutoMaterialHandling(type)) {
            return false;
        }

        if (handler instanceof PlayerScreenHandler && !allowInventoryGrid.get()) {
            return false;
        }

        if (handler instanceof AbstractCraftingScreenHandler craftingHandler) {
            if (isCraftingGridEmpty(craftingHandler)) {
                gridDirty = false;
            }

            int queued = 0;
            boolean firstPlanFailed = false;
            int batchesDoneAtRoundStart = batchesDone;
            int queuedBatches = 0;
            for (int k = 0;
                    k < batchesPerTick.get()
                            && batchesDone < maxGroups.get()
                            && batchesDoneAtRoundStart + queuedBatches < maxGroups.get();
                    k++) {
                BatchPlan plan = planBatch(handler, craftingHandler, type);
                if (plan == null) {
                    firstPlanFailed = k == 0;
                    break;
                }
                int batchTasks = queueBatch(handler, craftingHandler, plan, false);
                queued += batchTasks;
                if (batchTasks > 0) {
                    queuedBatches++;
                }
            }
            if (queued > 0) {
                queueRoundEnd();
                return true;
            }

            if (firstPlanFailed && !isCraftingGridEmpty(craftingHandler) && gridDirty) {
                int cleared = queueClearCraftingInputs(handler, craftingHandler, InvTasks.getClickExecutor());
                if (cleared > 0) {
                    queueRoundEnd();
                    return true;
                }
            }
            return false;
        }

        if (InventoryUtils.isContainer(handler)) {
            int queued = queueAutoSave(handler, craftType.get());
            queued += queueAutoTake(handler, craftType.get(), maxGroups.get());
            queueRelease(queued > 0);
            return queued > 0;
        }
        return false;
    }

    public void quickCraft() {
        quickCraft(maxGroups.get());
    }

    public void autoSave() {
        if (checkNull() || !supportsAutoMaterialHandling(craftType.get())) {
            return;
        }
        ScreenHandler handler = InvTasks.getCurrentHandler();
        if (handler != null && InventoryUtils.isContainer(handler)) {
            queueAutoSave(handler, craftType.get());
        }
    }

    public void autoTake() {
        if (checkNull() || !supportsAutoMaterialHandling(craftType.get())) {
            return;
        }
        ScreenHandler handler = InvTasks.getCurrentHandler();
        if (handler != null && InventoryUtils.isContainer(handler)) {
            queueAutoTake(handler, craftType.get(), maxGroups.get());
        }
    }

    public int quickCraft(int groupLimit) {
        if (groupLimit <= 0 || checkNull() || !enable.get()) {
            return 0;
        }

        ScreenHandler screenHandler = InvTasks.getCurrentHandler();
        if ((screenHandler instanceof PlayerScreenHandler && !allowInventoryGrid.get())
                || !(screenHandler instanceof AbstractCraftingScreenHandler craftingHandler)
                || !screenHandler.getCursorStack().isEmpty()) {
            return 0;
        }

        resetBatchSession(screenHandler);
        BatchPlan plan = planBatch(screenHandler, craftingHandler, craftType.get());
        if (plan == null) {
            return 0;
        }
        return queueBatch(screenHandler, craftingHandler, plan, false);
    }

    private int queuePrepareRecipe(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, SpecialCraftingType type) {
        if (!type.requiresManualPlacement()) {
            return 0;
        }
        resetBatchSession(handler);
        BatchPlan plan = planBatch(handler, craftingHandler, type);
        if (plan == null) {
            return 0;
        }
        return queueBatch(handler, craftingHandler, plan, false);
    }

    private int queueBatch(
            ScreenHandler handler,
            AbstractCraftingScreenHandler craftingHandler,
            BatchPlan plan,
            boolean releaseAfter) {
        if (plan == null) {
            return 0;
        }

        LimitedSpeedExecutor executor = InvTasks.getClickExecutor();
        BatchRun run = new BatchRun();
        int queued = 0;
        List<Slot> inputSlots = craftingHandler.getInputSlots();
        Map<Integer, RecipeSlotPlan> rolePlans = new LinkedHashMap<>();
        for (RecipeSlotPlan slotPlan : plan.slotPlans()) {
            rolePlans.put(slotPlan.slotIndex(), slotPlan);
        }
        for (Slot inputSlot : inputSlots) {
            int slotIndex = handler.slots.indexOf(inputSlot);
            RecipeSlotPlan rolePlan = rolePlans.get(slotIndex);
            if (rolePlan == null
                    || (!inputSlot.getStack().isEmpty() && !rolePlan.predicate().test(inputSlot.getStack()))) {
                queued += queueBatchClearSlot(
                        handler,
                        craftingHandler,
                        run,
                        executor,
                        slotIndex,
                        rolePlan == null ? null : rolePlan.predicate());
            }
        }
        for (RecipeSlotPlan slotPlan : plan.slotPlans()) {
            executor.execute(() -> {
                if (!isBatchTaskReady(handler, craftingHandler, run, slotPlan.slotIndex())) {
                    return false;
                }
                Slot target = handler.getSlot(slotPlan.slotIndex());
                ItemStack originalStack = target.getStack().copy();
                try {
                    return fillRecipeSlot(handler, craftingHandler, run, slotPlan, plan.batchSize(), target);
                } finally {
                    if (!ItemStack.areEqual(originalStack, target.getStack())) {
                        gridDirty = true;
                    }
                }
            });
            queued++;
        }

        int[] roleSlotIndices =
                plan.slotPlans().stream().mapToInt(RecipeSlotPlan::slotIndex).toArray();
        executor.execute(() -> {
            if (!isBatchTaskReady(handler, craftingHandler, run, roleSlotIndices)) {
                return false;
            }
            int outputIndex = handler.slots.indexOf(craftingHandler.getOutputSlot());
            if (outputIndex < 0 || outputIndex >= handler.slots.size()) {
                run.active = false;
                return false;
            }
            for (Slot inputSlot : craftingHandler.getInputSlots()) {
                int slotIndex = handler.slots.indexOf(inputSlot);
                RecipeSlotPlan rolePlan = rolePlans.get(slotIndex);
                ItemStack stack = inputSlot.getStack();
                if (rolePlan == null) {
                    if (!stack.isEmpty()) {
                        run.active = false;
                        return false;
                    }
                } else if (stack.isEmpty()
                        || !rolePlan.predicate().test(stack)
                        || stack.getCount() != plan.batchSize()) {
                    run.active = false;
                    return false;
                }
            }

            if (!simulateServerCraft(handler, craftingHandler, plan, dropCraft.get())) {
                // Could not predict the whole batch: fall back to predicting a single craft locally.
                craftingHandler.getOutputSlot().setStack(plan.expectedOutput().copy());
            }
            FastCraft fastCraft = InvTasks.getFastCraft();
            if (fastCraft == null || !fastCraft.craftAtSlotIndex(handler, outputIndex, dropCraft.get())) {
                run.active = false;
                return false;
            }
            batchesDone++;
            return true;
        });
        queued++;

        if (releaseAfter) {
            queueRoundEnd();
        }
        return queued;
    }

    private int queueBatchClearSlot(
            ScreenHandler handler,
            AbstractCraftingScreenHandler craftingHandler,
            BatchRun run,
            LimitedSpeedExecutor executor,
            int slotIndex,
            Predicate<ItemStack> acceptable) {
        executor.execute(() -> {
            if (!isBatchTaskReady(handler, craftingHandler, run, slotIndex)) {
                return false;
            }
            ItemStack stack = handler.getSlot(slotIndex).getStack();
            if (stack.isEmpty() || (acceptable != null && acceptable.test(stack))) {
                return false;
            }
            mc.interactionManager.clickSlot(handler.syncId, slotIndex, 0, SlotActionType.QUICK_MOVE, mc.player);
            return true;
        });
        return 1;
    }

    private boolean isBatchTaskReady(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, BatchRun run, int... slotIndices) {
        if (!run.active || !isSameHandler(handler) || !handler.getCursorStack().isEmpty()) {
            run.active = false;
            return false;
        }
        for (Slot inputSlot : craftingHandler.getInputSlots()) {
            if (!handler.slots.contains(inputSlot)) {
                run.active = false;
                return false;
            }
        }
        for (int slotIndex : slotIndices) {
            if (slotIndex < 0
                    || slotIndex >= handler.slots.size()
                    || !craftingHandler.getInputSlots().contains(handler.getSlot(slotIndex))) {
                run.active = false;
                return false;
            }
        }
        return true;
    }

    private boolean fillRecipeSlot(
            ScreenHandler handler,
            AbstractCraftingScreenHandler craftingHandler,
            BatchRun run,
            RecipeSlotPlan slotPlan,
            int targetCount,
            Slot target) {
        ItemStack targetStack = target.getStack();
        if (!targetStack.isEmpty()) {
            if (slotPlan.predicate().test(targetStack) && targetStack.getCount() == targetCount) {
                return false;
            }
            if (!slotPlan.predicate().test(targetStack) || targetStack.getCount() > targetCount) {
                run.active = false;
                return false;
            }
        }

        boolean clicked = false;
        List<Slot> inputSlots = craftingHandler.getInputSlots();
        if (targetStack.isEmpty() && canShiftClickIntoInput(handler, inputSlots, target, slotPlan.predicate())) {
            Slot source = findExactMainInventorySource(handler, slotPlan.predicate(), targetCount);
            if (source != null) {
                int sourceIndex = handler.slots.indexOf(source);
                mc.interactionManager.clickSlot(handler.syncId, sourceIndex, 0, SlotActionType.QUICK_MOVE, mc.player);
                clicked = true;
                if (isExactRoleStack(target.getStack(), slotPlan.predicate(), targetCount)) {
                    return true;
                }
                if (!target.getStack().isEmpty()
                        && (!slotPlan.predicate().test(target.getStack())
                                || target.getStack().getCount() > targetCount)) {
                    run.active = false;
                    return clicked;
                }
            }
        }

        int sourceIndex = -1;
        while (target.getStack().getCount() < targetCount) {
            ItemStack destination = target.getStack();
            if (!destination.isEmpty() && !slotPlan.predicate().test(destination)) {
                if (!handler.getCursorStack().isEmpty()) {
                    returnCursorToInventory(handler, craftingHandler, sourceIndex);
                }
                run.active = false;
                return clicked;
            }
            if (handler.getCursorStack().isEmpty()) {
                Slot source = findPlayerSource(handler, craftingHandler, slotPlan.predicate());
                if (source == null) {
                    run.active = false;
                    return clicked;
                }
                sourceIndex = handler.slots.indexOf(source);
                if (sourceIndex < 0 || sourceIndex >= handler.slots.size()) {
                    run.active = false;
                    return clicked;
                }
                mc.interactionManager.clickSlot(handler.syncId, sourceIndex, 0, SlotActionType.PICKUP, mc.player);
                clicked = true;
            } else if (!slotPlan.predicate().test(handler.getCursorStack())) {
                if (!returnCursorToInventory(handler, craftingHandler, sourceIndex)) {
                    run.active = false;
                    return clicked;
                }
                sourceIndex = -1;
                continue;
            }

            int need = targetCount - target.getStack().getCount();
            ItemStack cursor = handler.getCursorStack();
            if (cursor.isEmpty()) {
                run.active = false;
                return clicked;
            }
            if (cursor.getCount() > need && targetCount != cursor.getMaxCount()) {
                returnCursorToInventory(handler, craftingHandler, sourceIndex);
                run.active = false;
                return clicked;
            }
            mc.interactionManager.clickSlot(
                    handler.syncId, handler.slots.indexOf(target), 0, SlotActionType.PICKUP, mc.player);
            clicked = true;
            ItemStack placed = target.getStack();
            if (placed.isEmpty() || !slotPlan.predicate().test(placed) || placed.getCount() > targetCount) {
                if (!handler.getCursorStack().isEmpty()) {
                    returnCursorToInventory(handler, craftingHandler, sourceIndex);
                }
                run.active = false;
                return clicked;
            }
        }

        if (!handler.getCursorStack().isEmpty() && !returnCursorToInventory(handler, craftingHandler, sourceIndex)) {
            run.active = false;
            return clicked;
        }
        if (!isExactRoleStack(target.getStack(), slotPlan.predicate(), targetCount)) {
            if (!handler.getCursorStack().isEmpty()) {
                returnCursorToInventory(handler, craftingHandler, -1);
            }
            run.active = false;
            return clicked;
        }
        return clicked;
    }

    private boolean canShiftClickIntoInput(
            ScreenHandler handler, List<Slot> inputSlots, Slot target, Predicate<ItemStack> predicate) {
        if (handler instanceof PlayerScreenHandler) {
            return false;
        }
        int targetInputIndex = inputSlots.indexOf(target);
        if (targetInputIndex < 0) {
            return false;
        }
        for (Slot inputSlot : inputSlots) {
            if (inputSlot == target) {
                continue;
            }
            ItemStack stack = inputSlot.getStack();
            if (!stack.isEmpty() && predicate.test(stack) && stack.getCount() < stack.getMaxCount()) {
                return false;
            }
        }
        for (int i = 0; i < inputSlots.size(); i++) {
            if (inputSlots.get(i).getStack().isEmpty()) {
                return i == targetInputIndex;
            }
        }
        return false;
    }

    private Slot findExactMainInventorySource(ScreenHandler handler, Predicate<ItemStack> predicate, int count) {
        for (Slot slot : handler.slots) {
            if (!isMainInventorySlot(slot)
                    || slot.getStack().isEmpty()
                    || !predicate.test(slot.getStack())
                    || slot.getStack().getCount() != count) {
                continue;
            }
            return slot;
        }
        return null;
    }

    private boolean isExactRoleStack(ItemStack stack, Predicate<ItemStack> predicate, int count) {
        return !stack.isEmpty() && predicate.test(stack) && stack.getCount() == count;
    }

    private int queueClearCraftingInputs(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, LimitedSpeedExecutor executor) {
        int queued = 0;
        BatchRun run = new BatchRun();
        for (Slot inputSlot : craftingHandler.getInputSlots()) {
            if (inputSlot.getStack().isEmpty()) {
                continue;
            }
            int slotIndex = handler.slots.indexOf(inputSlot);
            if (slotIndex < 0) {
                continue;
            }
            queued++;
            executor.execute(() -> {
                if (!isBatchTaskReady(handler, craftingHandler, run, slotIndex)) {
                    return false;
                }
                if (!handler.getSlot(slotIndex).getStack().isEmpty()) {
                    mc.interactionManager.clickSlot(handler.syncId, slotIndex, 0, SlotActionType.QUICK_MOVE, mc.player);
                    return true;
                }
                return false;
            });
        }
        return queued;
    }

    private List<RecipeSlotPlan> createRecipePlans(
            AbstractCraftingScreenHandler craftingHandler, SpecialCraftingType type) {
        List<Slot> slots = craftingHandler.getInputSlots();
        int width = craftingHandler.getWidth();
        int height = craftingHandler.getHeight();
        List<RecipeSlotPlan> plans = new ArrayList<>();
        switch (type) {
            case FIREWORK_ROCKET -> {
                return createFireworkRecipePlans(slots);
            }
            case MAP_EXTENDING -> {
                if (width < 3 || height < 3) {
                    return List.of();
                }
                for (int i = 0; i < 9; i++) {
                    int slot = handlerSlotIndex(slots.get(i));
                    if (i == 4) {
                        plans.add(new RecipeSlotPlan("map", slot, stack -> stack.isOf(Items.FILLED_MAP)));
                    } else {
                        plans.add(new RecipeSlotPlan("paper", slot, stack -> stack.isOf(Items.PAPER)));
                    }
                }
            }
            case MAP_CLONING -> {
                plans.add(new RecipeSlotPlan(
                        "filled-map", handlerSlotIndex(slots.get(0)), stack -> stack.isOf(Items.FILLED_MAP)));
                plans.add(new RecipeSlotPlan("map", handlerSlotIndex(slots.get(1)), stack -> stack.isOf(Items.MAP)));
            }
            case BOOK_CLONING -> {
                plans.add(new RecipeSlotPlan(
                        "written-book", handlerSlotIndex(slots.get(0)), stack -> stack.isOf(Items.WRITTEN_BOOK)));
                plans.add(new RecipeSlotPlan(
                        "writable-book", handlerSlotIndex(slots.get(1)), stack -> stack.isOf(Items.WRITABLE_BOOK)));
            }
            case FIREWORK_STAR_FADE -> {
                plans.add(new RecipeSlotPlan(
                        "star", handlerSlotIndex(slots.get(0)), stack -> stack.isOf(Items.FIREWORK_STAR)));
                plans.add(new RecipeSlotPlan("dye", handlerSlotIndex(slots.get(1)), SpecialCraftingType::isDye));
            }
            case BANNER_DUPLICATE -> {
                plans.add(new RecipeSlotPlan("banner", handlerSlotIndex(slots.get(0)), SpecialCraftingType::isBanner));
                plans.add(new RecipeSlotPlan("banner", handlerSlotIndex(slots.get(1)), SpecialCraftingType::isBanner));
            }
        }
        return plans.stream().filter(plan -> plan.slotIndex() >= 0).toList();
    }

    private List<RecipeSlotPlan> createFireworkRecipePlans(List<Slot> inputSlots) {
        List<RecipeRole> roles = List.of(
                new RecipeRole("paper", 1, stack -> stack.isOf(Items.PAPER)),
                new RecipeRole("gunpowder", gunpowderPerRocket.get(), stack -> stack.isOf(Items.GUNPOWDER)));
        List<List<Integer>> assignedSlots = new ArrayList<>();
        Set<Integer> usedSlots = new HashSet<>();
        for (RecipeRole role : roles) {
            assignedSlots.add(new ArrayList<>());
        }

        for (int roleIndex = 0; roleIndex < roles.size(); roleIndex++) {
            RecipeRole role = roles.get(roleIndex);
            List<Integer> matchingSlots = new ArrayList<>();
            for (int inputIndex = 0; inputIndex < inputSlots.size(); inputIndex++) {
                if (!usedSlots.contains(inputIndex)
                        && role.predicate().test(inputSlots.get(inputIndex).getStack())) {
                    matchingSlots.add(inputIndex);
                }
            }
            matchingSlots.sort((left, right) -> Integer.compare(
                    inputSlots.get(right).getStack().getCount(),
                    inputSlots.get(left).getStack().getCount()));
            for (int inputIndex : matchingSlots) {
                if (assignedSlots.get(roleIndex).size() >= role.count()) {
                    break;
                }
                assignedSlots.get(roleIndex).add(inputIndex);
                usedSlots.add(inputIndex);
            }
        }

        for (int roleIndex = 0; roleIndex < roles.size(); roleIndex++) {
            RecipeRole role = roles.get(roleIndex);
            for (int inputIndex = 0;
                    inputIndex < inputSlots.size()
                            && assignedSlots.get(roleIndex).size() < role.count();
                    inputIndex++) {
                if (!usedSlots.contains(inputIndex)
                        && inputSlots.get(inputIndex).getStack().isEmpty()) {
                    assignedSlots.get(roleIndex).add(inputIndex);
                    usedSlots.add(inputIndex);
                }
            }
        }

        for (int roleIndex = 0; roleIndex < roles.size(); roleIndex++) {
            RecipeRole role = roles.get(roleIndex);
            for (int inputIndex = 0;
                    inputIndex < inputSlots.size()
                            && assignedSlots.get(roleIndex).size() < role.count();
                    inputIndex++) {
                ItemStack stack = inputSlots.get(inputIndex).getStack();
                if (!usedSlots.contains(inputIndex)
                        && !stack.isEmpty()
                        && !role.predicate().test(stack)) {
                    assignedSlots.get(roleIndex).add(inputIndex);
                    usedSlots.add(inputIndex);
                }
            }
        }

        List<RecipeSlotPlan> plans = new ArrayList<>();
        for (int roleIndex = 0; roleIndex < roles.size(); roleIndex++) {
            RecipeRole role = roles.get(roleIndex);
            if (assignedSlots.get(roleIndex).size() != role.count()) {
                return List.of();
            }
            for (int inputIndex : assignedSlots.get(roleIndex)) {
                int slotIndex = handlerSlotIndex(inputSlots.get(inputIndex));
                if (slotIndex < 0) {
                    return List.of();
                }
                plans.add(new RecipeSlotPlan(role.group(), slotIndex, role.predicate()));
            }
        }
        return plans;
    }

    private int handlerSlotIndex(Slot slot) {
        ScreenHandler handler = InvTasks.getCurrentHandler();
        return handler == null ? -1 : handler.slots.indexOf(slot);
    }

    private int minimumGridSlots(SpecialCraftingType type) {
        return switch (type) {
            case MAP_EXTENDING -> 9;
            case FIREWORK_ROCKET -> Math.min(4, 1 + gunpowderPerRocket.get());
            default -> 2;
        };
    }

    private int queueAutoSave(ScreenHandler handler, SpecialCraftingType type) {
        LimitedSpeedExecutor executor = InvTasks.getClickExecutor();
        int queued = 0;
        for (int i = 0; i < handler.slots.size(); i++) {
            Slot slot = handler.slots.get(i);
            if (!(slot.inventory instanceof PlayerInventory) || slot.getStack().isEmpty()) {
                continue;
            }
            if (!type.isProduct(slot.getStack(), mc.world.getRegistryManager())) {
                continue;
            }
            final int index = i;
            queued++;
            executor.execute(() -> {
                if (!isSameHandler(handler) || !handler.getCursorStack().isEmpty()) {
                    return false;
                }
                ItemStack stack = handler.getSlot(index).getStack();
                if (!stack.isEmpty() && type.isProduct(stack, mc.world.getRegistryManager())) {
                    mc.interactionManager.clickSlot(handler.syncId, index, 0, SlotActionType.QUICK_MOVE, mc.player);
                    return true;
                }
                return false;
            });
        }
        return queued;
    }

    private int queueAutoTake(ScreenHandler handler, SpecialCraftingType type, int groups) {
        List<IngredientPlan> plans = createIngredientPlans(type, Math.max(1, groups));
        if (plans.isEmpty()) {
            return 0;
        }

        LimitedSpeedExecutor executor = InvTasks.getClickExecutor();
        int queued = 0;
        for (IngredientPlan plan : plans) {
            int need = plan.targetCount() - countPlayer(handler, plan.predicate());
            if (need <= 0) {
                continue;
            }
            List<Integer> candidateSlots = new ArrayList<>();
            for (int i = 0; i < handler.slots.size(); i++) {
                Slot slot = handler.slots.get(i);
                if (slot.inventory instanceof PlayerInventory
                        || !plan.predicate().test(slot.getStack())) {
                    continue;
                }
                candidateSlots.add(i);
            }
            candidateSlots.sort((left, right) -> Integer.compare(
                    handler.getSlot(right).getStack().getCount(),
                    handler.getSlot(left).getStack().getCount()));
            for (int index : candidateSlots) {
                if (need <= 0) {
                    break;
                }
                Slot slot = handler.getSlot(index);
                need -= slot.getStack().getCount();
                queued++;
                executor.execute(() -> {
                    if (!isSameHandler(handler) || !handler.getCursorStack().isEmpty()) {
                        return false;
                    }
                    if (plan.predicate().test(handler.getSlot(index).getStack())) {
                        mc.interactionManager.clickSlot(handler.syncId, index, 0, SlotActionType.QUICK_MOVE, mc.player);
                        return true;
                    }
                    return false;
                });
            }
        }
        return queued;
    }

    private List<IngredientPlan> createIngredientPlans(SpecialCraftingType type, int groups) {
        int paper = groups;
        return switch (type) {
            case FIREWORK_ROCKET -> List.of(
                    new IngredientPlan(paper, stack -> stack.isOf(Items.PAPER)),
                    new IngredientPlan(groups * gunpowderPerRocket.get(), stack -> stack.isOf(Items.GUNPOWDER)));
            case MAP_EXTENDING -> List.of(
                    new IngredientPlan(1, stack -> stack.isOf(Items.FILLED_MAP)),
                    new IngredientPlan(groups * 8, stack -> stack.isOf(Items.PAPER)));
            case MAP_CLONING -> List.of(
                    new IngredientPlan(1, stack -> stack.isOf(Items.FILLED_MAP)),
                    new IngredientPlan(groups, stack -> stack.isOf(Items.MAP)));
            case BOOK_CLONING -> List.of(
                    new IngredientPlan(1, stack -> stack.isOf(Items.WRITTEN_BOOK)),
                    new IngredientPlan(groups, stack -> stack.isOf(Items.WRITABLE_BOOK)));
            case FIREWORK_STAR_FADE -> List.of(
                    new IngredientPlan(groups, stack -> stack.isOf(Items.FIREWORK_STAR)),
                    new IngredientPlan(groups, SpecialCraftingType::isDye));
            case BANNER_DUPLICATE -> List.of(new IngredientPlan(groups * 2, SpecialCraftingType::isBanner));
            case NETHERITE_UPGRADE -> List.of(
                    new IngredientPlan(1, this::isNetheriteUpgradeTemplate),
                    new IngredientPlan(groups, this::isNetheriteUpgradeBase),
                    new IngredientPlan(groups, stack -> stack.isOf(Items.NETHERITE_INGOT)));
            case MAP_LOCKING -> List.of(
                    new IngredientPlan(1, cartographyMapPredicate(SpecialCraftingType.MAP_LOCKING)),
                    new IngredientPlan(groups, stack -> stack.isOf(Items.GLASS_PANE)));
        };
    }

    private boolean supportsAutoMaterialHandling(SpecialCraftingType type) {
        return type.requiresManualPlacement() || type.isCartography();
    }

    private int countPlayer(ScreenHandler handler, Predicate<ItemStack> predicate) {
        int count = 0;
        for (Slot slot : handler.slots) {
            if (slot.inventory instanceof PlayerInventory && predicate.test(slot.getStack())) {
                count += slot.getStack().getCount();
            }
        }
        return count;
    }

    private void queueRelease(boolean queuedWork) {
        if (!queuedWork) {
            autoTaskRunning.set(false);
            return;
        }
        InvTasks.getClickExecutor().execute(() -> {
            autoTaskRunning.set(false);
            return true;
        });
    }

    private void queueRoundEnd() {
        InvTasks.getClickExecutor().execute(() -> {
            autoTaskRunning.set(false);
            submitTimer.mark();
            return false;
        });
    }

    private boolean isSameHandler(ScreenHandler handler) {
        return mc.player != null && mc.interactionManager != null && InvTasks.getCurrentHandler() == handler;
    }

    private BatchPlan planBatch(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, SpecialCraftingType type) {
        if (mc.world == null || craftingHandler.getWidth() * craftingHandler.getHeight() < minimumGridSlots(type)) {
            return null;
        }

        List<RecipeSlotPlan> plans = createRecipePlans(craftingHandler, type);
        if (plans.isEmpty()) {
            return null;
        }
        Map<String, List<RecipeSlotPlan>> groupedPlans = new LinkedHashMap<>();
        for (RecipeSlotPlan plan : plans) {
            groupedPlans
                    .computeIfAbsent(plan.group(), ignored -> new ArrayList<>())
                    .add(plan);
        }

        Map<String, Slot> sources = new LinkedHashMap<>();
        Map<String, Integer> availableCounts = new LinkedHashMap<>();
        int batchSize = Integer.MAX_VALUE;
        for (Map.Entry<String, List<RecipeSlotPlan>> entry : groupedPlans.entrySet()) {
            Predicate<ItemStack> predicate = entry.getValue().get(0).predicate();
            Slot source = findLargestMatchingSource(handler, craftingHandler, predicate);
            int stackLimit = findSmallestStackLimit(handler, craftingHandler, predicate);
            if (source == null || stackLimit < 1) {
                return null;
            }
            int available = countAvailable(handler, craftingHandler, predicate);
            sources.put(entry.getKey(), source);
            availableCounts.put(entry.getKey(), available);
            batchSize = Math.min(batchSize, stackLimit);
            if (!type.requiresFullBatch()) {
                batchSize = Math.min(batchSize, available / entry.getValue().size());
            }
        }
        if (batchSize < 1) {
            return null;
        }
        if (type.requiresFullBatch()) {
            for (Map.Entry<String, List<RecipeSlotPlan>> entry : groupedPlans.entrySet()) {
                if (availableCounts.get(entry.getKey()) < entry.getValue().size() * batchSize) {
                    return null;
                }
            }
        }

        List<ItemStack> inputStacks = new ArrayList<>();
        for (int i = 0; i < craftingHandler.getInputSlots().size(); i++) {
            inputStacks.add(ItemStack.EMPTY);
        }
        for (RecipeSlotPlan plan : plans) {
            int inputIndex = craftingHandler.getInputSlots().indexOf(handler.getSlot(plan.slotIndex()));
            if (inputIndex < 0) {
                return null;
            }
            inputStacks.set(inputIndex, sources.get(plan.group()).getStack().copyWithCount(1));
        }
        CraftingRecipeInput input =
                CraftingRecipeInput.create(craftingHandler.getWidth(), craftingHandler.getHeight(), inputStacks);
        ItemStack expectedOutput = type.craft(input, mc.world.getRegistryManager());
        if (expectedOutput.isEmpty()) {
            return null;
        }

        BatchPlan batchPlan = new BatchPlan(batchSize, List.copyOf(plans), expectedOutput);
        return dropCraft.get() || hasOutputCapacity(handler, craftingHandler, batchPlan, groupedPlans)
                ? batchPlan
                : null;
    }

    private int findSmallestStackLimit(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, Predicate<ItemStack> predicate) {
        int limit = Integer.MAX_VALUE;
        for (Slot slot : handler.slots) {
            if ((isMainInventorySlot(slot) || craftingHandler.getInputSlots().contains(slot))
                    && !slot.getStack().isEmpty()
                    && predicate.test(slot.getStack())) {
                limit = Math.min(limit, slot.getStack().getMaxCount());
            }
        }
        return limit == Integer.MAX_VALUE ? 0 : limit;
    }

    private int countAvailable(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, Predicate<ItemStack> predicate) {
        int count = 0;
        for (Slot slot : handler.slots) {
            if (isMainInventorySlot(slot) && predicate.test(slot.getStack())) {
                count += slot.getStack().getCount();
            }
        }
        for (Slot slot : craftingHandler.getInputSlots()) {
            if (predicate.test(slot.getStack())) {
                count += slot.getStack().getCount();
            }
        }
        return count;
    }

    private Slot findLargestMatchingSource(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, Predicate<ItemStack> predicate) {
        Slot best = null;
        for (Slot slot : handler.slots) {
            if (!(isMainInventorySlot(slot) || craftingHandler.getInputSlots().contains(slot))
                    || slot.getStack().isEmpty()
                    || !predicate.test(slot.getStack())) {
                continue;
            }
            if (best == null || slot.getStack().getCount() > best.getStack().getCount()) {
                best = slot;
            }
        }
        return best;
    }

    private boolean hasOutputCapacity(
            ScreenHandler handler,
            AbstractCraftingScreenHandler craftingHandler,
            BatchPlan plan,
            Map<String, List<RecipeSlotPlan>> groupedPlans) {
        int start = Integer.MAX_VALUE;
        int end = -1;
        for (int i = 0; i < handler.slots.size(); i++) {
            if (isMainInventorySlot(handler.getSlot(i))) {
                start = Math.min(start, i);
                end = Math.max(end, i + 1);
            }
        }
        if (end < 0) {
            return false;
        }

        List<ItemStack> simulated = new ArrayList<>();
        for (Slot slot : handler.slots) {
            simulated.add(slot.getStack().copy());
        }
        Map<Integer, RecipeSlotPlan> rolePlans = new LinkedHashMap<>();
        for (RecipeSlotPlan slotPlan : plan.slotPlans()) {
            rolePlans.put(slotPlan.slotIndex(), slotPlan);
        }
        for (Slot inputSlot : craftingHandler.getInputSlots()) {
            int slotIndex = handler.slots.indexOf(inputSlot);
            ItemStack stack = inputSlot.getStack();
            RecipeSlotPlan rolePlan = rolePlans.get(slotIndex);
            if (stack.isEmpty() || (rolePlan != null && rolePlan.predicate().test(stack))) {
                continue;
            }
            ItemStack returned = stack.copy();
            simulateInsertItem(handler, simulated, returned, start, end);
            if (!returned.isEmpty()) {
                return false;
            }
        }
        for (List<RecipeSlotPlan> group : groupedPlans.values()) {
            int alreadyInGrid = 0;
            for (RecipeSlotPlan rolePlan : group) {
                ItemStack stack = handler.getSlot(rolePlan.slotIndex()).getStack();
                if (!stack.isEmpty() && rolePlan.predicate().test(stack)) {
                    alreadyInGrid += Math.min(plan.batchSize(), stack.getCount());
                }
            }
            int requiredFromInventory = group.size() * plan.batchSize() - alreadyInGrid;
            if (!simulateConsume(handler, simulated, start, end, group.get(0).predicate(), requiredFromInventory)) {
                return false;
            }
        }
        for (int craft = 0; craft < plan.batchSize(); craft++) {
            ItemStack output = plan.expectedOutput().copy();
            simulateInsertItem(handler, simulated, output, start, end);
            if (!output.isEmpty()) {
                return false;
            }
        }
        return true;
    }

    private boolean simulateConsume(
            ScreenHandler handler,
            List<ItemStack> simulated,
            int start,
            int end,
            Predicate<ItemStack> predicate,
            int count) {
        int remaining = count;
        for (int i = start; i < end && remaining > 0; i++) {
            if (!isMainInventorySlot(handler.getSlot(i))) {
                continue;
            }
            ItemStack stack = simulated.get(i);
            if (stack.isEmpty() || !predicate.test(stack)) {
                continue;
            }
            int consumed = Math.min(stack.getCount(), remaining);
            stack.decrement(consumed);
            remaining -= consumed;
            if (stack.isEmpty()) {
                simulated.set(i, ItemStack.EMPTY);
            }
        }
        return remaining == 0;
    }

    private Slot findPlayerSource(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, Predicate<ItemStack> predicate) {
        Slot best = null;
        for (int i = 0; i < handler.slots.size(); i++) {
            Slot slot = handler.getSlot(i);
            if (!isMainInventorySlot(slot)
                    || craftingHandler.getInputSlots().contains(slot)
                    || slot.getStack().isEmpty()
                    || !predicate.test(slot.getStack())) {
                continue;
            }
            if (best == null || slot.getStack().getCount() > best.getStack().getCount()) {
                best = slot;
            }
        }
        return best;
    }

    private boolean returnCursorToInventory(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, int sourceIndex) {
        if (handler.getCursorStack().isEmpty()) {
            return true;
        }
        if (sourceIndex >= 0 && sourceIndex < handler.slots.size()) {
            ItemStack sourceStack = handler.getSlot(sourceIndex).getStack();
            if (sourceStack.isEmpty() || ItemStack.areItemsAndComponentsEqual(sourceStack, handler.getCursorStack())) {
                mc.interactionManager.clickSlot(handler.syncId, sourceIndex, 0, SlotActionType.PICKUP, mc.player);
            }
        }
        if (handler.getCursorStack().isEmpty()) {
            return true;
        }
        for (int i = 0; i < handler.slots.size(); i++) {
            Slot slot = handler.getSlot(i);
            if (isMainInventorySlot(slot)
                    && !craftingHandler.getInputSlots().contains(slot)
                    && slot.getStack().isEmpty()
                    && slot.canInsert(handler.getCursorStack())) {
                mc.interactionManager.clickSlot(handler.syncId, i, 0, SlotActionType.PICKUP, mc.player);
                break;
            }
        }
        return handler.getCursorStack().isEmpty();
    }

    private void resetBatchSession(ScreenHandler handler) {
        if (batchSessionHandler != handler) {
            batchSessionHandler = handler;
            batchesDone = 0;
            gridDirty = false;
        }
    }

    /** Main inventory and hotbar only; armor and offhand slots never hold materials or output. */
    private static boolean isMainInventorySlot(Slot slot) {
        return slot.inventory instanceof PlayerInventory && slot.getIndex() < PlayerInventory.MAIN_SIZE;
    }

    private boolean isCraftingGridEmpty(AbstractCraftingScreenHandler craftingHandler) {
        return craftingHandler.getInputSlots().stream()
                .allMatch(slot -> slot.getStack().isEmpty());
    }

    private static Slot findPlayerSource(ScreenHandler handler, Predicate<ItemStack> predicate) {
        if (handler == null) {
            return null;
        }
        Slot best = null;
        for (int i = 0; i < handler.slots.size(); i++) {
            Slot slot = handler.slots.get(i);
            if (slot.inventory instanceof PlayerInventory
                    && !slot.getStack().isEmpty()
                    && predicate.test(slot.getStack())
                    && (best == null
                            || slot.getStack().getCount() > best.getStack().getCount())) {
                best = slot;
            }
        }
        return best;
    }

    /**
     * Applies locally, without sending packets, what the server does for one shift-click (or ctrl-drop) on the output
     * of a filled batch: vanilla repeats quickMove until the inputs run out, so it crafts N times, inserting each
     * output with insertItem(stack, inventoryStart, inventoryEnd, fromLast = true) and consuming one item per input
     * slot per craft. The client alone would only simulate the first craft. On success the input slots and the output
     * slot are empty, so the following clickSlot sends the click without moving anything locally. Returns false and
     * changes nothing when the result cannot be predicted (recipe remainders, or the outputs do not fit).
     */
    private boolean simulateServerCraft(
            ScreenHandler handler, AbstractCraftingScreenHandler craftingHandler, BatchPlan plan, boolean drop) {
        CraftingRecipeInput input = CraftingRecipeInput.create(
                craftingHandler.getWidth(),
                craftingHandler.getHeight(),
                craftingHandler.getInputSlots().stream()
                        .map(slot -> slot.getStack()
                                .copyWithCount(Math.min(1, slot.getStack().getCount())))
                        .toList());
        if (CraftingRecipe.collectRecipeRemainders(input).stream().anyMatch(stack -> !stack.isEmpty())) {
            return false;
        }
        int start = Integer.MAX_VALUE;
        int end = -1;
        for (int i = 0; i < handler.slots.size(); i++) {
            if (isMainInventorySlot(handler.getSlot(i))) {
                start = Math.min(start, i);
                end = Math.max(end, i + 1);
            }
        }
        if (end < 0) {
            return false;
        }

        List<ItemStack> simulated = new ArrayList<>();
        for (Slot slot : handler.slots) {
            simulated.add(slot.getStack().copy());
        }
        if (!drop) {
            for (int craft = 0; craft < plan.batchSize(); craft++) {
                ItemStack output = plan.expectedOutput().copy();
                simulateInsertItem(handler, simulated, output, start, end);
                if (!output.isEmpty()) {
                    return false;
                }
            }
        }
        for (RecipeSlotPlan slotPlan : plan.slotPlans()) {
            simulated.set(slotPlan.slotIndex(), ItemStack.EMPTY);
        }
        for (int i = start; i < end; i++) {
            Slot slot = handler.getSlot(i);
            if (!ItemStack.areEqual(slot.getStack(), simulated.get(i))) {
                slot.setStack(simulated.get(i));
            }
        }
        for (RecipeSlotPlan slotPlan : plan.slotPlans()) {
            handler.getSlot(slotPlan.slotIndex()).setStack(ItemStack.EMPTY);
        }
        craftingHandler.getOutputSlot().setStack(ItemStack.EMPTY);
        return true;
    }

    /** Copy of ScreenHandler.insertItem(stack, start, end, fromLast = true) working on simulated stacks. */
    private static void simulateInsertItem(
            ScreenHandler handler, List<ItemStack> simulated, ItemStack stack, int start, int end) {
        if (stack.isStackable()) {
            for (int i = end - 1; i >= start && !stack.isEmpty(); i--) {
                ItemStack existing = simulated.get(i);
                if (existing.isEmpty() || !ItemStack.areItemsAndComponentsEqual(stack, existing)) {
                    continue;
                }
                int max = handler.getSlot(i).getMaxItemCount(existing);
                int total = existing.getCount() + stack.getCount();
                if (total <= max) {
                    stack.setCount(0);
                    existing.setCount(total);
                } else if (existing.getCount() < max) {
                    stack.decrement(max - existing.getCount());
                    existing.setCount(max);
                }
            }
        }
        if (!stack.isEmpty()) {
            for (int i = end - 1; i >= start; i--) {
                Slot slot = handler.getSlot(i);
                if (simulated.get(i).isEmpty() && slot.canInsert(stack)) {
                    simulated.set(i, stack.split(Math.min(stack.getCount(), slot.getMaxItemCount(stack))));
                    break;
                }
            }
        }
    }

    private final class BatchRun {
        boolean active = true;
    }

    private record BatchPlan(int batchSize, List<RecipeSlotPlan> slotPlans, ItemStack expectedOutput) {}

    private record RecipeSlotPlan(String group, int slotIndex, Predicate<ItemStack> predicate) {}

    private record RecipeRole(String group, int count, Predicate<ItemStack> predicate) {}

    private record IngredientPlan(int targetCount, Predicate<ItemStack> predicate) {}
}
