package me.matl114.events.impl;

import javax.annotation.Nullable;
import net.minecraft.world.World;

/** 离开当前世界：断线、进入 reconfiguration、切换维度三者之一。 */
public interface LeaveWorld {
    /** 离开的世界，可能为 null。 */
    @Nullable
    World oldWorld();

    boolean isDisconnect();

    boolean isReconfiguration();

    boolean isDimensionChange();

    static LeaveWorld disconnect(@Nullable World oldWorld) {
        return new Impl(oldWorld, true, false, false);
    }

    static LeaveWorld reconfiguration(@Nullable World oldWorld) {
        return new Impl(oldWorld, false, true, false);
    }

    static LeaveWorld dimensionChange(@Nullable World oldWorld) {
        return new Impl(oldWorld, false, false, true);
    }

    record Impl(@Nullable World oldWorld, boolean isDisconnect, boolean isReconfiguration, boolean isDimensionChange)
            implements LeaveWorld {}
}
