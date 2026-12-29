package me.matl114.events.impl;

import java.util.Objects;
import javax.annotation.Nonnull;

public record ItemModel(@Nonnull net.minecraft.client.render.item.model.ItemModel itemModel) {
    public ItemModel {
        Objects.requireNonNull(itemModel, "itemModel");
    }
}
