package me.matl114.hacks.modules.mine;

import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.hacks.modules.interact.InteractExtra;
import me.matl114.hacks.utils.config.EntrySet;
import me.matl114.hacks.utils.config.Regex;
import me.matl114.managers.Configs;
import me.matl114.managers.Tasks;
import me.matl114.managers.config.FlagRef;
import me.matl114.managers.config.KeyBindRef;
import me.matl114.managers.config.NBTRef;
import me.matl114.managers.input.MultiKeyBind;
import me.matl114.utils.ChatUtils;
import net.minecraft.block.Block;
import net.minecraft.block.BlockState;
import net.minecraft.registry.Registries;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.hit.HitResult;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Direction;
import net.minecraft.util.math.Vec3d;
import net.minecraft.world.World;

public class MineArua extends BaseModule {
    public MineArua() {
        super("MineArua");
        bindFlag(enable);
    }

    private BlockPos cachePosition;
    private int lastRefreshTick;
    public final ModulePath mineArua = makePath(Configs.MINE_CONFIG, "mine-tools.mine-arua");

    public final FlagRef enable = flagBuilder(mineArua.addEnable()).build();
    public KeyBindRef keyBind = toggleHotkey(mineArua.addHotkey(), new MultiKeyBind(), mineArua.addEnable())
            .build();

    public NBTRef<EntrySet<Block>> whiteListRegex = builder(
                    mineArua.add("block-whitelist"), EntrySet.<Block>parameter())
            .defaultValue(new EntrySet<>(new Regex("^(.*bed)$"), Registries.BLOCK))
            .build();

    public FlagRef autoBreak = flagBuilder(mineArua.add("auto-break")).build();

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(Listener.getMineBlockAction(), this::onMineBlockAction);
        // todo handle doAttackAction redirect, fix bug
    }

    @Override
    public void onDisableModule() {
        super.onDisableModule();
        this.cachePosition = null;
    }

    public void onMineBlockAction(Event<HitResult> event) {
        // todo: sb, rewrite pls sb sb sb sb
        if (false && isActive()) {
            BlockPos pos = refreshMineAruaTarget();
            if (pos != this.cachePosition) {
                // mc.interactionManager.sendSequencedPacket(mc.world, );
            }
        }
        if (mc.player != null && isActive()) {
            BlockPos pos = refreshMineAruaTarget();
            if (pos != this.cachePosition) {
                if (pos != null) {
                    logI18NSub(
                            "Mine Arua",
                            "message.module.mine-arua.redirect-mine-target",
                            ChatUtils.getDisplayedLocation(Vec3d.of(pos)));
                }
                this.cachePosition = pos;
                lastRefreshTick = Tasks.getTick();
            }

            if (this.cachePosition != null) {
                Direction dir = Direction.getFacing(
                                this.cachePosition.toCenterPos().subtract(mc.player.getEyePos()))
                        .getOpposite();
                HitResult hitResult = new BlockHitResult(Vec3d.of(this.cachePosition), dir, this.cachePosition, false);
                event.context(hitResult);
            }
        }
    }

    // where to place it
    // todo: minearua conflict with optimize

    private boolean isMineAruaTarget(World world, BlockPos pos) {
        BlockState state = world.getBlockState(pos);
        if (state != null && !state.isAir() && !state.isLiquid()) {
            Block block = state.getBlock();
            if (block.getHardness() >= 0.0F && whiteListRegex.get().test(block)) {
                return true;
            }
        }
        return false;
    }

    private BlockPos refreshMineAruaTarget() {
        if (mc.player != null && mc.world != null) {
            // every time check if current cache is here
            Vec3d eyepos = mc.player.getEyePos();
            if (this.cachePosition != null
                    && isMineAruaTarget(mc.world, this.cachePosition)
                    && InteractExtra.INSTANCE.isWithinInteractRange(mc.player.getPos(), this.cachePosition)) {
                return this.cachePosition;
            }
            // refresh only 4 ticks once
            if (Tasks.getTick() >= lastRefreshTick + 4) {
                for (var pos : InteractExtra.INSTANCE.getCurrentInteractBlocksAround(mc.player.getPos())) {
                    if (InteractExtra.INSTANCE.isWithinInteractRange(mc.player.getPos(), pos)
                            && isMineAruaTarget(mc.world, pos)) {
                        return pos;
                    }
                }
            }
        }
        return null;
    }
}
