package me.matl114.hacks.utils.world;

import java.util.function.BiConsumer;
import net.minecraft.block.BlockState;
import net.minecraft.util.math.BlockPos;

public record BlockScanner(BlockPredicate blockPredicate, BiConsumer<BlockPos, BlockState> stateCallback) {}
