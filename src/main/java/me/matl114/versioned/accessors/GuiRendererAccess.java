package me.matl114.versioned.accessors;

import net.minecraft.client.gui.render.GuiRenderer;
import net.minecraft.client.gui.render.state.GuiRenderState;

public interface GuiRendererAccess {
    /**
     * Runs the vanilla preparation (item atlas, gui light, glyphs, sorting) on a state which does not belong to the
     * screen. Afterwards every item and text of the state is available as a simple element of its own layer.
     *
     * <p>Only call this on a renderer owned by the mod, never on the one of the screen. The caller is responsible for
     * saving and restoring the RenderSystem state.
     *
     * @param frame id of the current frame, animated items are rendered again when it changes
     */
    public void prepareDetachedState(GuiRenderState detached, int frame);

    public int getFrame();

    public static GuiRendererAccess of(GuiRenderer renderer) {
        return (GuiRendererAccess) renderer;
    }
}
