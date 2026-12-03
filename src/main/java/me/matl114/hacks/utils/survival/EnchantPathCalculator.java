package me.matl114.hacks.utils.survival;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import net.minecraft.component.DataComponentTypes;
import net.minecraft.component.type.ItemEnchantmentsComponent;
import net.minecraft.enchantment.Enchantment;
import net.minecraft.enchantment.EnchantmentHelper;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.registry.entry.RegistryEntry;
import org.jetbrains.annotations.Nullable;

/** Calculates anvil merge trees without accessing the client. */
public final class EnchantPathCalculator {
    /** Anvil operations at or above this cost are unavailable outside creative mode. */
    public static final int TOO_EXPENSIVE = 40;
    /** Maximum number of enchanted books considered in one search. */
    public static final int MAX_BOOKS = 10;

    /** Cost objective used to compare merge paths. */
    public enum CostMetric {
        /** Uses the sum of anvil level costs. */
        LEVELS,
        /** Uses XP points spent when each step starts at level zero. */
        EXPERIENCE;

        /** Returns this metric's weight for an anvil level cost. */
        public long weight(int levelCost) {
            return this == LEVELS ? levelCost : experienceForLevels(levelCost);
        }
    }

    /** Returns the XP required to gain the given number of levels from level zero. */
    public static long experienceForLevels(int levels) {
        if (levels <= 0) {
            return 0;
        }
        long experience = 0;
        for (int level = 0; level < levels; level++) {
            experience += experienceToNextLevel(level);
        }
        return experience;
    }

    /** Returns vanilla XP to the next level (PlayerEntity#getNextLevelExperience). */
    public static int experienceToNextLevel(int level) {
        return level >= 30 ? 112 + (level - 30) * 9 : level >= 15 ? 37 + (level - 15) * 5 : 7 + level * 2;
    }

    private EnchantPathCalculator() {}

    /** A leaf or anvil merge in a calculated path. */
    public sealed interface Node permits Leaf, Merge {
        /** Returns the stack represented by this node. */
        ItemStack stack();

        /** Returns the number of merges from this node to its deepest leaf. */
        int depth();

        /** Returns the number of input leaves represented by this node. */
        int leafCount();
    }

    /** A copied input stack in a merge tree. */
    public record Leaf(ItemStack stack) implements Node {
        /** Returns zero for a leaf. */
        @Override
        public int depth() {
            return 0;
        }

        /** Returns one for a leaf. */
        @Override
        public int leafCount() {
            return 1;
        }
    }

    /** An anvil merge and its resulting stack. */
    public record Merge(Node left, Node right, ItemStack stack, int cost) implements Node {
        /** Returns the deepest child depth plus one. */
        @Override
        public int depth() {
            return 1 + Math.max(left.depth(), right.depth());
        }

        /** Returns the sum of the child leaf counts. */
        @Override
        public int leafCount() {
            return left.leafCount() + right.leafCount();
        }
    }

    /** The output stack and level cost of one simulated anvil operation. */
    public record AnvilResult(ItemStack output, int cost) {}

    /**
     * The optimal tree, level total, selected weight, highest single-step cost, and unreachable enchantments.
     * @param root the calculated merge tree
     * @param totalCost the sum of merge level costs
     * @param totalWeight the total weight for {@code metric}
     * @param metric the cost metric used to select the tree
     * @param maxStepCost the highest single merge level cost
     * @param unreachable enchantments that cannot be applied
     */
    public record Result(
            Node root,
            long totalCost,
            long totalWeight,
            CostMetric metric,
            int maxStepCost,
            List<RegistryEntry<Enchantment>> unreachable) {}

    /** Missing enchantments and the result of planning with available books. */
    public record BookPlan(
            @Nullable Result result,
            List<RegistryEntry<Enchantment>> uncovered,
            List<RegistryEntry<Enchantment>> unreachable) {
        /** Returns whether every missing enchantment is covered by a chosen book. */
        public boolean complete() {
            return uncovered.isEmpty();
        }
    }

    /** Simulates vanilla's enchantment-combination branch for an anvil operation. */
    public static @Nullable AnvilResult simulate(ItemStack first, ItemStack second, boolean creative) {
        if (first == null
                || second == null
                || first.isEmpty()
                || second.isEmpty()
                || !EnchantmentHelper.canHaveEnchantments(first)
                || !second.isOf(Items.ENCHANTED_BOOK)
                || !second.contains(DataComponentTypes.STORED_ENCHANTMENTS)) {
            return null;
        }

        ItemEnchantmentsComponent.Builder builder =
                new ItemEnchantmentsComponent.Builder(EnchantmentHelper.getEnchantments(first));
        ItemEnchantmentsComponent incomingEnchantments =
                second.getOrDefault(DataComponentTypes.STORED_ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        long operationCost = 0;
        long priorWorkCost = (long) repairCost(first) + repairCost(second);
        boolean applied = false;
        boolean rejected = false;

        for (var entry : incomingEnchantments.getEnchantmentEntries()) {
            RegistryEntry<Enchantment> enchantment = entry.getKey();
            int existingLevel = builder.getLevel(enchantment);
            int resultLevel = entry.getIntValue();
            resultLevel = existingLevel == resultLevel ? resultLevel + 1 : Math.max(resultLevel, existingLevel);
            boolean acceptable =
                    enchantment.value().isAcceptableItem(first) || creative || first.isOf(Items.ENCHANTED_BOOK);

            for (RegistryEntry<Enchantment> existing : builder.getEnchantments()) {
                if (!existing.equals(enchantment) && !Enchantment.canBeCombined(enchantment, existing)) {
                    acceptable = false;
                    operationCost++;
                }
            }

            if (acceptable) {
                applied = true;
                resultLevel = Math.min(resultLevel, enchantment.value().getMaxLevel());
                builder.set(enchantment, resultLevel);
                int enchantmentCost = Math.max(1, enchantment.value().getAnvilCost() / 2);
                operationCost += (long) enchantmentCost * resultLevel;
            } else {
                rejected = true;
            }
        }

        if ((rejected && !applied) || operationCost <= 0) {
            return null;
        }

        int cost = (int) Math.min(Math.max(0L, priorWorkCost + operationCost), Integer.MAX_VALUE);
        ItemStack output = first.copy();
        output.setCount(1);
        EnchantmentHelper.set(output, builder.build());
        output.set(DataComponentTypes.REPAIR_COST, nextRepairCost(first, second));
        return new AnvilResult(output, cost);
    }

    /** Calculates the optimal path from a blank tool to the template enchantments. */
    public static @Nullable Result fromBlank(ItemStack template, boolean creative) {
        return fromBlank(template, creative, CostMetric.LEVELS);
    }

    /** Calculates the optimal path from a blank tool using the selected cost metric. */
    public static @Nullable Result fromBlank(ItemStack template, boolean creative, CostMetric metric) {
        if (template == null || template.isEmpty()) {
            return null;
        }
        ItemEnchantmentsComponent enchantments =
                template.getOrDefault(DataComponentTypes.ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        if (enchantments.isEmpty()) {
            return new Result(new Leaf(new ItemStack(template.getItem())), 0, 0, metric, 0, List.of());
        }

        ItemStack tool = new ItemStack(template.getItem());
        List<ItemStack> books = new ArrayList<>();
        for (var entry : enchantments.getEnchantmentEntries()) {
            books.add(book(entry.getKey(), entry.getIntValue()));
        }
        return solve(tool, books, List.of(), creative, metric);
    }

    /** Calculates the optimal path from a current tool to the template enchantments. */
    public static @Nullable Result fromCurrent(ItemStack current, ItemStack template, boolean creative) {
        return fromCurrent(current, template, creative, CostMetric.LEVELS);
    }

    /** Calculates the optimal path from a current tool using the selected cost metric. */
    public static @Nullable Result fromCurrent(
            ItemStack current, ItemStack template, boolean creative, CostMetric metric) {
        if (current == null || template == null || current.isEmpty() || template.isEmpty()) {
            return null;
        }

        ItemStack tool = current.copy();
        tool.setCount(1);
        List<ItemStack> books = new ArrayList<>();
        Classification classification = classifyMissing(tool, template, creative);
        for (MissingEnchantment missing : classification.missing()) {
            books.add(book(missing.enchantment(), missing.targetLevel()));
        }

        if (books.isEmpty()) {
            return new Result(new Leaf(tool), 0, 0, metric, 0, classification.unreachable());
        }
        return solve(tool, books, classification.unreachable(), creative, metric);
    }

    /** Returns the missing template enchantments in template order. */
    public static List<RegistryEntry<Enchantment>> missingEnchantments(
            ItemStack tool, ItemStack template, boolean creative) {
        if (tool == null || template == null || tool.isEmpty() || template.isEmpty()) {
            return List.copyOf(List.of());
        }
        ItemStack toolCopy = tool.copy();
        toolCopy.setCount(1);
        List<RegistryEntry<Enchantment>> missing = new ArrayList<>();
        for (MissingEnchantment enchantment :
                classifyMissing(toolCopy, template, creative).missing()) {
            missing.add(enchantment.enchantment());
        }
        return List.copyOf(missing);
    }

    /** Returns the minimum book level that covers a target enchantment level. */
    public static int requiredBookLevel(RegistryEntry<Enchantment> enchantment, int targetLevel) {
        return Math.max(enchantment.value().getMaxLevel(), targetLevel);
    }

    /** Returns whether a single enchanted book covers only missing enchantments at their required levels. */
    public static boolean isUsableBook(ItemStack book, ItemStack tool, ItemStack template, boolean creative) {
        if (book == null
                || !book.isOf(Items.ENCHANTED_BOOK)
                || book.getCount() != 1
                || tool == null
                || template == null) {
            return false;
        }
        ItemEnchantmentsComponent storedEnchantments =
                book.getOrDefault(DataComponentTypes.STORED_ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        if (storedEnchantments.isEmpty()) {
            return false;
        }

        ItemStack toolCopy = tool.copy();
        if (!toolCopy.isEmpty()) {
            toolCopy.setCount(1);
        }
        List<MissingEnchantment> missing =
                classifyMissing(toolCopy, template, creative).missing();
        for (var stored : storedEnchantments.getEnchantmentEntries()) {
            boolean coversMissing = false;
            for (MissingEnchantment target : missing) {
                if (target.enchantment().equals(stored.getKey())
                        && stored.getIntValue() >= requiredBookLevel(target.enchantment(), target.targetLevel())) {
                    coversMissing = true;
                    break;
                }
            }
            if (!coversMissing) {
                return false;
            }
        }
        return true;
    }

    /** Plans a complete set of disjoint book coverage and its lowest-cost merge tree. */
    public static BookPlan planWithBooks(
            ItemStack toolInput, List<ItemStack> books, ItemStack template, boolean creative, CostMetric metric) {
        ItemStack tool = toolInput.copy();
        tool.setCount(1);
        Classification classification = classifyMissing(tool, template, creative);
        List<MissingEnchantment> missing = classification.missing();
        List<RegistryEntry<Enchantment>> unreachable = List.copyOf(classification.unreachable());
        if (missing.isEmpty()) {
            return new BookPlan(
                    new Result(new Leaf(tool), 0, 0, metric, 0, unreachable), List.copyOf(List.of()), unreachable);
        }

        List<UsableBook> usable = new ArrayList<>();
        for (int index = 0; index < books.size(); index++) {
            ItemStack candidate = books.get(index);
            if (!isUsableBook(candidate, tool, template, creative)) {
                continue;
            }
            ItemStack copy = candidate.copy();
            ItemEnchantmentsComponent storedEnchantments =
                    copy.getOrDefault(DataComponentTypes.STORED_ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
            int coverageCount = 0;
            for (var stored : storedEnchantments.getEnchantmentEntries()) {
                for (MissingEnchantment target : missing) {
                    if (target.enchantment().equals(stored.getKey())) {
                        coverageCount++;
                        break;
                    }
                }
            }
            usable.add(new UsableBook(copy, index, coverageCount));
        }
        usable.sort(Comparator.comparingInt(UsableBook::coverageCount)
                .reversed()
                .thenComparingInt(book -> repairCost(book.stack()))
                .thenComparingInt(UsableBook::originalIndex));

        Set<RegistryEntry<Enchantment>> covered = new HashSet<>();
        List<ItemStack> chosen = new ArrayList<>();
        for (UsableBook book : usable) {
            ItemEnchantmentsComponent storedEnchantments = book.stack()
                    .getOrDefault(DataComponentTypes.STORED_ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
            boolean overlaps = false;
            for (var stored : storedEnchantments.getEnchantmentEntries()) {
                if (covered.contains(stored.getKey())) {
                    overlaps = true;
                    break;
                }
            }
            if (overlaps) {
                continue;
            }
            chosen.add(book.stack());
            for (var stored : storedEnchantments.getEnchantmentEntries()) {
                covered.add(stored.getKey());
            }
        }

        List<RegistryEntry<Enchantment>> uncovered = new ArrayList<>();
        for (MissingEnchantment target : missing) {
            if (!covered.contains(target.enchantment())) {
                uncovered.add(target.enchantment());
            }
        }
        if (!uncovered.isEmpty()) {
            return new BookPlan(null, List.copyOf(uncovered), unreachable);
        }
        Result result = solve(tool, chosen, unreachable, creative, metric);
        return new BookPlan(result, List.copyOf(List.of()), unreachable);
    }

    /** Returns the next merge to execute, preferring merges in the right subtree. */
    public static @Nullable Merge nextStep(Node root) {
        if (!(root instanceof Merge merge)) {
            return null;
        }
        if (merge.right() instanceof Merge) {
            return nextStep(merge.right());
        }
        if (merge.left() instanceof Merge) {
            return nextStep(merge.left());
        }
        return merge;
    }

    private static Classification classifyMissing(ItemStack tool, ItemStack template, boolean creative) {
        ItemEnchantmentsComponent templateEnchantments =
                template.getOrDefault(DataComponentTypes.ENCHANTMENTS, ItemEnchantmentsComponent.DEFAULT);
        ItemEnchantmentsComponent.Builder currentEnchantments =
                new ItemEnchantmentsComponent.Builder(EnchantmentHelper.getEnchantments(tool));
        List<MissingEnchantment> missing = new ArrayList<>();
        List<RegistryEntry<Enchantment>> unreachable = new ArrayList<>();

        for (var entry : templateEnchantments.getEnchantmentEntries()) {
            RegistryEntry<Enchantment> enchantment = entry.getKey();
            int targetLevel = entry.getIntValue();
            if (currentEnchantments.getLevel(enchantment) >= targetLevel) {
                continue;
            }

            boolean canApply = creative || enchantment.value().isAcceptableItem(tool);
            for (RegistryEntry<Enchantment> existing : currentEnchantments.getEnchantments()) {
                if (!existing.equals(enchantment) && !Enchantment.canBeCombined(enchantment, existing)) {
                    canApply = false;
                    break;
                }
            }
            if (canApply) {
                missing.add(new MissingEnchantment(enchantment, targetLevel));
            } else {
                unreachable.add(enchantment);
            }
        }
        return new Classification(List.copyOf(missing), List.copyOf(unreachable));
    }

    private static @Nullable Result solve(
            ItemStack tool,
            List<ItemStack> books,
            List<RegistryEntry<Enchantment>> unreachable,
            boolean creative,
            CostMetric metric) {
        if (books.size() > MAX_BOOKS) {
            return null;
        }

        List<ItemStack> items = new ArrayList<>(books.size() + 1);
        items.add(tool);
        items.addAll(books);
        int fullMask = (1 << items.size()) - 1;
        List<List<Entry>> table = buildTable(items, creative, metric);
        List<Entry> complete = table.get(fullMask);
        if (complete.isEmpty()) {
            return null;
        }
        Entry best = complete.get(0);
        for (int index = 1; index < complete.size(); index++) {
            Entry candidate = complete.get(index);
            if (candidate.weight() < best.weight()
                    || (candidate.weight() == best.weight()
                            && (candidate.repairCost() < best.repairCost()
                                    || (candidate.repairCost() == best.repairCost()
                                            && candidate.levels() < best.levels())))) {
                best = candidate;
            }
        }
        return new Result(
                best.node(), best.levels(), best.weight(), metric, maxStepCost(best.node()), List.copyOf(unreachable));
    }

    private static List<List<Entry>> buildTable(List<ItemStack> items, boolean creative, CostMetric metric) {
        int fullMask = (1 << items.size()) - 1;
        List<List<Entry>> table = new ArrayList<>(fullMask + 1);
        for (int mask = 0; mask <= fullMask; mask++) {
            table.add(new ArrayList<>());
        }
        for (int index = 0; index < items.size(); index++) {
            ItemStack item = items.get(index);
            table.get(1 << index).add(new Entry(new Leaf(item.copy()), 0, 0, repairCost(item)));
        }

        for (int size = 2; size <= items.size(); size++) {
            for (int mask = 1; mask <= fullMask; mask++) {
                if (Integer.bitCount(mask) != size) {
                    continue;
                }
                List<Entry> candidates = table.get(mask);
                for (int leftMask = (mask - 1) & mask; leftMask != 0; leftMask = (leftMask - 1) & mask) {
                    if ((mask & 1) != 0 && (leftMask & 1) == 0) {
                        continue;
                    }
                    int rightMask = mask ^ leftMask;
                    for (Entry left : table.get(leftMask)) {
                        for (Entry right : table.get(rightMask)) {
                            AnvilResult merge =
                                    simulate(left.node().stack(), right.node().stack(), creative);
                            if (merge == null || (!creative && merge.cost() >= TOO_EXPENSIVE)) {
                                continue;
                            }
                            Entry candidate = new Entry(
                                    new Merge(left.node(), right.node(), merge.output(), merge.cost()),
                                    left.weight() + right.weight() + metric.weight(merge.cost()),
                                    left.levels() + right.levels() + merge.cost(),
                                    repairCost(merge.output()));
                            addPareto(candidates, candidate);
                        }
                    }
                }
            }
        }
        return table;
    }

    private static void addPareto(List<Entry> entries, Entry candidate) {
        for (Entry entry : entries) {
            if (entry.repairCost() <= candidate.repairCost() && entry.weight() <= candidate.weight()) {
                if (entry.repairCost() < candidate.repairCost()
                        || entry.weight() < candidate.weight()
                        || entry.levels() <= candidate.levels()) {
                    return;
                }
            }
        }
        entries.removeIf(entry -> candidate.repairCost() <= entry.repairCost() && candidate.weight() <= entry.weight());
        entries.add(candidate);
    }

    private static ItemStack book(RegistryEntry<Enchantment> enchantment, int level) {
        ItemStack book = new ItemStack(Items.ENCHANTED_BOOK);
        ItemEnchantmentsComponent.Builder builder =
                new ItemEnchantmentsComponent.Builder(ItemEnchantmentsComponent.DEFAULT);
        builder.set(enchantment, level);
        book.set(DataComponentTypes.STORED_ENCHANTMENTS, builder.build());
        return book;
    }

    private static int repairCost(ItemStack stack) {
        return stack.getOrDefault(DataComponentTypes.REPAIR_COST, 0);
    }

    private static int nextRepairCost(ItemStack first, ItemStack second) {
        long priorWork = Math.max(repairCost(first), repairCost(second));
        return (int) Math.min(priorWork * 2L + 1L, Integer.MAX_VALUE);
    }

    private static int maxStepCost(Node node) {
        if (node instanceof Merge merge) {
            return Math.max(merge.cost(), Math.max(maxStepCost(merge.left()), maxStepCost(merge.right())));
        }
        return 0;
    }

    private record MissingEnchantment(RegistryEntry<Enchantment> enchantment, int targetLevel) {}

    private record UsableBook(ItemStack stack, int originalIndex, int coverageCount) {}

    private record Classification(List<MissingEnchantment> missing, List<RegistryEntry<Enchantment>> unreachable) {}

    private record Entry(Node node, long weight, long levels, int repairCost) {}
}
