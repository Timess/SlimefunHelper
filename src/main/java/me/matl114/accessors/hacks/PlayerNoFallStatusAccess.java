package me.matl114.accessors.hacks;

import javax.annotation.Nonnull;
import net.minecraft.client.network.ClientPlayerEntity;

public interface PlayerNoFallStatusAccess {

    @Nonnull
    public static PlayerNoFallStatusAccess of(@Nonnull ClientPlayerEntity player) {
        return (PlayerNoFallStatusAccess) player;
    }

    public boolean isForceNoFall();

    public void setForceNoFall(boolean fall);
}
