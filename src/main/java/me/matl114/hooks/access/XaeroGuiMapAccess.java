package me.matl114.hooks.access;

import me.matl114.hooks.interfaces.xaeroworldmap.MapRegion;
import net.minecraft.registry.RegistryKey;
import net.minecraft.world.World;
import org.jetbrains.annotations.Nullable;

public interface XaeroGuiMapAccess {

    public RegistryKey<World> getRightClickDim();

    public int getRightClickX();

    public int getRightClickY();

    public int getRightClickZ();

    /** The chunks selected by dragging with the right button, one chunk for a plain click; null without selection. */
    @Nullable
    public MapRegion getSelectedRegion();
}
