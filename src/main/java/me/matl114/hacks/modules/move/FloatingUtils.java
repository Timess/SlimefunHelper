package me.matl114.hacks.modules.move;

import java.util.Optional;
import javax.annotation.Nullable;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.modules.task.MovementManager;
import me.matl114.hacks.utils.config.NBTTypes;
import me.matl114.hacks.utils.config.OptionalPrimitive;
import me.matl114.hacks.utils.entity.LegalMovementManager;
import me.matl114.managers.Configs;
import me.matl114.managers.Tasks;
import me.matl114.managers.config.FlagRef;
import me.matl114.managers.config.KeyBindRef;
import me.matl114.managers.config.NBTRef;
import me.matl114.managers.input.MultiKeyBind;
import me.matl114.versioned.api.VPacket;
import net.minecraft.network.packet.c2s.play.PlayerMoveC2SPacket;
import net.minecraft.util.math.Vec3d;

public class FloatingUtils extends BaseModule implements LegalMovementManager.MovementModifier {
    static LegalMovementManager.DelegateMovementModifier instance;
    public final ModulePath velocityManagement = makePath(Configs.MOV_CONFIG, "velocity-management");
    public final ModulePath floatingUtils = velocityManagement.add("floating-utils");
    public final ModulePath grimFloating = floatingUtils.add("grim-floating");
    public final ModulePath conditionalFreeze = floatingUtils.add("conditional-freeze");
    public final ModulePath elytraSlowFalling = floatingUtils.add("elytra-slow-falling");
    public static FloatingUtils INSTANCE;

    public FloatingUtils() {
        super("FloatingUtils");
        INSTANCE = this;
    }

    public final FlagRef enableGrim = flagBuilder(grimFloating.addEnable()).build();

    public final KeyBindRef hotkeyGrim = moduleEntry(
                    grimFloating.addHotkey(), new MultiKeyBind(), grimFloating.addEnable())
            .build();

    public final FlagRef onGroundFloat =
            flagBuilder(grimFloating.add("on-ground-float")).build();

    public final FlagRef useSnap =
            flagBuilder(grimFloating.add("use-snap-packet")).build();

    public final NBTRef<OptionalPrimitive<Double>> freezeVoid = builder(
                    conditionalFreeze.add("freeze-void"), OptionalPrimitive.DOUBLE_TYPE)
            .defaultValue(new OptionalPrimitive<>(false, NBTTypes.DOUBLE_TYPE, -2.0D))
            .build();

    public final NBTRef<OptionalPrimitive<Double>> freezeAbsoluteY = builder(
                    conditionalFreeze.add("freeze-absolute-y"), OptionalPrimitive.DOUBLE_TYPE)
            .defaultValue(new OptionalPrimitive<>(false, NBTTypes.DOUBLE_TYPE, 256.0D))
            .build();

    public final FlagRef enableElytraSlowFall =
            flagBuilder(elytraSlowFalling.addEnable()).build();

    public final KeyBindRef hotkeySlowFall = moduleEntry(
                    elytraSlowFalling.addHotkey(), new MultiKeyBind(), elytraSlowFalling.addEnable())
            .build();

    boolean forceFloatingThisTick = false;
    Boolean onGroundOverride;
    boolean forceSilentThisTick = false;
    PlayerMoveC2SPacket storedPacket;

    public void setGrimFloatingTick(boolean t) {
        forceFloatingThisTick = t;
    }

    public void setForceOnGroundOverride(boolean t) {
        if (t) {
            onGroundOverride = t;
        } else {
            onGroundOverride = null;
        }
    }

    public void setForceSilent(boolean t) {
        forceSilentThisTick = t;
    }

    public void setSendPacketIgnoreRotation(boolean t) {
        if (t) {
            sendType = Optional.of(getDefaultType());
        } else {
            sendType = Optional.empty();
        }
    }

    public void setSendPacketType(@Nullable Class<? extends PlayerMoveC2SPacket> clazz) {
        sendType = Optional.ofNullable(clazz);
    }

    @Override
    public void registerAll() {
        super.registerAll();
        MovementManager.registerMovementPipeline(this);
        registerListener(Listener.getPreGameTick(), this::onPreGameTick);
    }

    @Override
    public int priority() {
        return PRIORITY_MONITOR;
    }

    // fix timer
    Optional<Class<? extends PlayerMoveC2SPacket>> sendType = Optional.empty();

    public boolean workGrimFloatingThisTick() {
        return (enableGrim.get() // && !mc.player.isOnGround()
                )
                || forceFloatingThisTick;
    }

    public void onPreGameTick() {
        if (checkNull()) return;
        if (!workGrimFloatingThisTick() && enableElytraSlowFall.get()) {
            if (mc.player.isFallFlying() && !mc.player.isOnGround()) {
                boolean rotateYaw = Tasks.getTick() % 2 == 0;
                RotationManager.INSTANCE.push(RotationManager.ofDirection(
                                Optional.of(0.0F),
                                rotateYaw ? Optional.of(mc.player.getYaw() + 180.0F) : Optional.empty())
                        .applyMoveFix(false)
                        .priority(0));
            }
        }
    }

    @Override
    public void applyBeforeTravelTick(Event<LegalMovementManager> movementManagerEvent, Event<Vec3d> moveEvent) {
        if (workGrimFloatingThisTick()) {
            movementManagerEvent.cancel();
        }
    }

    private Class<? extends PlayerMoveC2SPacket> getDefaultType() {
        return useSnap.get() ? PlayerMoveC2SPacket.Full.class : PlayerMoveC2SPacket.LookAndOnGround.class;
    }

    boolean lastUsingOnGroundDeceive;

    @Override
    public void applyBeforeMovementPacketModify(Event<LegalMovementManager> movementManagerEvent) {
        boolean conditionalFreeze = false;
        if (!conditionalFreeze && freezeVoid.get().isPresent()) {
            // falling
            if (mc.player.getY() <= mc.world.getBottomY() + freezeVoid.get().getValue()
                    && mc.player.getY() <= movementManagerEvent.context.playerStatus.pos.y + 1E-7) {
                conditionalFreeze = true;
            }
        }
        if (!conditionalFreeze && freezeAbsoluteY.get().isPresent()) {
            // falling
            if (mc.player.getY() <= freezeAbsoluteY.get().getValue()
                    && mc.player.getY() <= movementManagerEvent.context.playerStatus.pos.y + 1E-7) {
                conditionalFreeze = true;
            }
        }
        if (conditionalFreeze) {
            forceFloatingThisTick = true;
        }

        if (workGrimFloatingThisTick()) {
            movementManagerEvent.cancel();
            // 回溯位置和动量，并在所有实体 tick 完之后再回溯一次动量，撤销其他实体对玩家动量的修改
            movementManagerEvent.context.resetPos();
            movementManagerEvent.context.resetVelocity();
            movementManagerEvent.context.markForResetVelocity();
            // also reset onground status to avoid false flag
            boolean useOnGroundFloat = ((onGroundFloat.get()) || (onGroundOverride != null));
            if (!forceSilentThisTick) {
                if (useOnGroundFloat) {
                    storedPacket =
                            LegacySnapRotManager.INSTANCE.createSnapAt(mc.player.getPitch(), mc.player.getYaw(), true);
                    mc.player.setOnGround(true);
                    lastUsingOnGroundDeceive = true;
                } else {
                    if (lastUsingOnGroundDeceive) {
                        lastUsingOnGroundDeceive = false;
                        storedPacket = LegacySnapRotManager.INSTANCE.createSnapAt(
                                mc.player.getPitch(),
                                mc.player.getYaw(),
                                PlayerStateManager.INSTANCE.lastHasGroundSupport);
                    } else {
                        // optimize current, only if rotation different, or has No Position packet, send duplicate
                        // packet
                        Class<? extends PlayerMoveC2SPacket> clazz = sendType.orElseGet(() -> {
                            if (PlayerStateManager.INSTANCE.isRotationDifferent(
                                    mc.player.getPitch(), mc.player.getYaw())) {
                                return getDefaultType();
                            } else {
                                return null;
                            }
                        });
                        if (clazz == PlayerMoveC2SPacket.Full.class) {
                            storedPacket = LegacySnapRotManager.INSTANCE.createAsSnap(VPacket.newLookAndOnGround(
                                    mc.player.getYaw(),
                                    mc.player.getPitch(),
                                    mc.player.isOnGround(),
                                    mc.player.horizontalCollision));
                        } else if (clazz == PlayerMoveC2SPacket.LookAndOnGround.class) {

                            storedPacket = VPacket.newLookAndOnGround(
                                    mc.player.getYaw(),
                                    mc.player.getPitch(),
                                    mc.player.isOnGround(),
                                    mc.player.horizontalCollision);
                        } else if (clazz == PlayerMoveC2SPacket.PositionAndOnGround.class) {
                            storedPacket = VPacket.newPositionAndOnGround(
                                    PlayerStateManager.INSTANCE.lastX,
                                    PlayerStateManager.INSTANCE.lastY,
                                    PlayerStateManager.INSTANCE.lastZ,
                                    mc.player.isOnGround(),
                                    mc.player.horizontalCollision);
                        } else if (clazz == PlayerMoveC2SPacket.OnGroundOnly.class) {
                            storedPacket =
                                    VPacket.newOnGroundOnly(mc.player.isOnGround(), mc.player.horizontalCollision);
                        } else {
                            storedPacket = null;
                        }
                    }
                }
            } else {
                storedPacket = null;
            }
        } else {
            lastUsingOnGroundDeceive = false;
        }
    }

    // 在载具上时发出载具相关包之前：回溯玩家和载具的位置、动量，并在所有实体 tick 完之后再回溯一次动量
    @Override
    public void applyBeforeInputPacketModify(Event<LegalMovementManager> movementManagerEvent) {
        if (workGrimFloatingThisTick()) {
            movementManagerEvent.context.resetPos();
            movementManagerEvent.context.resetVelocity();
            movementManagerEvent.context.markForResetVelocity();
        }
    }

    @Override
    public void postModify(Event<LegalMovementManager> movementManagerEvent) {

        if (storedPacket != null) {
            mc.getNetworkHandler().sendPacket(storedPacket);
            storedPacket = null;
        }
    }

    @Override
    public boolean postTick(Event<LegalMovementManager> movementManagerEvent, boolean enabledThisTick) {
        if (workGrimFloatingThisTick()) {
            // revert the collision/velocity that other entities give to player
            movementManagerEvent.context.playerStatus.restore();
            movementManagerEvent.context.playerStatus.restoreVelocity();
        }
        forceFloatingThisTick = false;
        forceSilentThisTick = false;
        sendType = Optional.empty();
        onGroundOverride = null;
        return true;
    }
}
