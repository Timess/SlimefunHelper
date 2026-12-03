package me.matl114.hacks.utils.config;

import java.util.*;
import java.util.function.Predicate;
import java.util.regex.Pattern;
import me.matl114.managers.config.*;
import me.matl114.utils.ChatUtils;
import net.minecraft.entity.EntityType;
import net.minecraft.entity.SpawnGroup;
import net.minecraft.registry.Registries;
import net.minecraft.text.Text;

public class EntityTypeRegex extends RegistryRegex<EntityType<?>>
        implements Predicate<EntityType<?>>, NBTParsable<RegistryRegex<EntityType<?>>> {

    public EntityTypeRegex(Regex regex) {
        super(regex, Registries.ENTITY_TYPE);
    }

    public static final NBTType<EntityTypeRegex> TYPE = new NBTType<>(
            "entitytyperegex",
            Regex.TYPE.typeCodec().xmap(EntityTypeRegex::new, EntityTypeRegex::getParent),
            RegistryRegex::createTextEditWidget,
            new EntityTypeRegex(Regex.EMPTY));

    @Override
    public <W extends RegistryRegex<EntityType<?>>> W withParent(Regex parent) {
        return (W) new EntityTypeRegex(parent);
    }

    @Override
    public NBTType<RegistryRegex<EntityType<?>>> type() {
        return TYPE.cast();
    }

    public Set<EntityType<?>> getFilterValue() {
        if (filterEntry == null) {
            filterEntry = new LinkedHashSet<>();
            parseEntityWhiteList(parent.regex(), filterEntry);
        }
        return filterEntry;
    }

    private static void parseEntityWhiteList(String value, Set<EntityType<?>> collection) {
        collection.clear();
        try {
            for (net.minecraft.entity.EntityType<?> entityType : Registries.ENTITY_TYPE) {
                if (Pattern.matches(
                        value, Registries.ENTITY_TYPE.getId(entityType).getPath())) {
                    collection.add(entityType);
                }
            }
            if (Pattern.matches(value, "animal")) {
                for (net.minecraft.entity.EntityType<?> entityType : Registries.ENTITY_TYPE) {
                    if (entityType.getSpawnGroup() == SpawnGroup.CREATURE) {
                        collection.add(entityType);
                    }
                }
            }
            if (Pattern.matches(value, "monster")) {
                for (net.minecraft.entity.EntityType<?> entityType : Registries.ENTITY_TYPE) {
                    if (entityType.getSpawnGroup() == SpawnGroup.MONSTER) {
                        if (!(entityType == EntityType.ZOMBIFIED_PIGLIN)
                                && !(entityType == net.minecraft.entity.EntityType.ENDERMAN)) {
                            collection.add(entityType);
                        }
                    }
                }
            }
            // feat: add spawn group flag
            for (SpawnGroup group : SpawnGroup.values()) {
                if (group != SpawnGroup.MONSTER && Pattern.matches(value, group.getName())) {
                    for (net.minecraft.entity.EntityType<?> entityType : Registries.ENTITY_TYPE) {
                        if (entityType.getSpawnGroup() == group) {
                            collection.add(entityType);
                        }
                    }
                }
            }
            if (Pattern.matches(value, "living_entity")) {
                for (EntityType<?> entityType : Registries.ENTITY_TYPE) {
                    if (entityType.getSpawnGroup() != SpawnGroup.MISC) {
                        collection.add(entityType);
                    }
                }
            }
            var iter = collection.iterator();
            while (iter.hasNext()) {
                EntityType<?> entityType = iter.next();
                if (!Pattern.matches(
                                value, Registries.ENTITY_TYPE.getId(entityType).getPath())
                        && Pattern.matches(
                                value,
                                "!" + Registries.ENTITY_TYPE.getId(entityType).getPath())) {
                    iter.remove();
                }
            }
        } catch (Throwable valuePatternError) {
            collection.clear();
        }
        // Debug.info("Using whitelist",set);

    }

    @Override
    public <W> Optional<RegistryRegex<EntityType<?>>> tryTypeConvert(Ref<W> ref) {
        if (ref instanceof NBTRef<?> nbtType) {
            String nbtTypeName = nbtType.enumType;
            if (Objects.equals(nbtTypeName, RegistryRegex.TYPE.typeName())) {
                NBTParsable.registerNBTType(RegistryRegex.TYPE);
                var regex = nbtType.get();
                if (regex instanceof RegistryRegex regg && regg.registry == Registries.ENTITY_TYPE) {
                    return Optional.of(new EntityTypeRegex(regg.parent));
                }
            } else {
                return Optional.empty();
            }
        } else if (ref instanceof StringRef stringRef) {
            var regex = this.parent.tryTypeConvert(stringRef);
            if (regex.isPresent()) {
                return Optional.of(new EntityTypeRegex(regex.get()));
            }
        }
        return super.tryTypeConvert(ref);
    }

    @Override
    public List<Text> getRules() {
        return ChatUtils.parseTooltipsTranslation("widget.nbt-parsable.entity-type-regex.rules.tooltips", "");
    }
}
