package me.matl114.hacks.utils;

import java.awt.*;
import java.util.List;
import java.util.function.Function;
import me.matl114.utils.render.ColorQuad;
import me.matl114.utils.render.Quad;
import me.matl114.utils.world.RegionPos;
import me.matl114.versioned.api.VRender;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.render.*;
import net.minecraft.client.util.math.MatrixStack;
import net.minecraft.entity.Entity;
import net.minecraft.entity.decoration.DisplayEntity;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Box;
import net.minecraft.util.math.MathHelper;
import net.minecraft.util.math.Vec3d;
import org.joml.*;

/** Camera-coordinate rendering, entity interpolation, and world-to-screen projection helpers. */
public class RenderUtils {
    private static final MinecraftClient mc = MinecraftClient.getInstance();
    // 说明：
    // LINES 两点绘制一个线段
    // LINE_STRIP 折线
    // TRIANGLES 三角型
    // TRIANGLE_STRIP 每个三角行和前一个三角行共享两个顶点
    // TRIANGLE_FAN 三角行扇
    // QUADS 四边形

    // VertexFormats要和shader匹配以及和vertex的参数匹配
    // 比如PositionColor就要bufferbuilder.vertex.color

    // vertex似乎是用来画线和面的

    // vertexBuffer可以缓存buffer的行为，可以在不同的变换矩阵下重复使用， 使用bind();draw(viewMatrix, projMatrix, shader);unbind();
    // projMatrix从RenderSystem.getProjectionMatrix();获取, shader从RenderSystem.getShader();获取,
    // viewMatrix是正常传参中的玩家位置matrixStack.position
    /** Returns the active camera position, or {@link Vec3d#ZERO} when no camera is available. */
    public static Vec3d getCameraPos() {
        var d = mc.gameRenderer.getCamera();
        return d == null ? Vec3d.ZERO : d.getCameraPos();
    }

    /** Returns the focused camera entity's position, falling back to camera position or zero. */
    public static Vec3d getCameraEntityPos() {
        var d = mc.gameRenderer.getCamera();
        if (d == null) return Vec3d.ZERO;
        Entity entity = d.getFocusedEntity();
        if (entity == null) {
            return d.getCameraPos();
        } else {
            return entity.getPos();
        }
    }

    /** Returns the active camera's block position, or {@link BlockPos#ORIGIN} when no camera is available. */
    public static BlockPos getCameraBlockPos() {
        Camera camera = mc.gameRenderer.getCamera();
        if (camera == null) return BlockPos.ORIGIN;

        return camera.getBlockPos();
    }

    /** Returns the camera's horizontal-plane direction vector; {@code partialTicks} is currently unused. */
    public static Vec3d getCameraLookVec(float partialTicks) {
        Camera camera = mc.gameRenderer.getCamera();
        Vector3fc vector3f = camera.getHorizontalPlane();
        return new Vec3d(vector3f.x(), vector3f.y(), vector3f.z());
    }

    /** Returns the horizontal-plane camera vector multiplied by ten; {@code partialTicks} is unused. */
    public static Vec3d getTracerOrigin(float partialTicks) {
        // if (mc.options.getPerspective() == Perspective.THIRD_PERSON_FRONT) start = start.negate();
        return getCameraLookVec(partialTicks).multiply(10);
    }

    /** Returns the region containing the active camera block position. */
    public static RegionPos getCameraRegion() {
        return RegionPos.of(getCameraBlockPos());
    }

    /** Translates the matrix stack by the region origin minus the camera position. */
    public static void applyRegionalRenderOffset(MatrixStack matrixStack, RegionPos region) {
        Vec3d offset = region.toVec3d().subtract(getCameraPos());
        matrixStack.translate(offset.x, offset.y, offset.z);
    }

    private static boolean drawVirtual;

    /**
     * Begins a virtual draw section by pushing the matrix stack. Returns true only when this call
     * begins the section; repeated starts return false and do not push again. Pair a true result
     * with {@link #stopDrawVirtual(MatrixStack)}.
     */
    public static boolean startDrawVirtual(MatrixStack matrixStack) {
        if (!drawVirtual) {
            drawVirtual = true;
            matrixStack.push();
            return true;
        } else {
            return false;
        }

        //        GL11.glEnable(GL11.GL_BLEND);
        //        //remove this
        ////        GL11.glBlendFunc(GL11.GL_SRC_ALPHA, GL11.GL_ONE_MINUS_SRC_ALPHA);
        //        GL11.glDisable(GL11.GL_DEPTH_TEST);
        //        GL11.glDepthMask(false);
    }

    /**
     * Ends an active virtual draw section, resets shader color, and pops the matrix stack. Returns
     * false without changing the stack if no section is active.
     */
    public static boolean stopDrawVirtual(MatrixStack matrixStack) {
        if (drawVirtual) {
            drawVirtual = false;
            resetCurrentShaderColor();
            //        GL11.glDisable(GL11.GL_BLEND);
            //        GL11.glEnable(GL11.GL_DEPTH_TEST);
            //        GL11.glDepthMask(true);
            matrixStack.pop();
            return true;
        } else {
            return false;
        }
    }
    /** Draws a strip line from world-coordinate points; paths shorter than two points are ignored. */
    public static void drawStripLineVirtual(MatrixStack matrixStack, List<Vec3d> path, Color color) {
        if (path.size() < 2) return;
        Vec3d vec3d = getCameraPos();
        VRender.getInstance()
                .drawStripLineVirtualCameraCoord(
                        matrixStack, path.stream().map(v -> v.subtract(vec3d)).toList(), color);
    }

    /** Draws a strip line whose points are already camera-relative. */
    public static void drawStripLineVirtualCameraCoord(MatrixStack matrixStack, List<Vec3d> path, Color color) {
        VRender.getInstance().drawStripLineVirtualCameraCoord(matrixStack, path, color);
    }

    /** Draws a line segment between world-coordinate endpoints. */
    public static void drawLineVirtual(MatrixStack matrixStack, Vec3d from, Vec3d to, Color color) {
        drawLineVirtual(matrixStack, List.of(from, to), color);
    }

    /** Draws a line segment between camera-relative endpoints. */
    public static void drawLineVirtualCameraCoord(MatrixStack matrixStack, Vec3d from, Vec3d to, Color color) {
        drawLineVirtualCameraCoord(matrixStack, List.of(from, to), color);
    }
    /** Draws line geometry from world-coordinate points; fewer than two points are ignored. */
    public static void drawLineVirtual(MatrixStack matrixStack, List<Vec3d> pairs, Color color) {
        if (pairs.size() < 2) return;
        Vec3d vec3d = getCameraPos();
        VRender.getInstance()
                .drawLineVirtualCameraCoord(
                        matrixStack, pairs.stream().map(v -> v.subtract(vec3d)).toList(), color);
    }

    /** Draws line geometry from points that are already camera-relative. */
    public static void drawLineVirtualCameraCoord(MatrixStack matrixStack, List<Vec3d> pairs, Color color) {
        VRender.getInstance().drawLineVirtualCameraCoord(matrixStack, pairs, color);
    }

    /** Draws the outline of the box between two world-coordinate corners. */
    public static void drawOutlinedBox(MatrixStack matrix, Vec3d from, Vec3d to, Color color) {
        Vec3d vec3d = getCameraPos();
        drawOutlinedBoxCameraCoord(matrix, from.subtract(vec3d), to.subtract(vec3d), color);
    }

    /** Draws the outline of the box between two camera-relative corners. */
    public static void drawOutlinedBoxCameraCoord(MatrixStack matrix, Vec3d from, Vec3d to, Color color) {
        VRender.getInstance().drawOutlinedBoxCameraCoord(matrix, from, to, color);
    }

    /** Draws a solid box between two world-coordinate corners. */
    public static void drawSolidBox(MatrixStack matrix, Vec3d from, Vec3d to, Color color) {
        Vec3d vec3d = getCameraPos();
        VRender.getInstance().drawSolidBoxCameraCoord(matrix, from.subtract(vec3d), to.subtract(vec3d), color);
    }

    /** Draws a quad from four camera-relative vertices. */
    public static void drawQuadCameraCoord(MatrixStack matrix4f, Vec3d a, Vec3d b, Vec3d c, Vec3d d, Color color) {
        VRender.getInstance().drawQuadCameraCoord(matrix4f, new Quad(a, b, c, d), ColorQuad.of(color.getRGB()));
    }

    /** Draws a quad from four world-coordinate vertices. */
    public static void drawQuad(MatrixStack matrix4f, Vec3d a, Vec3d b, Vec3d c, Vec3d d, Color color) {
        Vec3d vec3d = getCameraPos();
        drawQuadCameraCoord(
                matrix4f, a.subtract(vec3d), b.subtract(vec3d), c.subtract(vec3d), d.subtract(vec3d), color);
    }

    /** Deprecated no-op retained for compatibility; it does not change shader color. */
    @Deprecated
    public static void resetCurrentShaderColor() {}

    /** Returns the entity's bounding box translated to its interpolated render position. Removed entities use their current box. */
    public static Box getLerpedBox(Entity e, float partialTicks) {
        // When an entity is removed, it stops moving and its lastRenderX/Y/Z
        // values are no longer updated.
        if (e.isRemoved()) return e.getBoundingBox();

        Vec3d offset = getLerpedPos(e, partialTicks).subtract(e.getPos());
        return e.getBoundingBox().offset(offset);
    }

    /** Returns the position linearly interpolated from the entity's last render position to its current position. */
    public static Vec3d getLerpedPos(Entity e, float partialTicks) {
        // When an entity is removed, it stops moving and its lastRenderX/Y/Z
        // values are no longer updated.
        if (e.isRemoved()) return e.getPos();

        double x = MathHelper.lerp(partialTicks, e.lastRenderX, e.getX());
        double y = MathHelper.lerp(partialTicks, e.lastRenderY, e.getY());
        double z = MathHelper.lerp(partialTicks, e.lastRenderZ, e.getZ());
        return new Vec3d(x, y, z);
    }

    /** Returns the offset from the entity's current position to its interpolated render position. */
    public static Vec3d getLerpedDelta(Entity e, float partialTicks) {
        return getLerpedPos(e, partialTicks).subtract(e.getPos());
    }

    /** Calculates a display-entity billboard quaternion for the requested billboard mode. */
    public static Quaternionf getBillboardRotation(DisplayEntity.BillboardMode renderState, float pitch, float yaw) {
        Quaternionf rotation = new Quaternionf();
        Camera camera = mc.gameRenderer.getCamera();
        Quaternionf var10000;
        switch (renderState) {
            case FIXED -> var10000 = rotation.rotationYXZ(-0.017453292F * yaw, 0.017453292F * pitch, 0.0F);
            case HORIZONTAL -> var10000 =
                    rotation.rotationYXZ(-0.017453292F * yaw, 0.017453292F * getNegatedPitch(camera.getPitch()), 0.0F);
            case VERTICAL -> var10000 =
                    rotation.rotationYXZ(-0.017453292F * getBackwardsYaw(camera.getYaw()), 0.017453292F * pitch, 0.0F);
            case CENTER -> var10000 = rotation.rotationYXZ(
                    -0.017453292F * getBackwardsYaw(camera.getYaw()),
                    0.017453292F * getNegatedPitch(camera.getPitch()),
                    0.0F);
            default -> throw new MatchException((String) null, (Throwable) null);
        }

        return var10000;
    }

    private static float getBackwardsYaw(float yaw) {
        return yaw - 180.0F;
    }

    private static float getNegatedPitch(float pitch) {
        return -pitch;
    }

    /**
     * Projects a world position to GUI-scaled screen coordinates using the supplied camera and
     * projection matrices. Returns {@code null} for points behind the camera when
     * {@code checkInScreen} is true, or for infinite projected coordinates; it does not reject
     * finite coordinates outside the viewport.
     */
    public static Vector2d translate3DTo2D(
            Matrix4f cameraMatrix, Matrix4f projectionMatrix, Vec3d camera, Vec3d pos, boolean checkInScreen) {
        Vector4f vec = projectToClipSpace(cameraMatrix, projectionMatrix, camera, pos);
        if (checkInScreen && vec.w <= 0) {
            return null; // 在屏幕后面
        }
        if (vec.w < 0) {
            vec.w = -vec.w;
        }
        // 透视除法
        float ndcX = vec.x / vec.w;
        float ndcY = vec.y / vec.w;

        double windowWidth = mc.getWindow().getWidth();
        double windowHeight = mc.getWindow().getHeight();
        double screenX = (ndcX * 0.5 + 0.5) * windowWidth;
        double screenY = (1.0 - (ndcY * 0.5 + 0.5)) * windowHeight; // Y翻转

        double windowScale = mc.getWindow().getScaleFactor();
        double guiX = screenX / windowScale;
        double guiY = screenY / windowScale; // 由于 screenY 已经是向下，直接除以缩放即可？

        // 检查是否在屏幕外（可选）
        if (Double.isInfinite(guiX) || Double.isInfinite(guiY)) return null;

        return new Vector2d(guiX, guiY);
    }

    public static Vector4f projectToClipSpace(
            Matrix4f cameraMatrix, Matrix4f projectionMatrix, Vec3d camera, Vec3d pos) {
        Vector4f clipPos =
                new Vector4f((float) (pos.x - camera.x), (float) (pos.y - camera.y), (float) (pos.z - camera.z), 1.0f);
        clipPos.mul(cameraMatrix);
        clipPos.mul(projectionMatrix);
        return clipPos;
    }

    /** Creates a projector that checks points are in front of the camera; its camera position is captured at creation. */
    public static Function<Vec3d, Vector2d> createProjector(Matrix4f cam, Matrix4f proj) {
        return createProjector(cam, proj, true);
    }

    /** Creates a projector with an optional behind-camera check and captured camera position. */
    public static Function<Vec3d, Vector2d> createProjector(Matrix4f cam, Matrix4f proj, boolean checkInScreen) {
        Vec3d cameraPos = getCameraPos();
        return (v) -> translate3DTo2D(cam, proj, cameraPos, v, checkInScreen);
    }

    /**
     * Projects a world position using the active camera rotation, FOV, and position at
     * {@code tickProgress}. Returns {@code null} when the point is behind the camera.
     */
    public static Vector2d translate2D(Vec3d pos, float tickProgress) {
        Quaternionf rotation = mc.gameRenderer.getCamera().getRotation().conjugate(new Quaternionf());
        Matrix4f modelView = new Matrix4f().rotation(rotation);
        float g = mc.gameRenderer.getFov(mc.gameRenderer.getCamera(), tickProgress, true);
        Matrix4f projView = mc.gameRenderer.getBasicProjectionMatrix(g);
        Vec3d camera = getCameraPos();
        return translate3DTo2D(modelView, projView, camera, pos, true);
    }

    /** Returns the GUI-scaled window width and height as {@code (x, y)}. */
    public static Vector2d getScreenSize() {
        int sizeX = mc.getWindow().getScaledWidth();
        int sizeY = mc.getWindow().getScaledHeight();
        return new Vector2d(sizeX, sizeY);
    }
}
