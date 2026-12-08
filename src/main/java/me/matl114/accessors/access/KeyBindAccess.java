package me.matl114.accessors.access;

import net.minecraft.client.option.KeyBinding;
import net.minecraft.client.util.InputUtil;

public interface KeyBindAccess {
    public void resetKeyState();

    InputUtil.Key getBoundKey();

    static KeyBindAccess of(KeyBinding keyBinding) {
        return (KeyBindAccess) keyBinding;
    }
}
