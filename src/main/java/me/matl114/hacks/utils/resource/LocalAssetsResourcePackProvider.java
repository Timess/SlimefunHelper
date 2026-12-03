package me.matl114.hacks.utils.resource;

import java.io.IOException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Optional;
import java.util.function.Consumer;
import me.matl114.SlimefunHelper;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.resource.DirectoryResourcePack;
import net.minecraft.resource.ResourcePack;
import net.minecraft.resource.ResourcePackCompatibility;
import net.minecraft.resource.ResourcePackInfo;
import net.minecraft.resource.ResourcePackPosition;
import net.minecraft.resource.ResourcePackProfile;
import net.minecraft.resource.ResourcePackProvider;
import net.minecraft.resource.ResourcePackSource;
import net.minecraft.resource.ResourceType;
import net.minecraft.resource.featuretoggle.FeatureSet;
import net.minecraft.text.Text;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Supplies the on-disk SlimefunHelper resource root as a vanilla pack. */
public final class LocalAssetsResourcePackProvider implements ResourcePackProvider {
    public static final String PACK_ID = "slimefunhelper-local-assets";
    private static final String DEFAULT_NAMESPACE = SlimefunHelper.MOD_ID;
    private static final Logger LOGGER = LoggerFactory.getLogger(LocalAssetsResourcePackProvider.class);
    private static final ResourcePackPosition POSITION =
            new ResourcePackPosition(true, ResourcePackProfile.InsertionPosition.BOTTOM, true);
    private final Path root;

    public LocalAssetsResourcePackProvider(Path gameDirectory) {
        this.root = gameDirectory.resolve(SlimefunHelper.MOD_ID);
    }

    @Override
    public void register(Consumer<ResourcePackProfile> profileAdder) {
        Path assetsRoot = root.resolve(ResourceType.CLIENT_RESOURCES.getDirectory());
        try {
            Files.createDirectories(assetsRoot);
        } catch (IOException exception) {
            LOGGER.warn("Unable to create local resource directory {}", root, exception);
            return;
        }
        copyBundledCustomAssets(assetsRoot);

        ResourcePackInfo info = new ResourcePackInfo(
                PACK_ID, Text.literal("SlimefunHelper local assets"), ResourcePackSource.NONE, Optional.empty());
        ResourcePackProfile.PackFactory factory = new ResourcePackProfile.PackFactory() {
            @Override
            public ResourcePack open(ResourcePackInfo ignored) {
                return new DirectoryResourcePack(info, root);
            }

            @Override
            public ResourcePack openWithOverlays(
                    ResourcePackInfo ignored, ResourcePackProfile.Metadata ignoredMetadata) {
                return open(info);
            }
        };
        ResourcePackProfile.Metadata metadata = new ResourcePackProfile.Metadata(
                Text.literal("Files in the Minecraft game directory"),
                ResourcePackCompatibility.COMPATIBLE,
                FeatureSet.empty(),
                List.of());
        profileAdder.accept(new ResourcePackProfile(info, factory, metadata, POSITION));
    }

    private static void copyBundledCustomAssets(Path assetsRoot) {
        FabricLoader.getInstance().getModContainer(DEFAULT_NAMESPACE).ifPresent(container -> {
            for (Path modRoot : container.getRootPaths()) {
                Path bundledAssets = modRoot.resolve("assets").resolve(DEFAULT_NAMESPACE);
                if (!Files.isDirectory(bundledAssets)) continue;
                try (var categories = Files.list(bundledAssets)) {
                    for (Path category : categories.filter(Files::isDirectory).toList()) {
                        Path custom = category.resolve("custom");
                        if (!Files.isDirectory(custom)) continue;
                        try (var files = Files.walk(custom)) {
                            for (Path source :
                                    files.filter(Files::isRegularFile).toList()) {
                                Path destination = assetsRoot
                                        .resolve(DEFAULT_NAMESPACE)
                                        .resolve(category.getFileName().toString())
                                        .resolve("custom")
                                        .resolve(custom.relativize(source).toString());
                                try {
                                    Files.createDirectories(destination.getParent());
                                    Files.copy(source, destination);
                                } catch (FileAlreadyExistsException ignored) {
                                    // User-supplied assets always take precedence.
                                } catch (IOException exception) {
                                    LOGGER.warn(
                                            "Unable to copy bundled asset {} to {}", source, destination, exception);
                                }
                            }
                        }
                    }
                } catch (IOException exception) {
                    LOGGER.warn("Unable to inspect bundled assets in {}", bundledAssets, exception);
                }
            }
        });
    }
}
