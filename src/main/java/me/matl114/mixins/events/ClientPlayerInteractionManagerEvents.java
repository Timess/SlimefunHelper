package me.matl114.mixins.events;

import com.llamalad7.mixinextras.injector.wrapmethod.WrapMethod;
import com.llamalad7.mixinextras.injector.wrapoperation.Operation;
import com.llamalad7.mixinextras.injector.wrapoperation.WrapOperation;
import com.llamalad7.mixinextras.sugar.Local;
import com.llamalad7.mixinextras.sugar.ref.LocalRef;
import java.util.ArrayDeque;
import java.util.Optional;
import me.matl114.accessors.access.PlayerInteractBlockC2SPacketAccess;
import me.matl114.accessors.events.ClientPlayerInteractionManagerAccess;
import me.matl114.accessors.events.PlayerEntityAccess;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.events.impl.RecipeClickableImpl;
import me.matl114.events.impl.SlotClickAction;
import me.matl114.events.impl.UseItem;
import me.matl114.events.impl.UseItemOnBlock;
import net.fabricmc.api.EnvType;
import net.fabricmc.api.Environment;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.client.network.ClientPlayerInteractionManager;
import net.minecraft.client.network.SequencedPacketCreator;
import net.minecraft.client.recipebook.ClientRecipeBook;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.entity.player.PlayerEntity;
import net.minecraft.item.BlockItem;
import net.minecraft.item.ItemPlacementContext;
import net.minecraft.item.ItemStack;
import net.minecraft.network.packet.Packet;
import net.minecraft.recipe.NetworkRecipeId;
import net.minecraft.screen.ScreenHandler;
import net.minecraft.screen.slot.SlotActionType;
import net.minecraft.stat.StatHandler;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;
import net.minecraft.util.PlayerInput;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.math.BlockPos;
import org.apache.commons.lang3.mutable.MutableBoolean;
import org.apache.commons.lang3.mutable.MutableObject;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Environment(EnvType.CLIENT)
@Mixin(ClientPlayerInteractionManager.class)
public abstract class ClientPlayerInteractionManagerEvents implements ClientPlayerInteractionManagerAccess {

    @Shadow
    @Final
    private MinecraftClient client;

    @Shadow
    public abstract ActionResult interactBlockInternal(ClientPlayerEntity player, Hand hand, BlockHitResult hitResult);

    @Shadow
    protected abstract Packet method_41929(Hand par1, PlayerEntity par2, MutableObject par3, int par4);

    @Inject(method = "clickRecipe", at = @At("HEAD"))
    public void onClickRecipe(int syncId, NetworkRecipeId recipeId, boolean craftAll, CallbackInfo ci) {
        Listener.getClickCraftingRecipe().broadcast(new RecipeClickableImpl(recipeId));
    }

    @Inject(
            method = "interactItem",
            at =
                    @At(
                            value = "INVOKE",
                            target = "Lnet/minecraft/client/network/ClientPlayerInteractionManager;syncSelectedSlot()V",
                            shift = At.Shift.BEFORE),
            cancellable = true)
    private void onCancelSend(PlayerEntity player, Hand hand, CallbackInfoReturnable<ActionResult> cir) {
        Event<UseItem> handEvent =
                new Event<>(new UseItem(ActionResult.PASS, hand, player.getStackInHand(hand)), true, false);
        Listener.getPrePlayerUseItem().handleValue(handEvent);
        if (handEvent.isCancelled()) {
            cir.setReturnValue(handEvent.context.actionResult());
        }
    }

    @WrapOperation(
            method = "interactItem",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayerInteractionManager;sendSequencedPacket(Lnet/minecraft/client/world/ClientWorld;Lnet/minecraft/client/network/SequencedPacketCreator;)V"))
    private void onInteractItemCapture(
            ClientPlayerInteractionManager instance,
            ClientWorld world,
            SequencedPacketCreator packetCreator,
            Operation<Void> original,
            @Local(argsOnly = true) Hand hand,
            @Local MutableObject<ActionResult> mutableObject) {
        ItemStack stackCopy = client.player.getStackInHand(hand).copy();
        original.call(instance, world, (SequencedPacketCreator) (seq) -> {
            var packet = packetCreator.predict(seq);
            ActionResult acc = mutableObject.getValue();
            Event<UseItem> eventResult = new Event<>(new UseItem(acc, hand, stackCopy), false, false);
            Listener.getPostPlayerUseItem().handleValue(eventResult);
            mutableObject.setValue(eventResult.context.actionResult());
            return packet;
        });
    }

    @Inject(method = "interactBlock", at = @At(value = "HEAD"), cancellable = true)
    public void onPreInteractBlock(
            ClientPlayerEntity player,
            Hand hand,
            BlockHitResult hitResult,
            CallbackInfoReturnable<ActionResult> cir,
            @Local(argsOnly = true) LocalRef<BlockHitResult> hand2) {
        ItemStack currentStack = player.getStackInHand(hand);
        Event<UseItemOnBlock> blockHitResultEvent = new Event<>(
                new UseItemOnBlock(hitResult, ActionResult.SUCCESS, Optional.empty(), hand, currentStack), true, false);
        Listener.getPrePlayerUseItemAtBlock().handleValue(blockHitResultEvent);
        if (blockHitResultEvent.isCancelled()) {
            cir.setReturnValue(blockHitResultEvent.context.actionResult());
        } else {
            BlockHitResult hitResult2 = blockHitResultEvent.context.hitResult();
            if (hitResult2 != hitResult) {
                hand2.set(hitResult2);
            }
        }
    }

    @Final
    @Unique
    private final ArrayDeque<MutableBoolean> lastInteractCaptureBlockPlace = new ArrayDeque<>(4);

    @WrapOperation(
            method = "interactBlock",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/client/network/ClientPlayerInteractionManager;sendSequencedPacket(Lnet/minecraft/client/world/ClientWorld;Lnet/minecraft/client/network/SequencedPacketCreator;)V"))
    private void onInteractBlockAction(
            ClientPlayerInteractionManager instance,
            ClientWorld world,
            SequencedPacketCreator packetCreator,
            Operation<Void> original,
            @Local(argsOnly = true) Hand hand,
            @Local(argsOnly = true) BlockHitResult hitResult,
            @Local MutableObject<ActionResult> actionResult) {
        ItemStack stackCopy = client.player.getStackInHand(hand).copy();
        MutableBoolean placeBlock = new MutableBoolean(false);
        ItemPlacementContext placementContext = new ItemPlacementContext(client.player, hand, stackCopy, hitResult);
        if (stackCopy.getItem() instanceof BlockItem blockItem) {
            ItemPlacementContext correctedContext = blockItem.getPlacementContext(placementContext);
            if (correctedContext != null) {
                placementContext = correctedContext;
            }
        }
        BlockPos predictingPlace = placementContext.getBlockPos();
        original.call(instance, world, (SequencedPacketCreator) (seq) -> {
            lastInteractCaptureBlockPlace.addLast(placeBlock);
            try {
                // predict() runs interactBlockInternal and BlockItem.place before the packet is sent.
                var packet = packetCreator.predict(seq);
                if (packet instanceof PlayerInteractBlockC2SPacketAccess access) {
                    access.setUseContext(new PlayerInteractBlockC2SPacketAccess.UseContext(
                            stackCopy,
                            actionResult.getValue(),
                            placeBlock.getValue()
                                            && actionResult.getValue().isAccepted()
                                            && stackCopy.getItem() instanceof BlockItem
                                    ? Optional.of(predictingPlace)
                                    : Optional.empty()));
                }
                return packet;
            } finally {
                lastInteractCaptureBlockPlace.removeLast();
            }
        });
        ActionResult acc = actionResult.getValue();
        Event<UseItemOnBlock> eventResult = new Event<>(
                new UseItemOnBlock(
                        hitResult,
                        acc,
                        placeBlock.getValue() ? Optional.of(predictingPlace) : Optional.empty(),
                        hand,
                        stackCopy),
                false,
                false);
        Listener.getPostPlayerUseItemOnBlock().handleValue(eventResult);
        actionResult.setValue(eventResult.context.actionResult());
    }

    @Inject(
            method = "interactBlockInternal",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/item/ItemStack;useOnBlock(Lnet/minecraft/item/ItemUsageContext;)Lnet/minecraft/util/ActionResult;"))
    private void onInteractBlockInternalCaptureBlockPlace(
            ClientPlayerEntity player, Hand hand, BlockHitResult hitResult, CallbackInfoReturnable<ActionResult> cir) {
        var re = lastInteractCaptureBlockPlace.peekLast();
        if (re != null) {
            re.setValue(true);
        }
    }
    // inject using wrapper to adapt CurrentServerHandler interface, and adapt viafabric
    @WrapMethod(method = "clickSlot")
    private void onClickSlotWrapper(
            int syncId,
            int slotId,
            int button,
            SlotActionType actionType,
            PlayerEntity player,
            Operation<Void> original) {
        ScreenHandler handler = player.currentScreenHandler;
        ScreenHandler realHandler = PlayerEntityAccess.of(player).getCurrentServerHandler();
        if (realHandler != handler && handler.syncId != syncId) {
            // fix with the right syncId
            // only fix mismatched, because outer might change currentScreenHandler to match the syncId
            player.currentScreenHandler = realHandler;
        } else {
            handler = null;
        }
        try {
            Event<SlotClickAction> eventClickSlot =
                    new Event<>(new SlotClickAction(actionType, syncId, slotId, button), true, false);
            Listener.getPreClickSlot().handleValue(eventClickSlot);
            if (eventClickSlot.isCancelled()) {
                return;
            }
            try {
                original.call(syncId, slotId, button, actionType, player);
            } finally {
                Listener.getPostClickSlot().broadcast(new SlotClickAction(actionType, syncId, slotId, button));
            }
        } finally {
            if (handler != null) {
                player.currentScreenHandler = handler;
            }
        }
    }

    @Inject(
            method =
                    "createPlayer(Lnet/minecraft/client/world/ClientWorld;Lnet/minecraft/stat/StatHandler;Lnet/minecraft/client/recipebook/ClientRecipeBook;Lnet/minecraft/util/PlayerInput;Z)Lnet/minecraft/client/network/ClientPlayerEntity;",
            at = @At("RETURN"))
    public void onCreatePlayer(
            ClientWorld world,
            StatHandler statHandler,
            ClientRecipeBook recipeBook,
            PlayerInput lastPlayerInput,
            boolean lastSprinting,
            CallbackInfoReturnable<ClientPlayerEntity> cir) {
        ClientPlayerEntity player = cir.getReturnValue();
        Listener.getPlayerInitConfiguration().broadcast(player);
    }

    public ActionResult simulateInteractBlock(Hand hand, BlockHitResult hitResult) {
        return this.interactBlockInternal(client.player, hand, hitResult);
    }

    public ActionResult simulateInteractItem(Hand hand) {
        MutableObject<ActionResult> resultMutableObject = new MutableObject<>(ActionResult.PASS);
        this.method_41929(hand, client.player, resultMutableObject, 0);
        return resultMutableObject.getValue();
    }
}
