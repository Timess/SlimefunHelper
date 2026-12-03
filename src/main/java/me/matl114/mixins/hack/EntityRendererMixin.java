package me.matl114.mixins.hack;

import me.matl114.hacks.modules.render.RenderOptimize;
import net.minecraft.client.render.entity.EntityRenderer;
import net.minecraft.entity.Entity;
import net.minecraft.text.Text;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(EntityRenderer.class)
public abstract class EntityRendererMixin {
    @Inject(method = "getDisplayName", at = @At("HEAD"), cancellable = true)
    private void getDisplayName(Entity entity, CallbackInfoReturnable<Text> cir) {
        if (RenderOptimize.INSTANCE.shouldCancelShowDisplayName(entity)) {
            cir.setReturnValue(null);
        }
    }
}
