package me.matl114.hacks.utils.entity;

import it.unimi.dsi.fastutil.floats.FloatArraySet;
import java.util.Arrays;
import java.util.Optional;
import me.matl114.hacks.modules.combat.CombatExtra;
import me.matl114.hacks.modules.move.PlayerStateManager;
import me.matl114.hacks.utils.EntityUtils;
import me.matl114.hacks.utils.PlayerInputUtils;
import me.matl114.hooks.ViaFabricPlusHooks;
import net.minecraft.block.Blocks;
import net.minecraft.block.FenceGateBlock;
import net.minecraft.block.LadderBlock;
import net.minecraft.block.PowderSnowBlock;
import net.minecraft.block.TrapdoorBlock;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.entity.Entity;
import net.minecraft.entity.LivingEntity;
import net.minecraft.entity.attribute.EntityAttributes;
import net.minecraft.entity.effect.StatusEffects;
import net.minecraft.entity.player.PlayerEntity;
import net.minecraft.registry.tag.BlockTags;
import net.minecraft.registry.tag.FluidTags;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Box;
import net.minecraft.util.math.Direction;
import net.minecraft.util.math.MathHelper;
import net.minecraft.util.math.Vec2f;
import net.minecraft.util.math.Vec3d;
import net.minecraft.world.World;

public class EntityMovementStatus<T extends Entity> implements Cloneable {
    public EntityMovementStatus(T entity) {
        this.entity = entity;
        onGround = entity.isOnGround();
        horizontalCollision = entity.horizontalCollision;
        verticalCollision = entity.verticalCollision;
        groundCollision = entity.groundCollision;
        pos = entity.getPos();
        pitch = entity.getPitch();
        yaw = entity.getYaw();
        vec = entity.getVelocity();
        speed = entity.speed;
        distanceTraveled = entity.distanceTraveled;
        sprinting = entity.isSprinting();
        touchingWater = entity.isTouchingWater();
        collidedSoftly = entity.collidedSoftly;
        submergedInWater = entity.isSubmergedInWater();
        inPowderSnow = entity.inPowderSnow;
        noClip = entity.noClip;
        riding = entity.hasVehicle();
        swimming = entity.isSwimming();
        flying = entity instanceof ClientPlayerEntity player && player.getAbilities().flying;
        flySpeed = entity instanceof ClientPlayerEntity player
                ? player.getAbilities().getFlySpeed()
                : 0.0F;
        gliding = entity instanceof LivingEntity living && living.isFallFlying();
        inLava = entity.isInLava();
        lavaHeight = entity.getFluidHeight(FluidTags.LAVA);
        wasInPowderSnow = entity.wasInPowderSnow;
        upwardInput = entity instanceof LivingEntity living ? living.upwardSpeed : 0.0F;
        movementMultiplier = entity.movementMultiplier;
        snapshotBox = entity.getBoundingBox().offset(pos.negate());
        supportingBlock = entity.supportingBlockPos;
        sneakAtLedge = entity.isSneaking();
        bypassLanding = entity.bypassesLandingEffects();
        fallDistance = entity.fallDistance;
    }

    public T entity;
    public boolean onGround;
    public boolean horizontalCollision;
    public boolean verticalCollision;
    public boolean groundCollision;
    public boolean collidedSoftly;
    public Vec3d pos;
    public float pitch;
    public float yaw;
    public Vec3d vec;
    public float speed;
    public float distanceTraveled;
    public boolean sprinting;
    public boolean touchingWater;
    public boolean submergedInWater;
    public boolean inPowderSnow;

    private final boolean noClip;
    private final boolean riding;
    private final boolean swimming;
    private final boolean flying;
    private final boolean gliding;
    private final boolean inLava;
    private final boolean wasInPowderSnow;
    private final float flySpeed;
    private final float upwardInput;
    private final double lavaHeight;
    private final Box snapshotBox;
    private final boolean sneakAtLedge;
    private final boolean bypassLanding;
    private Optional<BlockPos> supportingBlock;
    private double fallDistance;
    private Vec3d movementMultiplier;

    @Override
    @SuppressWarnings("unchecked")
    public EntityMovementStatus<T> clone() {
        try {
            return (EntityMovementStatus<T>) super.clone();
        } catch (CloneNotSupportedException exception) {
            throw new AssertionError(exception);
        }
    }

    /** Resolves key input to the travel vector, then advances a snapshot taken at the travel boundary. */
    public EntityMovementStatus<T> simulateTravel(PlayerInputUtils.Input input) {
        boolean immobile = entity instanceof LivingEntity living && (living.isDead() || living.isSleeping());
        Vec2f direction = immobile ? Vec2f.ZERO : movementInputVector(input.sidewaysSpeed(), input.forwardSpeed());
        direction = EntityUtils.applyMovementFactors(entity, direction);
        return simulateTravel(new Vec3d(direction.x, upwardInput, direction.y), !immobile && input.jump());
    }

    /** Advances one travel call using the supplied, already scaled movement input. */
    public EntityMovementStatus<T> simulateTravel(Vec3d movementInput, boolean jumping) {
        if (entity instanceof ClientPlayerEntity player) {
            simulatePlayerTravel(player, movementInput, jumping);
        } else if (entity instanceof PlayerEntity && entity.hasVehicle()) {
            return this;
        } else if (entity instanceof LivingEntity) {
            pos = CombatExtra.INSTANCE
                    .getTracker(entity)
                    .getNextInterpolatedPosition(entity, 1, CombatExtra.INSTANCE.maySkipInterpolationTick());
        } else {
            Vec3d tracked = entity.getTrackedPosition().getPos();
            pos = tracked.equals(Vec3d.ZERO) ? entity.getPos() : tracked;
        }
        return this;
    }

    private void simulatePlayerTravel(ClientPlayerEntity player, Vec3d input, boolean jumping) {
        World world = player.getEntityWorld();
        if (swimming && !riding) {
            double lookY = Vec3d.fromPolar(pitch, yaw).y;
            if (lookY <= 0.0
                    || jumping
                    || !world.getFluidState(BlockPos.ofFloored(pos.add(0, 0.9, 0)))
                            .isEmpty()) {
                vec = vec.add(0.0, (lookY - vec.y) * (lookY < -0.2 ? 0.085 : 0.06), 0.0);
            }
        }

        double initialY = vec.y;
        if ((touchingWater || inLava)
                && !flying
                && !player.canWalkOnFluid(world.getFluidState(BlockPos.ofFloored(pos)))) {
            simulateFluidTravel(player, input);
        } else if (gliding && !isClimbing()) {
            moveSnapshot(EntityUtils.calculateGlidingVelocity(vec, pitch, yaw, effectiveGravity(player)), input);
        } else {
            simulateAirTravel(player, input, jumping);
        }
        if (flying && !riding) {
            vec = vec.withAxis(Direction.Axis.Y, initialY * 0.6);
        }
    }

    private void simulateAirTravel(ClientPlayerEntity player, Vec3d input, boolean jumping) {
        World world = player.getEntityWorld();
        BlockPos speedPos = blockBelow(0.500001F);
        float slipperiness = onGround ? world.getBlockState(speedPos).getBlock().getSlipperiness() : 1.0F;
        float movementSpeed = player.getMovementSpeed();
        if (sprinting != player.isSprinting()) movementSpeed *= sprinting ? 1.3F : 1.0F / 1.3F;
        float acceleration;
        if (onGround) {
            acceleration = movementSpeed * (0.21600002F / (slipperiness * slipperiness * slipperiness));
        } else if (flying && !riding) {
            acceleration = flySpeed * (sprinting ? 2.0F : 1.0F);
        } else {
            acceleration = sprinting ? 0.025999999F : 0.02F;
        }

        Vec3d movement = vec.add(EntityUtils.movementInputToVelocity(input, acceleration, yaw));
        boolean scaffolding = world.getBlockState(BlockPos.ofFloored(pos)).isOf(Blocks.SCAFFOLDING);
        moveSnapshot(applyClimbingSpeed0(movement, isClimbing(), sneakAtLedge, scaffolding), input);

        double y = vec.y;
        if ((horizontalCollision || jumping)
                && (isClimbing() || wasInPowderSnow && PowderSnowBlock.canWalkOnPowderSnow(player))) {
            y = 0.2;
        }

        var levitation = player.getStatusEffect(StatusEffects.LEVITATION);
        if (levitation != null) {
            y += (0.05 * (levitation.getAmplifier() + 1) - y) * 0.2;
        } else if (!world.isChunkLoaded(speedPos)) {
            y = pos.y > world.getBottomY() ? -0.1 : 0.0;
        } else {
            y -= effectiveGravity(player);
        }
        vec = player.hasNoDrag()
                ? vec.withAxis(Direction.Axis.Y, y)
                : new Vec3d(vec.x * (slipperiness * 0.91F), y * 0.98F, vec.z * (slipperiness * 0.91F));
    }

    private void simulateFluidTravel(ClientPlayerEntity player, Vec3d input) {
        double startY = pos.y;
        double gravity = effectiveGravity(player);
        boolean falling = vec.y <= 0.0;
        float acceleration = 0.02F;
        float drag = sprinting ? 0.9F : 0.8F;
        if (touchingWater) {
            float efficiency = (float) player.getAttributeValue(EntityAttributes.WATER_MOVEMENT_EFFICIENCY);
            if (!onGround) efficiency *= 0.5F;
            if (efficiency > 0.0F) {
                drag += (0.54600006F - drag) * efficiency;
                acceleration += (player.getMovementSpeed() - acceleration) * efficiency;
            }
            if (player.hasStatusEffect(StatusEffects.DOLPHINS_GRACE)) drag = 0.96F;
        }

        moveSnapshot(vec.add(EntityUtils.movementInputToVelocity(input, acceleration, yaw)), input);
        if (touchingWater) {
            if (horizontalCollision && isClimbing()) vec = vec.withAxis(Direction.Axis.Y, 0.2);
            vec = fluidGravity(vec.multiply(drag, 0.800000011920929, drag), gravity, falling);
        } else {
            vec = lavaHeight <= player.getSwimHeight()
                    ? fluidGravity(vec.multiply(0.5, 0.800000011920929, 0.5), gravity, falling)
                    : vec.multiply(0.5);
            vec = vec.add(0.0, -gravity / 4.0, 0.0);
        }

        World world = player.getEntityWorld();
        Box exitBox = boundingBox().offset(vec.x, vec.y + 0.6000000238418579 - pos.y + startY, vec.z);
        if (horizontalCollision && world.isSpaceEmpty(player, exitBox) && !world.containsFluid(exitBox)) {
            vec = vec.withAxis(Direction.Axis.Y, 0.30000001192092896);
        }
    }

    private Vec3d fluidGravity(Vec3d velocity, double gravity, boolean falling) {
        if (gravity == 0.0 || sprinting) return velocity;
        double y = velocity.y - gravity / 16.0;
        if (falling && Math.abs(velocity.y - 0.005) >= 0.003 && Math.abs(y) < 0.003) y = -0.003;
        return velocity.withAxis(Direction.Axis.Y, y);
    }

    private double effectiveGravity(LivingEntity living) {
        double gravity = living.getFinalGravity();
        return vec.y <= 0.0 && living.hasStatusEffect(StatusEffects.SLOW_FALLING) ? Math.min(gravity, 0.01) : gravity;
    }

    private boolean isClimbing() {
        if (entity.isSpectator()) return false;
        World world = entity.getEntityWorld();
        BlockPos blockPos = BlockPos.ofFloored(pos);
        var state = world.getBlockState(blockPos);
        if (gliding && state.isIn(BlockTags.CAN_GLIDE_THROUGH)) return false;
        if (state.isIn(BlockTags.CLIMBABLE)) return true;
        if (!(state.getBlock() instanceof TrapdoorBlock) || !state.get(TrapdoorBlock.OPEN)) return false;
        var below = world.getBlockState(blockPos.down());
        return below.isOf(Blocks.LADDER) && below.get(LadderBlock.FACING) == state.get(TrapdoorBlock.FACING);
    }

    private BlockPos blockBelow(float offset) {
        if (supportingBlock.isEmpty()) return BlockPos.ofFloored(pos.add(0.0, -offset, 0.0));
        BlockPos support = supportingBlock.get();
        if (offset <= 1.0E-5F) return support;
        var state = entity.getEntityWorld().getBlockState(support);
        if (state.isIn(BlockTags.WALLS)
                || state.getBlock() instanceof FenceGateBlock
                || offset > 0.5F && state.isIn(BlockTags.FENCES)) {
            return support;
        }
        return support.withY(MathHelper.floor(pos.y - offset));
    }

    private Box boundingBox() {
        return snapshotBox.offset(pos);
    }

    /** Resolves an already calculated displacement against the snapshot's surroundings. */
    public EntityMovementStatus<T> absMove(Vec3d movement) {
        moveSnapshot(movement, Vec3d.ZERO);
        return this;
    }

    private void moveSnapshot(Vec3d movement, Vec3d input) {
        vec = movement;
        if (noClip) {
            pos = pos.add(movement);
            horizontalCollision = verticalCollision = groundCollision = collidedSoftly = false;
            return;
        }
        if (movementMultiplier.lengthSquared() > 1.0E-7) {
            movement = movement.multiply(movementMultiplier);
            movementMultiplier = Vec3d.ZERO;
            vec = Vec3d.ZERO;
        }
        movement = clipAtLedge(movement);

        Vec3d adjusted = resolveCollisions(movement);
        double distanceSquared = adjusted.lengthSquared();
        if (distanceSquared > 1.0E-7 || movement.lengthSquared() - distanceSquared < 1.0E-7) {
            pos = pos.add(adjusted);
        }

        boolean blockedX = !MathHelper.approximatelyEquals(movement.x, adjusted.x);
        boolean blockedZ = !MathHelper.approximatelyEquals(movement.z, adjusted.z);
        horizontalCollision = blockedX || blockedZ;
        verticalCollision = movement.y != adjusted.y;
        groundCollision = verticalCollision && movement.y < 0.0;
        onGround = groundCollision;
        collidedSoftly = horizontalCollision && hasSoftCollision(input, adjusted);

        World world = entity.getEntityWorld();
        if (onGround) {
            Box box = boundingBox();
            Box surface = new Box(box.minX, box.minY - 1.0E-6, box.minZ, box.maxX, box.minY, box.maxZ);
            supportingBlock = world.findSupportingBlockPos(entity, surface);
            if (supportingBlock.isEmpty()) {
                supportingBlock = world.findSupportingBlockPos(entity, surface.offset(-adjusted.x, 0.0, -adjusted.z));
            }
            fallDistance = 0.0;
        } else {
            supportingBlock = Optional.empty();
            if (adjusted.y < 0.0) fallDistance -= adjusted.y;
        }
        vec = new Vec3d(blockedX ? 0.0 : vec.x, vec.y, blockedZ ? 0.0 : vec.z);
        if (verticalCollision) {
            var landingState = world.getBlockState(blockBelow(0.2F));
            double bounce = landingState.isOf(Blocks.SLIME_BLOCK)
                    ? 1.0
                    : landingState.isIn(BlockTags.BEDS) ? 0.6600000262260437 : 0.0;
            vec = vec.withAxis(Direction.Axis.Y, bounce > 0.0 && !bypassLanding ? Math.max(0.0, -vec.y * bounce) : 0.0);
        }
        var state = world.getBlockState(BlockPos.ofFloored(pos));
        float multiplier = state.getBlock().getVelocityMultiplier();
        if (multiplier == 1.0F && !state.isOf(Blocks.WATER) && !state.isOf(Blocks.BUBBLE_COLUMN)) {
            multiplier = world.getBlockState(blockBelow(0.500001F)).getBlock().getVelocityMultiplier();
        }
        vec = vec.multiply(multiplier, 1.0, multiplier);
    }

    private Vec3d clipAtLedge(Vec3d movement) {
        float stepHeight = entity.getStepHeight();
        if (flying
                || !sneakAtLedge
                || movement.y > 0.0
                || !onGround
                        && (fallDistance >= stepHeight || isSpaceBelowEmpty(0.0, 0.0, stepHeight - fallDistance))) {
            return movement;
        }
        double x = movement.x;
        double z = movement.z;
        while (x != 0.0 && isSpaceBelowEmpty(x, 0.0, stepHeight)) x = reduceLedgeMovement(x);
        while (z != 0.0 && isSpaceBelowEmpty(0.0, z, stepHeight)) z = reduceLedgeMovement(z);
        while (x != 0.0 && z != 0.0 && isSpaceBelowEmpty(x, z, stepHeight)) {
            x = reduceLedgeMovement(x);
            z = reduceLedgeMovement(z);
        }
        return new Vec3d(x, movement.y, z);
    }

    private boolean isSpaceBelowEmpty(double x, double z, double depth) {
        Box box = boundingBox();
        Box below = new Box(
                box.minX + 1.0E-7 + x,
                box.minY - depth - 1.0E-7,
                box.minZ + 1.0E-7 + z,
                box.maxX - 1.0E-7 + x,
                box.minY,
                box.maxZ - 1.0E-7 + z);
        return entity.getEntityWorld().isSpaceEmpty(entity, below);
    }

    private static double reduceLedgeMovement(double value) {
        return Math.abs(value) <= 0.05 ? 0.0 : value - Math.copySign(0.05, value);
    }

    private Vec3d resolveCollisions(Vec3d movement) {
        if (movement.lengthSquared() == 0.0) return movement;
        Box box = boundingBox();
        World world = entity.getEntityWorld();
        var entityCollisions = world.getEntityCollisions(entity, box.stretch(movement));
        Vec3d adjusted = Entity.adjustMovementForCollisions(entity, movement, box, world, entityCollisions);
        float stepHeight = entity.getStepHeight();
        boolean landed = movement.y < 0.0 && movement.y != adjusted.y;
        if (stepHeight <= 0.0F || !(landed || onGround) || movement.x == adjusted.x && movement.z == adjusted.z) {
            return adjusted;
        }

        Box stepBase = landed ? box.offset(0.0, adjusted.y, 0.0) : box;
        Box stepSweep = stepBase.stretch(movement.x, stepHeight, movement.z);
        if (!landed) stepSweep = stepSweep.stretch(0.0, -1.0E-5F, 0.0);
        var shapes = Entity.findCollisionsForMovement(entity, world, entityCollisions, stepSweep);
        var heights = new FloatArraySet();
        for (var shape : shapes) {
            for (double surface : shape.getPointPositions(Direction.Axis.Y)) {
                float height = (float) (surface - stepBase.minY);
                if (height > stepHeight) break;
                if (height >= 0.0F && height != (float) adjusted.y) heights.add(height);
            }
        }
        float[] sortedHeights = heights.toFloatArray();
        Arrays.sort(sortedHeights);
        for (float height : sortedHeights) {
            Vec3d step =
                    Entity.adjustMovementForCollisions(new Vec3d(movement.x, height, movement.z), stepBase, shapes);
            if (step.horizontalLengthSquared() > adjusted.horizontalLengthSquared()) {
                return step.add(0.0, stepBase.minY - box.minY, 0.0);
            }
        }
        return adjusted;
    }

    private boolean hasSoftCollision(Vec3d input, Vec3d adjusted) {
        Vec3d facing = input.rotateY(-yaw * MathHelper.RADIANS_PER_DEGREE);
        double inputLength = facing.horizontalLengthSquared();
        double movementLength = adjusted.horizontalLengthSquared();
        if (inputLength < 1.0E-5F || movementLength < 1.0E-5F) return false;
        double dot = facing.x * adjusted.x + facing.z * adjusted.z;
        return Math.acos(dot / Math.sqrt(inputLength * movementLength)) < 0.13962633907794952;
    }

    private static Vec2f movementInputVector(int sideward, int forward) {
        Vec2f input = new Vec2f(sideward, forward);
        return ViaFabricPlusHooks.getInstance().getCurrentVersion().isLowerOrEqualTo(21, 4) ? input : input.normalize();
    }

    public void restore() {
        this.entity.horizontalCollision = horizontalCollision;
        this.entity.verticalCollision = verticalCollision;
        this.entity.groundCollision = groundCollision;
        this.entity.collidedSoftly = collidedSoftly;
        this.restorePosRot();
        this.restoreOnGround();
        this.restoreVelocity();
        this.entity.speed = speed;
        this.entity.distanceTraveled = distanceTraveled;
        this.entity.setSprinting(sprinting);
    }

    public void restoreOnGround() {
        this.entity.setOnGround(onGround);
    }

    public void restorePosRot() {
        this.restoreRotation();
        this.restorePos();
    }

    public void restoreRotation() {
        EntityUtils.setEntityPitchSafe(this.entity, pitch);
        if (this.entity instanceof ClientPlayerEntity clientPlayer) {
            PlayerStateManager.setPlayerYawSafe(clientPlayer, yaw);
        } else {
            EntityUtils.setEntityYawSafe(this.entity, yaw);
        }
    }

    public void restorePos() {
        this.entity.setPosition(pos);
        entity.touchingWater = touchingWater;
        entity.submergedInWater = submergedInWater;
        entity.inPowderSnow = inPowderSnow;
    }

    public void restoreVelocity() {
        this.entity.setVelocity(vec);
    }

    public Vec3d calculateLastMoveVelocity(int forward, int sideward) {
        return calculateLastMoveVelocity(
                forward, sideward, entity instanceof LivingEntity living ? living.upwardSpeed : 0, vec);
    }

    private Vec3d calculateLastMoveVelocity(int forward, int sideward, float upward, Vec3d currentVelocity) {
        if (this.entity instanceof LivingEntity livingEntity) {
            Vec2f vec2f = movementInputVector(sideward, forward);
            vec2f = EntityUtils.applyMovementFactors(this.entity, vec2f);
            Vec3d vec3d2 = new Vec3d(vec2f.x, upward, vec2f.y);
            float f = onGround
                    ? this.entity
                            .getEntityWorld()
                            .getBlockState(this.entity.getVelocityAffectingPos())
                            .getBlock()
                            .getSlipperiness()
                    : 1.0F;
            float speed = livingEntity.getMovementSpeed(f);
            if (sprinting != livingEntity.isSprinting()) {
                speed *= sprinting ? 1.3F : 1.0F / 1.3F;
            }
            Vec3d more = EntityUtils.movementInputToVelocity(vec3d2, speed, yaw);
            Vec3d velocity = currentVelocity.add(more);
            velocity = applyClimbingSpeed0(
                    velocity,
                    livingEntity.isClimbing(),
                    livingEntity instanceof PlayerEntity player && player.isHoldingOntoLadder(),
                    livingEntity.getBlockStateAtPos().isOf(Blocks.SCAFFOLDING));
            return velocity;
        } else {
            return this.entity.getVelocity();
        }
    }

    private static Vec3d applyClimbingSpeed0(
            Vec3d motion, boolean climbing, boolean holdingLadder, boolean scaffolding) {
        if (!climbing) return motion;
        double x = MathHelper.clamp(motion.x, -0.15000000596046448, 0.15000000596046448);
        double y = Math.max(motion.y, -0.15000000596046448);
        double z = MathHelper.clamp(motion.z, -0.15000000596046448, 0.15000000596046448);
        if (y < 0.0 && holdingLadder && !scaffolding) {
            y = 0.0;
        }
        return new Vec3d(x, y, z);
    }
}
