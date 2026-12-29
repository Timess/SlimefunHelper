package me.matl114.mixins.events;

import com.llamalad7.mixinextras.injector.wrapoperation.Operation;
import com.llamalad7.mixinextras.injector.wrapoperation.WrapOperation;
import com.llamalad7.mixinextras.sugar.Local;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Executor;
import java.util.function.Function;
import me.matl114.events.RenderListener;
import net.fabricmc.api.EnvType;
import net.fabricmc.api.Environment;
import net.minecraft.client.item.ItemAsset;
import net.minecraft.client.item.ItemAssetsLoader;
import net.minecraft.client.render.item.model.BasicItemModel;
import net.minecraft.resource.ResourceManager;
import net.minecraft.util.Identifier;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;

@Environment(EnvType.CLIENT)
@Mixin(ItemAssetsLoader.class)
public abstract class ItemAssetsLoaderEvents {
    // Wrap the future where it is created instead of injecting at RETURN: other mods may cancel at the RETURN of load,
    // which skips every later injector there, but they still receive the future that already contains our assets.
    @WrapOperation(
            method = "load",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Ljava/util/concurrent/CompletableFuture;thenCompose(Ljava/util/function/Function;)Ljava/util/concurrent/CompletableFuture;"))
    private static CompletableFuture<ItemAssetsLoader.Result> onItemAssetLoad(
            CompletableFuture<?> instance,
            Function<?, ?> function,
            Operation<CompletableFuture<ItemAssetsLoader.Result>> original,
            @Local(argsOnly = true) ResourceManager resourceManager,
            @Local(argsOnly = true) Executor executor) {
        CompletableFuture<ItemAssetsLoader.Result> future = original.call(instance, function);
        CompletableFuture<Map<Identifier, ItemAsset>> customLoadingAssets = CompletableFuture.supplyAsync(
                () -> {
                    Collection<Identifier> ids = RenderListener.getReloadingResources(resourceManager);
                    Map<Identifier, ItemAsset> autoAssets = new HashMap<>(ids.size());
                    for (Identifier id : ids) {
                        autoAssets.put(
                                id,
                                new ItemAsset(
                                        new BasicItemModel.Unbaked(id, new ArrayList<>()),
                                        new ItemAsset.Properties(true, true, 1.0F)));
                    }
                    return autoAssets;
                },
                executor);
        return future.thenCombineAsync(
                customLoadingAssets,
                (result, autoAssets) -> {
                    // other mods may have replaced the result with an immutable map
                    Map<Identifier, ItemAsset> contents = new HashMap<>(result.contents());
                    // do not override models that already exists
                    autoAssets.forEach(contents::putIfAbsent);
                    return new ItemAssetsLoader.Result(contents);
                },
                executor);
    }
}
