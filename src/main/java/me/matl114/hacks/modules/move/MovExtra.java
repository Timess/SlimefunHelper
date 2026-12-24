package me.matl114.hacks.modules.move;

import java.util.Objects;
import me.matl114.accessors.events.ClientPlayerEntityAccess;
import me.matl114.accessors.events.EntityAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.modules.task.DisablerManager;
import me.matl114.hacks.utils.HotKeyUtils;
import me.matl114.hacks.utils.PlayerInputUtils;
import me.matl114.hooks.ViaFabricPlusHooks;
import me.matl114.managers.Configs;
import me.matl114.managers.config.FlagRef;
import me.matl114.managers.config.IntRef;
import me.matl114.managers.config.KeyBindRef;
import me.matl114.managers.input.MultiKeyBind;
import me.matl114.utils.Debug;
import me.matl114.versioned.api.VDataFlag;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.network.packet.c2s.common.CommonPongC2SPacket;
import net.minecraft.network.packet.c2s.play.ClientCommandC2SPacket;
import net.minecraft.util.math.Vec3d;

public class MovExtra extends BaseModule {
    public final ModulePath moveSafety = makePath(Configs.MOV_CONFIG, "move-safety");
    public final ModulePath flight = moveSafety.add("flight");
    public static MovExtra INSTANCE;

    public MovExtra() {
        super("MovExtra");
        INSTANCE = this;
    }

    public final FlagRef proxy = flagBuilder(moveSafety.add("proxy")).build();

    public final FlagRef noStepHeightFeature =
            flagBuilder(moveSafety.add("disable-stepheight-feature")).build();

    public final KeyBindRef toggleFlyStateKeyBind = hotkey(flight.add("toggle-flying"))
            .defaultValue(new MultiKeyBind())
            .registerHotkey(HotKeyUtils.wrapAsHandler(this::onFlightToggle))
            .build();

    public final FlagRef noJumpDelay =
            flagBuilder(moveSafety.add("disable-jump-delay")).build();

    public FlagRef yaw0 = flagBuilder(moveSafety.add("yaw0")).build();
    public IntRef yaw0tick = builder(moveSafety.add("yaw0tick"), IntRef.TYPE)
            .defaultValue(20)
            .validator(Configs.INT_POSITIVE)
            .build();

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(Listener.getPlayerNotFlyJumpPoint(), this::onJumpDelay);
        registerListener(Listener.getPreTick(), this::onTick);
    }

    private int tickCounter = 0;

    private void onTick(Event<Void> event) {

        if (yaw0.get() && mc.player != null) {
            do {
                float lastYaw = PlayerStateManager.INSTANCE.lastYaw;
                float delta;
                if (lastYaw > 0f) {
                    delta = -0.1f; // 正角度 → 减小
                } else if (lastYaw < 0f) {
                    delta = 0.1f; // 负角度 → 增大
                } else {
                    break; // 已为 0，无需调整
                }

                if (++tickCounter < yaw0tick.get()) break;
                tickCounter = 0;

                if (Math.abs(lastYaw) < 0.1f) {
                    delta = -lastYaw; // 直接归零
                }

                PlayerStateManager.setPlayerYawSafe(mc.player, lastYaw + delta);
            } while (false);
        }
    }

    public boolean isFlyingControlled() {
        if (checkNull()) return false;
        var flightModule = Flight.INSTANCE;
        var boatFlyModule = BoatFly.INSTANCE;
        return (flightModule != null
                        && flightModule.isActive()
                        && mc.player.getAbilities().flying
                        && !mc.player.hasVehicle())
                || (boatFlyModule != null && boatFlyModule.isActive() && mc.player.hasVehicle());
    }

    public void onFlightToggle() {
        if (mc.player == null) return;
        if (mc.player.isFallFlying()) {
            // stop fallflying
            mc.getNetworkHandler()
                    .sendPacket(new ClientCommandC2SPacket(mc.player, ClientCommandC2SPacket.Mode.START_FALL_FLYING));
            EntityAccess.of(mc.player).setDataFlag(VDataFlag.FALL_FLYING_FLAG_INDEX, false);
        } else {
            if (mc.player.getAbilities().flying) {
                mc.player.getAbilities().flying = false;
            } else if (mc.player.getAbilities().allowFlying) {
                mc.player.getAbilities().flying = true;
                // mc.player.setPos(mc.player.getX(), mc.player.getY() + 0.001, mc.player.getZ());
                Vec3d vec3d = mc.player.getVelocity();
                mc.player.setVelocity(vec3d.x, 0, vec3d.z);
                mc.player.setOnGround(false);
            } else {
                Debug.chat("You are not allowed to fly");
            }
        }
    }

    public void onJumpDelay(Event<Integer> event) {
        if (noJumpDelay.get()) {
            event.context(0);
        }
    }

    public void sendPacketsForInventoryAction() {
        sendSprintPacketsForInventoryAction();
        if (DisablerManager.INSTANCE.isInventoryWalkFix()) {
            if (ViaFabricPlusHooks.isSupportEndTick()) {
                sendNoMultiActionInputPacket(mc.player);
            }
        }
    }

    public void sendSprintPacketsForInventoryAction() {
        if (DisablerManager.INSTANCE.isInventorySprintFix()) {
            ClientPlayerEntity player = mc.player;
            // only sprint need to be toggled
            PlayerStateManager.INSTANCE.sendSprintStatus(false, true);
            DisablerManager.INSTANCE.hasAnySprintPacketAlreadyOrPending = true;
        }
    }

    public void sendInputPacketsForInventoryAction() {
        if (DisablerManager.INSTANCE.isInventoryWalkFix() && ViaFabricPlusHooks.isSupportEndTick()) {
            ClientPlayerEntity player = mc.player;
            sendNoMultiActionInputPacket(player);
        }
    }

    private void sendNoMultiActionInputPacket(ClientPlayerEntity player) {
        if (PlayerStateManager.INSTANCE.lastInput.hasMovement()
                || PlayerStateManager.INSTANCE.lastInput.sprint()
                || (ViaFabricPlusHooks.getInstance().getCurrentVersion().isHigherOrEqualTo(21, 9)
                        && PlayerStateManager.INSTANCE.lastInput.sneak())) {
            PlayerInputUtils.Input input = PlayerStateManager.INSTANCE.lastInput.clone();
            input.right(false)
                    .left(false)
                    .forward(false)
                    .backward(false)
                    .jump(false)
                    .sprint(false);
            if (ViaFabricPlusHooks.getInstance().getCurrentVersion().isHigherOrEqualTo(21, 9)) {
                input.sneak(false);
            }
            if (!Objects.equals(PlayerStateManager.INSTANCE.lastInput, input)) {
                input.sendPlayerInputPacket();
                ClientPlayerEntityAccess.of(player).resyncInput();
            }
        }
    }
    // mostly same as InventoryAction packets
    public void sendPacketsForPreStartFallFlying() {
        if (DisablerManager.INSTANCE.isElytraInputFix() && ViaFabricPlusHooks.isSupportEndTick()) {
            if (PlayerStateManager.INSTANCE.lastInput.jump()) {
                var input = PlayerInputUtils.of(mc.player).jump(false);
                input.sendPlayerInputPacket();
                input.applyInput(mc.player);
            }
        }
    }

    public void sendPacketsForPostStartFallFlying() {
        if (DisablerManager.INSTANCE.isElytraInputFix() && ViaFabricPlusHooks.isSupportEndTick()) {
            if (!PlayerStateManager.INSTANCE.lastInput.jump() && mc.options.jumpKey.isPressed()) {
                var input = PlayerInputUtils.of(mc.player).jump(true);
                input.sendPlayerInputPacket();
                input.applyInput(mc.player);
                if (DisablerManager.INSTANCE.isGrimBadPacketsFix()) {
                    mc.getNetworkHandler().sendPacket(new CommonPongC2SPacket(Integer.MIN_VALUE));
                }
            }
        }
    }
}
