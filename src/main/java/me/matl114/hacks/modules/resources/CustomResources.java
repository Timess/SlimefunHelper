package me.matl114.hacks.modules.resources;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Set;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Consumer;
import me.matl114.SlimefunHelper;
import me.matl114.events.RenderListener;
import me.matl114.gui.basic.DrawableWidget;
import me.matl114.gui.interfaces.ElementFactory;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.utils.config.AssetPath;
import me.matl114.utils.Debug;
import me.matl114.utils.commands.commandGroup.AbstractMainCommand;
import me.matl114.utils.commands.commandGroup.CommandContext;
import me.matl114.utils.commands.commandGroup.SubCommand;
import me.matl114.utils.commands.commandGroup.TreeSubCommand;
import me.matl114.utils.commands.params.SimpleCommandArgs;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.sound.AbstractSoundInstance;
import net.minecraft.client.sound.Sound;
import net.minecraft.client.sound.SoundInstance;
import net.minecraft.client.sound.SoundManager;
import net.minecraft.client.sound.Source;
import net.minecraft.client.sound.WeightedSoundSet;
import net.minecraft.sound.SoundCategory;
import net.minecraft.text.Text;
import net.minecraft.util.Formatting;
import net.minecraft.util.Identifier;
import net.minecraft.util.InvalidIdentifierException;
import net.minecraft.util.Util;
import net.minecraft.util.math.floatprovider.ConstantFloatProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class CustomResources extends BaseModule {
    private static final Logger LOGGER = LoggerFactory.getLogger(CustomResources.class);
    private static final Set<Identifier> LOGGED_PRELOADS = ConcurrentHashMap.newKeySet();
    private static final Set<Identifier> LOGGED_FAILURES = ConcurrentHashMap.newKeySet();
    private static final Set<Identifier> LOGGED_MISSING = ConcurrentHashMap.newKeySet();

    // Set this when the separate resource repository is created.
    private static final String GITHUB_REPOSITORY_URL = "";
    private static final String GITHUB_REPOSITORY_BRANCH = "main";

    public static CustomResources INSTANCE;

    public CustomResources() {
        super("Resources");
    }

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(RenderListener.getSoundApply(), this::onSoundManagerReload);
        registerAsSubCommand("assets", AssetsCommand::new);
    }

    public Path getAssetsDirectory() {
        return AssetPath.assetsRoot();
    }

    @Override
    public void addCustomWidgets(
            Consumer<DrawableWidget> acceptor, int dx, int dy, int dblank, ElementFactory factory) {
        super.addCustomWidgets(acceptor, dx, dy, dblank, factory);
        Path assetsDirectory = getAssetsDirectory();
        try {
            Files.createDirectories(assetsDirectory);
        } catch (IOException exception) {
            Debug.chat(Text.literal("Unable to show SlimefunHelper assets tree: " + exception.getMessage())
                    .formatted(Formatting.RED));
            return;
        }
        acceptor.accept(factory.createFileTree(assetsDirectory.toFile(), 0, dblank, dx, 240));
    }

    /** Preloads any resource the active Minecraft sound loader can decode. */
    public static boolean preloadSound(AssetPath asset) {
        return preloadSound(asset, null);
    }

    public static boolean preloadSound(AssetPath asset, Consumer<Throwable> onLoadFailure) {
        if (asset == null || asset.isEmpty()) return false;

        Identifier fileId = asset.id();
        MinecraftClient client = MinecraftClient.getInstance();
        var resource = client.getResourceManager().getResource(fileId);
        if (resource.isEmpty()) {
            if (LOGGED_MISSING.add(fileId)) {
                LOGGER.warn("Audio resource {} is not present in the active resource manager", fileId);
            }
            return false;
        }

        SoundManager soundManager = client.getSoundManager();
        soundManager.soundResources.put(fileId, resource.get());
        var loader = soundManager.soundSystem.soundLoader;
        loader.loadStatic(fileId).whenComplete((sound, error) -> {
            if (error == null) {
                if (LOGGED_PRELOADS.add(fileId)) {
                    LOGGER.info("Preloaded audio resource {}", fileId);
                }
                return;
            }

            Throwable cause = unwrap(error);
            if (LOGGED_FAILURES.add(fileId)) {
                LOGGER.warn("Unable to decode audio resource {} (unsupported or invalid audio format)", fileId, cause);
            }
            if (onLoadFailure != null) {
                client.execute(() -> onLoadFailure.accept(cause));
            }
        });
        return true;
    }

    /** Plays a resource using its full identifier as the sound location, regardless of its path or suffix. */
    public static boolean playSound(AssetPath asset) {
        return playSound(asset, null);
    }

    public static boolean playSound(AssetPath asset, Consumer<Throwable> onLoadFailure) {
        return playSoundInstance(asset, onLoadFailure) != null;
    }

    public static SoundInstance playSoundInstance(AssetPath asset, Consumer<Throwable> onLoadFailure) {
        if (!preloadSound(asset, onLoadFailure)) return null;
        MinecraftClient client = MinecraftClient.getInstance();
        AssetSoundInstance sound = new AssetSoundInstance(asset.id(), false, false);
        client.getSoundManager().play(sound);
        return sound;
    }

    public static SoundInstance playStreamingLoop(AssetPath asset) {
        if (asset == null || asset.isEmpty()) return null;
        MinecraftClient client = MinecraftClient.getInstance();
        var resource = client.getResourceManager().getResource(asset.id());
        if (resource.isEmpty()) {
            if (LOGGED_MISSING.add(asset.id())) {
                LOGGER.warn("Audio resource {} is not present in the active resource manager", asset.id());
            }
            return null;
        }

        client.getSoundManager().soundResources.put(asset.id(), resource.get());
        AssetSoundInstance sound = new AssetSoundInstance(asset.id(), true, true);
        client.getSoundManager().play(sound);
        return sound;
    }

    /** Stops only this playback instance. */
    public static void stopSound(SoundInstance sound) {
        if (sound == null) return;
        var soundManager = MinecraftClient.getInstance().getSoundManager();
        var soundSystem = soundManager.soundSystem;
        soundSystem.soundStartTicks.remove(sound);
        soundManager.stop(sound);
    }

    public static boolean isPlayingOrScheduled(SoundInstance sound) {
        if (sound == null) return false;
        var soundManager = MinecraftClient.getInstance().getSoundManager();
        var soundSystem = soundManager.soundSystem;
        return soundManager.isPlaying(sound) || soundSystem.soundStartTicks.containsKey(sound);
    }

    public static void pauseSound(SoundInstance sound) {
        if (sound == null) return;
        var soundManager = MinecraftClient.getInstance().getSoundManager();
        var soundSystem = soundManager.soundSystem;
        var source = soundSystem.sources.get(sound);
        if (source != null) source.run(Source::pause);
    }

    public static void resumeSound(SoundInstance sound) {
        if (sound == null) return;
        var soundManager = MinecraftClient.getInstance().getSoundManager();
        var soundSystem = soundManager.soundSystem;
        var source = soundSystem.sources.get(sound);
        if (source != null) source.run(Source::resume);
    }

    public void onSoundManagerReload() {
        LOGGED_PRELOADS.clear();
        LOGGED_FAILURES.clear();
        LOGGED_MISSING.clear();
    }

    private void playSoundCommand(String input) {
        try {
            Identifier id = input.contains(":") ? Identifier.of(input) : Identifier.of(SlimefunHelper.MOD_ID, input);
            if (playSound(
                    new AssetPath(id),
                    error -> Debug.chat(Text.literal("Unable to play audio resource " + id + ": " + error.getMessage())
                            .formatted(Formatting.RED)))) {
                Debug.chat(Text.literal("Queued audio resource " + id).formatted(Formatting.GREEN));
            } else {
                Debug.chat(Text.literal("Audio resource is empty or missing: " + id)
                        .formatted(Formatting.RED));
            }
        } catch (IllegalArgumentException | InvalidIdentifierException exception) {
            Debug.chat(Text.literal("Invalid local sound path: " + input).formatted(Formatting.RED));
        }
    }

    private static Throwable unwrap(Throwable error) {
        Throwable cause = error;
        while (cause instanceof CompletionException && cause.getCause() != null) {
            cause = cause.getCause();
        }
        return cause;
    }

    private static final class AssetSoundInstance extends AbstractSoundInstance {
        private final WeightedSoundSet soundSet;

        private AssetSoundInstance(Identifier resourceId, boolean streamed, boolean repeat) {
            super(resourceId, SoundCategory.MASTER, SoundInstance.createRandom());
            this.volume = 0.25F;
            this.attenuationType = SoundInstance.AttenuationType.NONE;
            this.relative = true;
            this.repeat = repeat;

            Sound assetSound = new AssetSound(resourceId, streamed);
            this.sound = assetSound;
            this.soundSet = new WeightedSoundSet(resourceId, null);
            this.soundSet.add(assetSound);
        }

        @Override
        public WeightedSoundSet getSoundSet(SoundManager soundManager) {
            return soundSet;
        }
    }

    private static final class AssetSound extends Sound {
        private final Identifier resourceId;

        private AssetSound(Identifier resourceId, boolean streamed) {
            super(
                    resourceId,
                    ConstantFloatProvider.create(1.0F),
                    ConstantFloatProvider.create(1.0F),
                    1,
                    RegistrationType.FILE,
                    streamed,
                    false,
                    16);
            this.resourceId = resourceId;
        }

        @Override
        public Identifier getLocation() {
            return resourceId;
        }
    }

    private void openAssetsFolder() {
        Path assetsDirectory = getAssetsDirectory();
        try {
            Files.createDirectories(assetsDirectory);
            Util.getOperatingSystem().open(assetsDirectory);
            Debug.chat(Text.literal("Opened SlimefunHelper assets folder").formatted(Formatting.GREEN));
        } catch (IOException exception) {
            Debug.chat(Text.literal("Unable to open SlimefunHelper assets folder: " + exception.getMessage())
                    .formatted(Formatting.RED));
        }
    }

    private final class AssetsCommand extends AbstractMainCommand {
        private final TreeSubCommand main = mainBuilder().name("").build();

        {
            main.subBuilder(SubCommand.taskBuilder())
                    .name("openfolder")
                    .post(command -> command.executor(CommandContext.run(CustomResources.this::openAssetsFolder)))
                    .complete()
                    .subBuilder(SubCommand.taskBuilder())
                    .name("reload")
                    .post(command -> command.executor(CommandContext.run(CustomResources.this::reloadAssets)))
                    .complete()
                    .subBuilder(SubCommand.taskBuilder())
                    .name("play")
                    .arg(SimpleCommandArgs.argumentBuilder().name("path").build())
                    .post(command -> command.executor(CommandContext.run(
                            args -> CustomResources.this.playSoundCommand(args.nextNonnullString()))))
                    .complete();
        }
    }

    private void reloadAssets() {
        MinecraftClient.getInstance().reloadResources();
    }
}
