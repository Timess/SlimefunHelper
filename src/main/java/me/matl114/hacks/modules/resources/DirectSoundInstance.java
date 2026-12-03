package me.matl114.hacks.modules.resources;

import net.fabricmc.api.EnvType;
import net.fabricmc.api.Environment;
import net.minecraft.client.sound.PositionedSoundInstance;
import net.minecraft.client.sound.Sound;
import net.minecraft.client.sound.SoundInstance;
import net.minecraft.client.sound.SoundManager;
import net.minecraft.client.sound.WeightedSoundSet;
import net.minecraft.sound.SoundCategory;
import net.minecraft.util.Identifier;
import net.minecraft.util.math.floatprovider.ConstantFloatProvider;
import net.minecraft.util.math.random.Random;

/** A SoundInstance whose file mapping does not come from sounds.json. */
@Environment(EnvType.CLIENT)
public final class DirectSoundInstance extends PositionedSoundInstance {
    private final WeightedSoundSet soundSet;

    public DirectSoundInstance(
            Identifier id,
            SoundCategory category,
            float volume,
            float pitch,
            Random random,
            boolean repeat,
            int repeatDelay,
            SoundInstance.AttenuationType attenuationType,
            double x,
            double y,
            double z,
            boolean relative,
            boolean streamed,
            boolean preload,
            int attenuationDistance) {
        super(id, category, volume, pitch, random, repeat, repeatDelay, attenuationType, x, y, z, relative);
        this.soundSet = new WeightedSoundSet(id, null);
        Sound directSound = new Sound(
                id,
                ConstantFloatProvider.create(1.0F),
                ConstantFloatProvider.create(1.0F),
                1,
                Sound.RegistrationType.FILE,
                streamed,
                preload,
                attenuationDistance);
        this.soundSet.add(directSound);
        this.sound = directSound;
    }

    public static DirectSoundInstance ui(Identifier fileId) {
        Identifier id = Sound.FINDER.toResourceId(fileId);
        return new DirectSoundInstance(
                id,
                SoundCategory.MASTER,
                1.0F,
                1.0F,
                SoundInstance.createRandom(),
                false,
                0,
                SoundInstance.AttenuationType.NONE,
                0.0,
                0.0,
                0.0,
                true,
                false,
                false,
                16);
    }

    @Override
    public WeightedSoundSet getSoundSet(SoundManager soundManager) {
        this.sound = soundSet.getSound(random);
        return soundSet;
    }
}
