package me.matl114.accessors.events;

import net.minecraft.entity.player.PlayerEntity;
import net.minecraft.screen.ScreenHandler;

public interface PlayerEntityAccess<T extends PlayerEntity> extends LivingEntityAccess<T> {
    default ScreenHandler getCurrentServerHandler() {
        return ((PlayerEntity) this).currentScreenHandler;
    }

    public static PlayerEntityAccess of(PlayerEntity player) {
        return (PlayerEntityAccess) player;
    }
}
