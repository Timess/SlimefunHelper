package me.matl114.hooks.interfaces.xaeroworldmap;

import java.util.List;
import java.util.function.BiConsumer;
import me.matl114.hacks.utils.config.StringFormat;
import net.minecraft.registry.RegistryKey;
import net.minecraft.util.math.BlockPos;
import net.minecraft.world.World;

public class MapClickContext {
    public StringFormat formatter;
    public BiConsumer<RegistryKey<World>, BlockPos> function;

    public MapClickContext(String format, BiConsumer<RegistryKey<World>, BlockPos> function) {
        this.formatter = new StringFormat(List.of("pos", "x", "y", "z"), format);
        this.function = function;
    }
}
