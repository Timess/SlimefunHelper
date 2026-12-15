package me.matl114.accessors.events;

import net.minecraft.client.network.ClientPlayerInteractionManager;
import net.minecraft.util.ActionResult;
import net.minecraft.util.Hand;
import net.minecraft.util.hit.BlockHitResult;

public interface ClientPlayerInteractionManagerAccess {
    public ActionResult simulateInteractBlock(Hand hand, BlockHitResult hitResult);

    public ActionResult simulateInteractItem(Hand hand);

    public static ClientPlayerInteractionManagerAccess of(ClientPlayerInteractionManager m) {
        return (ClientPlayerInteractionManagerAccess) (ClientPlayerInteractionManager) m;
    }
}
