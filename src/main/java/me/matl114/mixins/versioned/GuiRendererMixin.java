package me.matl114.mixins.versioned;

import java.util.Comparator;
import me.matl114.versioned.accessors.GuiRendererAccess;
import net.minecraft.client.gui.render.GuiRenderer;
import net.minecraft.client.gui.render.state.GuiRenderState;
import net.minecraft.client.gui.render.state.SimpleGuiElementRenderState;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Mutable;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.Unique;

@Mixin(GuiRenderer.class)
public abstract class GuiRendererMixin implements GuiRendererAccess {
    @Shadow
    @Final
    private static Comparator<SimpleGuiElementRenderState> SIMPLE_ELEMENT_COMPARATOR;

    @Shadow
    @Final
    @Mutable
    GuiRenderState state;

    @Shadow
    private int frame;

    @Shadow
    private void clearOversizedItems() {}

    @Shadow
    private void prepareItemElements() {}

    @Shadow
    private void prepareTextElements() {}

    @Unique
    @Override
    public int getFrame() {
        return this.frame;
    }

    // only adds methods, the vanilla render flow is not modified
    @Unique
    @Override
    public void prepareDetachedState(GuiRenderState detached, int frame) {
        if (this.frame != frame) {
            this.frame = frame;
            clearOversizedItems();
        }
        this.state = detached;
        prepareItemElements();
        prepareTextElements();
        detached.sortSimpleElements(SIMPLE_ELEMENT_COMPARATOR);
    }
}
