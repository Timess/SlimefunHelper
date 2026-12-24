package me.matl114.versioned.impl;

import com.mojang.blaze3d.buffers.GpuBuffer;
import com.mojang.blaze3d.buffers.GpuBufferSlice;
import com.mojang.blaze3d.pipeline.RenderPipeline;
import com.mojang.blaze3d.systems.ProjectionType;
import com.mojang.blaze3d.systems.RenderPass;
import com.mojang.blaze3d.systems.RenderSystem;
import com.mojang.blaze3d.textures.AddressMode;
import com.mojang.blaze3d.textures.FilterMode;
import com.mojang.blaze3d.textures.GpuTextureView;
import java.util.List;
import java.util.OptionalDouble;
import java.util.OptionalInt;
import me.matl114.versioned.accessors.GuiRendererAccess;
import me.matl114.versioned.api.VDrawContext3d;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gl.Framebuffer;
import net.minecraft.client.gl.GpuSampler;
import net.minecraft.client.gl.RenderPipelines;
import net.minecraft.client.gui.DrawContext;
import net.minecraft.client.gui.render.GuiRenderer;
import net.minecraft.client.gui.render.state.GuiRenderState;
import net.minecraft.client.gui.render.state.SimpleGuiElementRenderState;
import net.minecraft.client.render.BufferBuilder;
import net.minecraft.client.render.BuiltBuffer;
import net.minecraft.client.render.Tessellator;
import net.minecraft.client.render.fog.FogRenderer;
import net.minecraft.client.texture.TextureSetup;
import net.minecraft.client.util.math.MatrixStack;
import org.jetbrains.annotations.Nullable;
import org.joml.Matrix4f;
import org.joml.Vector3f;
import org.joml.Vector4f;

/**
 * Draws GUI elements on a world-facing plane.
 *
 * <p>GUI drawing is element driven: a DrawContext only records states, and GuiRenderer turns them into quads. This class
 * lets a separate GuiRenderer prepare the recorded states, so layering, item lighting and glyphs are the same as on the
 * screen while the renderer and item atlas of the screen stay untouched, and only replaces the final draw: the model view matrix is the world matrix instead of the screen one.
 *
 * <p>Limitations: SpecialGuiElementRenderState is ignored, and scissor areas only discard elements that are completely
 * outside, since a screen space scissor can not describe a rectangle on a rotated plane.
 */
public final class DrawContext3d_v1_21_11 extends DrawContext implements VDrawContext3d {
    private static @Nullable GuiRenderer planeRenderer;

    private final Matrix4f planeMatrix;

    private @Nullable RenderPipeline batchPipeline;
    private @Nullable TextureSetup batchTextures;
    private @Nullable BufferBuilder batchBuffer;

    public DrawContext3d_v1_21_11(MatrixStack matrices) {
        super(MinecraftClient.getInstance(), new GuiRenderState(), 0, 0);
        // Tooltips are positioned against the window size, so the plane origin is recorded at the window center
        float centerX = MinecraftClient.getInstance().getWindow().getScaledWidth() / 2.0F;
        float centerY = MinecraftClient.getInstance().getWindow().getScaledHeight() / 2.0F;
        getMatrices().translate(centerX, centerY);
        this.planeMatrix = new Matrix4f(matrices.peek().getPositionMatrix()).translate(-centerX, -centerY, 0.0F);
    }

    @Override
    public DrawContext cast() {
        return this;
    }

    @Override
    public void render() {
        MinecraftClient client = MinecraftClient.getInstance();
        drawDeferredElements();
        // Item preparation shares the queue and the buffers of the world, so submit pending world draws first
        client.gameRenderer.getEntityRenderDispatcher().render();
        Render_v1_21_11.getVCP().draw();

        GpuBufferSlice fog = RenderSystem.getShaderFog();
        RenderSystem.setShaderFog(client.gameRenderer.fogRenderer.getFogBuffer(FogRenderer.FogType.NONE));
        try {
            prepareElements(client);
            drawElements(client);
        } finally {
            RenderSystem.setShaderFog(fog);
            this.state.clear();
        }
    }

    /** Items are rendered to the GUI item atlas here, which needs a screen-like RenderSystem state. */
    private void prepareElements(MinecraftClient client) {
        GpuBufferSlice projection = RenderSystem.getProjectionMatrixBuffer();
        ProjectionType projectionType = RenderSystem.getProjectionType();
        GpuBufferSlice lights = RenderSystem.getShaderLights();
        GpuTextureView colorOverride = RenderSystem.outputColorTextureOverride;
        GpuTextureView depthOverride = RenderSystem.outputDepthTextureOverride;
        RenderSystem.getModelViewStack().pushMatrix().identity();
        try {
            int frame = GuiRendererAccess.of(client.gameRenderer.guiRenderer).getFrame();
            GuiRendererAccess.of(getPlaneRenderer(client)).prepareDetachedState(this.state, frame);
        } finally {
            RenderSystem.getModelViewStack().popMatrix();
            RenderSystem.outputColorTextureOverride = colorOverride;
            RenderSystem.outputDepthTextureOverride = depthOverride;
            RenderSystem.setShaderLights(lights);
            RenderSystem.setProjectionMatrix(projection, projectionType);
        }
    }

    private static GuiRenderer getPlaneRenderer(MinecraftClient client) {
        if (planeRenderer == null) {
            var dispatcher = client.gameRenderer.getEntityRenderDispatcher();
            planeRenderer = new GuiRenderer(
                    new GuiRenderState(), Render_v1_21_11.getVCP(), dispatcher.getQueue(), dispatcher, List.of());
        }
        return planeRenderer;
    }

    private void drawElements(MinecraftClient client) {
        GpuBufferSlice transforms = RenderSystem.getDynamicUniforms()
                .write(
                        new Matrix4f(RenderSystem.getModelViewMatrix()).mul(planeMatrix),
                        new Vector4f(1.0F, 1.0F, 1.0F, 1.0F),
                        new Vector3f(),
                        new Matrix4f());
        Framebuffer framebuffer = client.getFramebuffer();
        this.state.forEachSimpleElement(
                element -> addToBatch(element, framebuffer, transforms), GuiRenderState.LayerFilter.ALL);
        drawBatch(framebuffer, transforms);
    }

    private void addToBatch(SimpleGuiElementRenderState element, Framebuffer framebuffer, GpuBufferSlice transforms) {
        RenderPipeline pipeline = element.pipeline();
        TextureSetup textures = element.textureSetup();
        if (batchBuffer == null || pipeline != batchPipeline || !textures.equals(batchTextures)) {
            drawBatch(framebuffer, transforms);
            batchPipeline = pipeline;
            batchTextures = textures;
            batchBuffer = Tessellator.getInstance().begin(pipeline.getVertexFormatMode(), pipeline.getVertexFormat());
        }
        element.setupVertices(batchBuffer);
    }

    private void drawBatch(Framebuffer framebuffer, GpuBufferSlice transforms) {
        if (batchBuffer == null) {
            return;
        }
        BuiltBuffer built = batchBuffer.endNullable();
        batchBuffer = null;
        if (built == null) {
            return;
        }
        try (built) {
            BuiltBuffer.DrawParameters parameters = built.getDrawParameters();
            GpuBuffer vertices = parameters.format().uploadImmediateVertexBuffer(built.getBuffer());
            RenderSystem.ShapeIndexBuffer sequential = RenderSystem.getSequentialBuffer(parameters.mode());
            GpuBuffer indices = sequential.getIndexBuffer(parameters.indexCount());

            GpuTextureView color = RenderSystem.outputColorTextureOverride != null
                    ? RenderSystem.outputColorTextureOverride
                    : framebuffer.getColorAttachmentView();
            GpuTextureView depth = null;
            if (framebuffer.useDepthAttachment) {
                depth = RenderSystem.outputDepthTextureOverride != null
                        ? RenderSystem.outputDepthTextureOverride
                        : framebuffer.getDepthAttachmentView();
            }
            try (RenderPass pass = RenderSystem.getDevice()
                    .createCommandEncoder()
                    .createRenderPass(
                            () -> "GUI plane in world", color, OptionalInt.empty(), depth, OptionalDouble.empty())) {
                // the GUI pipelines cull back faces, so the plane is only visible from the front
                pass.setPipeline(batchPipeline);
                RenderSystem.bindDefaultUniforms(pass);
                pass.setUniform("DynamicTransforms", transforms);
                bindTextures(pass, batchPipeline, batchTextures);
                pass.setVertexBuffer(0, vertices);
                pass.setIndexBuffer(indices, sequential.getIndexType());
                pass.drawIndexed(0, 0, parameters.indexCount(), 1);
            }
        }
    }

    private static void bindTextures(RenderPass pass, RenderPipeline pipeline, TextureSetup textures) {
        if (textures.texure0() != null) {
            // Only prepared items use this pipeline. Their atlas matches the GUI scale, not the size on the plane, so
            // nearest sampling would flicker when the plane is far away
            GpuSampler sampler = pipeline == RenderPipelines.GUI_TEXTURED_PREMULTIPLIED_ALPHA
                    ? RenderSystem.getSamplerCache()
                            .get(
                                    AddressMode.CLAMP_TO_EDGE,
                                    AddressMode.CLAMP_TO_EDGE,
                                    FilterMode.LINEAR,
                                    FilterMode.NEAREST,
                                    false)
                    : textures.sampler0();
            pass.bindTexture("Sampler0", textures.texure0(), sampler);
        }
        if (textures.texure1() != null) {
            pass.bindTexture("Sampler1", textures.texure1(), textures.sampler1());
        }
        if (textures.texure2() != null) {
            pass.bindTexture("Sampler2", textures.texure2(), textures.sampler2());
        }
    }
}
