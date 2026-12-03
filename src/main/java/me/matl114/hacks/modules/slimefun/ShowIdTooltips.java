package me.matl114.hacks.modules.slimefun;

import static me.matl114.utils.ItemStackUtils.*;

import java.util.List;
import me.matl114.events.Event;
import me.matl114.events.RenderListener;
import me.matl114.hacks.api.BaseModule;
import me.matl114.hacks.api.ModulePath;
import me.matl114.managers.Configs;
import me.matl114.managers.config.FlagRef;
import me.matl114.utils.ItemStackUtils;
import net.minecraft.item.ItemStack;
import net.minecraft.nbt.NbtCompound;
import net.minecraft.nbt.NbtInt;
import net.minecraft.nbt.NbtIntArray;
import net.minecraft.text.Text;
import net.minecraft.util.Formatting;

public class ShowIdTooltips extends BaseModule {
    public final ModulePath slimefunSettings = makePath(Configs.SLIMEFUN_CONFIG, "slimefun-settings");

    public ShowIdTooltips() {
        super("ShowIdTooltips");
        bindFlag(enable);
    }

    public final FlagRef enable = builder(slimefunSettings.add("enable-tooltips-display"), Boolean.class)
            .defaultValue(true)
            .build();

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(RenderListener.getTooltipShow(), this::onTooltips);
    }

    public void onTooltips(Event<List<Text>> event) {
        if (isActive()) {
            ItemStack stack = event.getArgs(0);

            final String id = ItemStackUtils.getSfId(stack);
            if (id == null) {
                return;
            }
            final List<Text> lore = event.context();
            // final Identifier identifier = Registries.ITEM.getId(this.getItem());
            boolean found = false;
            for (int i = 0; i < lore.size(); i++) {
                String line = lore.get(i).getString();
                if (("§9§oMinecraft").equals(line)) {
                    lore.set(i, SLIMEFUN_MODID);
                    found = true;
                }
            }
            if (!found) {
                lore.add(SLIMEFUN_MODID);
            }
            lore.add(Text.translatable(
                            "message.module.show-id-tooltips.slimefun-id",
                            Text.translatable("message.module.show-id-tooltips.value", id)
                                    .formatted(Formatting.GREEN))
                    .formatted(Formatting.GRAY));
            handleGCEInfo(id, stack, lore);
            handleCLTInfo(id, stack, lore);
        }
    }

    protected static final Text SLIMEFUN_MODID =
            Text.translatable("message.module.show-id-tooltips.slimefun-modid").formatted(Formatting.BLUE);

    protected static String GCE_CHICKEN_PATH = "geneticchickengineering:gce_pocket_chicken_dna";
    protected static char[] GCE_GENE_DISPLAY_L = new char[] {'b', 'c', 'd', 'f', 's', 'w'};
    protected static char[] GCE_GENE_DISPLAY_U = new char[] {'B', 'C', 'D', 'F', 'S', 'W'};

    public static void handleGCEInfo(String sfid, ItemStack stack, List<Text> lores) {
        if (sfid.startsWith("GCE_")) {
            if (stack != null && ItemStackUtils.hasCustomData(stack)) {
                try {
                    NbtCompound tag = getCustomDataReadOnly(stack);
                    if ((tag = getBukkitValue(tag)) != null
                            && tag.get(GCE_CHICKEN_PATH) instanceof NbtIntArray intArray) {
                        int[] dna = intArray.getIntArray();
                        int len = dna.length;
                        StringBuilder sb = new StringBuilder();
                        for (int i = 0; i < 6; i++) {
                            if (len > i && dna[i] == 0 || dna[i] == 1 || dna[i] == 3) {
                                sb.append(dna[i] % 2 == 0 ? GCE_GENE_DISPLAY_L[i] : GCE_GENE_DISPLAY_U[i])
                                        .append(dna[i] / 2 == 0 ? GCE_GENE_DISPLAY_L[i] : GCE_GENE_DISPLAY_U[i]);
                            } else {
                                sb.append("??");
                            }
                        }
                        lores.add(Text.translatable(
                                        "message.module.show-id-tooltips.genetic-engineering",
                                        Text.translatable("message.module.show-id-tooltips.value", sb.toString())
                                                .formatted(Formatting.DARK_PURPLE))
                                .formatted(Formatting.GRAY));
                    }
                } catch (Throwable e) {
                }
            }
        }
    }

    protected static final String CLT_SEED_PATH = "cultivation:seed_instance";
    protected static final String CLT_SEED_DROP_PATH = "cultivation:drop_rate";
    protected static final String CLT_SEED_GROWTH_PATH = "cultivation:growth_speed";
    protected static final String CLT_SEED_STRENGTH_PATH = "cultivation:strength";

    public static void handleCLTInfo(String sfid, ItemStack stack, List<Text> lores) {
        if (sfid.startsWith("CLT_PLANT")) {
            if (stack != null && ItemStackUtils.hasCustomData(stack)) {
                Text info = Text.translatable("message.module.show-id-tooltips.crop-info.empty")
                        .formatted(Formatting.GRAY);
                NbtCompound tag = getBukkitValueReadOnly(stack);
                if (tag != null) {
                    try {
                        if (tag.contains(CLT_SEED_PATH)) {
                            if (tag.get(CLT_SEED_PATH) instanceof NbtCompound nbt) {

                                int level = nbt.get(CLT_SEED_DROP_PATH) instanceof NbtInt it ? it.intValue() : 0;
                                int speed = nbt.get(CLT_SEED_GROWTH_PATH) instanceof NbtInt it ? it.intValue() : 0;
                                int strength = nbt.get(CLT_SEED_STRENGTH_PATH) instanceof NbtInt it ? it.intValue() : 0;
                                info = Text.translatable(
                                                "message.module.show-id-tooltips.crop-info.values",
                                                Text.translatable(
                                                                "message.module.show-id-tooltips.crop-info.level",
                                                                Text.translatable(
                                                                                "message.module.show-id-tooltips.value",
                                                                                level)
                                                                        .formatted(Formatting.GRAY))
                                                        .formatted(Formatting.YELLOW),
                                                Text.translatable(
                                                                "message.module.show-id-tooltips.crop-info.speed",
                                                                Text.translatable(
                                                                                "message.module.show-id-tooltips.value",
                                                                                speed)
                                                                        .formatted(Formatting.GRAY))
                                                        .formatted(Formatting.YELLOW),
                                                Text.translatable(
                                                                "message.module.show-id-tooltips.crop-info.strength",
                                                                Text.translatable(
                                                                                "message.module.show-id-tooltips.value",
                                                                                strength)
                                                                        .formatted(Formatting.GRAY))
                                                        .formatted(Formatting.YELLOW))
                                        .formatted(Formatting.GRAY);
                            }

                        } else {
                            info = Text.translatable(
                                            "message.module.show-id-tooltips.crop-info.status",
                                            Text.translatable(
                                                            "message.module.show-id-tooltips.crop-info.not-initialized")
                                                    .formatted(Formatting.RED))
                                    .formatted(Formatting.GRAY);
                        }
                    } catch (Throwable e) {
                        info = Text.translatable(
                                        "message.module.show-id-tooltips.crop-info.status",
                                        Text.translatable("message.module.show-id-tooltips.crop-info.error")
                                                .formatted(Formatting.RED))
                                .formatted(Formatting.GRAY);
                    }
                } else {
                    info = Text.translatable("message.module.show-id-tooltips.crop-info.empty")
                            .formatted(Formatting.GRAY);
                }
                lores.add(info);
            }
        }
    }
}
