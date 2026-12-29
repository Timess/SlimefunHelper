package me.matl114.hooks.impl.xaeroworldmap;

import me.matl114.hooks.interfaces.xaeroworldmap.MapRegion;
import me.matl114.hooks.interfaces.xaeroworldmap.MapRegionClickContext;
import net.minecraft.client.gui.screen.Screen;
import net.minecraft.registry.RegistryKey;
import net.minecraft.world.World;
import xaero.map.gui.IRightClickableElement;
import xaero.map.gui.dropdown.rightclick.RightClickOption;

public class RightClickRegionOption extends RightClickOption {
    private final MapRegionClickContext context;
    private final RegistryKey<World> world;
    private final MapRegion region;

    public RightClickRegionOption(
            MapRegionClickContext context,
            RegistryKey<World> world,
            MapRegion region,
            int index,
            IRightClickableElement target) {
        super(
                context.formatter.format(
                        "%d %d".formatted(region.minX(), region.minZ()),
                        "%d %d".formatted(region.maxX(), region.maxZ()),
                        String.valueOf(region.chunksX()),
                        String.valueOf(region.chunksZ())),
                index,
                target);
        this.context = context;
        this.world = world;
        this.region = region;
    }

    @Override
    public void onAction(Screen screen) {
        context.function.accept(world, region);
    }
}
