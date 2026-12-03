package me.matl114.mixins.interfaces;

import me.matl114.accessors.interfaces.TileInventory;
import me.matl114.hacks.InteractionTasks;
import me.matl114.utils.world.ContainerPosition;
import net.minecraft.block.Block;
import net.minecraft.block.Blocks;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.gui.screen.ingame.HopperScreen;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.entity.player.PlayerInventory;
import net.minecraft.screen.HopperScreenHandler;
import net.minecraft.text.Text;
import net.minecraft.util.math.BlockPos;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(HopperScreen.class)
public abstract class HopperScreenMixin extends HandledScreen<HopperScreenHandler> implements TileInventory {
    @Unique
    private BlockPos pos;

    @Unique
    public BlockPos getPos() {
        return this.pos;
    }

    @Unique
    private Block cacheBlockType;

    @Unique
    public Block getBlockType() {
        return this.cacheBlockType;
    }

    @Unique
    private ClientWorld world;

    @Unique
    public ClientWorld getWorld() {
        return this.world;
    }

    @Unique
    private ContainerPosition containerPosition;

    @Unique
    public ContainerPosition getContainerPosition() {
        return this.containerPosition;
    }

    @Unique
    public HandledScreen<?> castHandled() {
        return this;
    }

    public HopperScreenMixin(HopperScreenHandler handler, PlayerInventory inventory, Text title) {
        super(handler, inventory, title);
    }

    @Inject(method = "<init>", at = @At("RETURN"))
    private void initTileInventory(
            HopperScreenHandler handler, PlayerInventory inventory, Text title, CallbackInfo ci) {
        this.world = MinecraftClient.getInstance().world;
        this.pos = InteractionTasks.predictBlockScreenFrom(block -> block == Blocks.HOPPER);
        if (this.pos != null && this.world != null) {
            this.cacheBlockType = this.world.getBlockState(this.pos).getBlock();
            this.containerPosition = ContainerPosition.ofSingle(this.world, this.pos);
        }
        if (this.handler instanceof TileInventory.Handler tileHandler) {
            tileHandler.sync(this);
        }
    }
}
