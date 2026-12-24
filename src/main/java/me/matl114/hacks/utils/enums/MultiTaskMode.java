package me.matl114.hacks.utils.enums;

import me.matl114.managers.config.ConfigEnum;
import net.minecraft.client.network.ClientPlayerEntity;

/** What a module does when its action meets the player using an item (eating, a spear, a bow, ...). */
public enum MultiTaskMode implements ConfigEnum {
    /** Act while using an item. */
    ALLOW_MULTITASK,
    /** Do not act while using an item. */
    REJECT_MULTITASK;

    @Override
    public String getConfigEnumType() {
        return "multitask_mode";
    }

    public boolean isMultiTask(ClientPlayerEntity player) {
        return switch (this) {
            case ALLOW_MULTITASK -> false;
                //            case ABORT_USING -> {
                //                if (player.isUsingItem()) {
                //                    MinecraftClient mc = MinecraftClient.getInstance();
                //                    if (mc.interactionManager != null) {
                //                        mc.interactionManager.stopUsingItem(player);
                //                    } else {
                //                        player.stopUsingItem();
                //                    }
                //                }
                //                yield false;
                //            }
            case REJECT_MULTITASK -> player.isUsingItem();
        };
    }
}
