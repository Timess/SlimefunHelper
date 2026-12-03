#!/usr/bin/env python3
# Test flow: Exercise EnchantHelper from placing its first anvil through auto-enchanting nine swords.
#   Setup: Ready Fabric dev client, local world with cheats, JsRunner, and enableExecuteJs=true.
#          prepare_case clears the area; temporarily set EnchantHelper's four auto-enchant flags and
#          sword template to setBestEnchantments; give 9 diamond swords, 5 anvils, and 9 books per
#          template enchantment in three placed shulker boxes with clear space above.
#   Steps: 1. Place/open the first anvil through AutoOpenScreen's anvil manager.
#          2. Every second add 100 XP points and poll sword enchantments, inventory anvils, nearby
#             anvil blocks, and screen handler for up to 240 seconds or a 60-second stall.
#          3. Restore every changed setting and template, then close the screen.
#   Pass: All 9 swords match the best sword template. Fail: Setup fails, time expires, or progress
#         stalls; report anvil item use and whether a replacement anvil was automatically reopened.

from __future__ import annotations

import argparse
import time

from sfh_test_common import (  # noqa: E402
    McpClient,
    add_common_arguments,
    cleanup_client,
    cmd,
    close_screen,
    diagnostic,
    ensure_in_world,
    execute_js_enabled,
    js,
    make_client,
    prepare_case,
)

SETTING_KEYS = {
    "enable": "slimefunhelper:Survival.EnchantHelper.settings.survival-inv-utils.enchant-helper.auto-enchant.enable",
    "auto-replenish": "slimefunhelper:Survival.EnchantHelper.settings.survival-inv-utils.enchant-helper.auto-enchant.auto-replenish",
    "auto-replenish-anvil": "slimefunhelper:Survival.EnchantHelper.settings.survival-inv-utils.enchant-helper.auto-enchant.auto-replenish-anvil",
    "auto-open": "slimefunhelper:Survival.EnchantHelper.settings.survival-inv-utils.enchant-helper.auto-enchant.auto-open",
}

# EnchantHelper.setBestEnchantments() sword entry, mirrored here to stock exactly nine books of each.
BEST_SWORD_ENCHANTMENTS = {
    "minecraft:sharpness": 5,
    "minecraft:looting": 3,
    "minecraft:fire_aspect": 2,
    "minecraft:sweeping_edge": 3,
    "minecraft:knockback": 2,
    "minecraft:unbreaking": 3,
    "minecraft:mending": 1,
}

ANVIL_BLOCKS = ("minecraft:anvil", "minecraft:chipped_anvil", "minecraft:damaged_anvil")
SHULKER_OFFSETS = ((2, 0), (-2, 0), (0, 2))
SCRIPT_SESSION = "sfh-test-auto-enchantment"

SNAPSHOT_TEMPLATES_JS = """
var sfhTemplateModule = Java.type('me.matl114.hacks.SurvivalTasks').getEnchantHelper();
var sfhTemplateRefs = sfhTemplateModule.templates();
var sfhTemplateSnapshot = [];
for (var i = 0; i < sfhTemplateRefs.size(); i++) {
    sfhTemplateSnapshot.push(sfhTemplateRefs.get(i).get());
}
true;
"""

SET_BEST_TEMPLATE_JS = """
var method = sfhTemplateModule.getClass().getDeclaredMethod('setBestEnchantments');
method.setAccessible(true);
method.invoke(sfhTemplateModule);
var template = sfhTemplateModule.swordTemplate.get().itemStack();
var helper = Java.type('net.minecraft.enchantment.EnchantmentHelper');
var entries = helper.getEnchantments(template).getEnchantmentEntries().iterator();
var enchantments = {};
while (entries.hasNext()) {
    var entry = entries.next();
    enchantments[String(entry.getKey().getIdAsString())] = entry.getIntValue();
}
enchantments;
"""

RESTORE_TEMPLATES_JS = """
for (var i = 0; i < sfhTemplateRefs.size(); i++) {
    sfhTemplateRefs.get(i).set(sfhTemplateSnapshot[i]);
}
true;
"""

STATE_JS = """
var player = mc.player;
var inventory = player.getInventory();
var itemRegistry = Java.type('net.minecraft.registry.Registries').ITEM;
var blockRegistry = Java.type('net.minecraft.registry.Registries').BLOCK;
var enchantmentHelper = Java.type('net.minecraft.enchantment.EnchantmentHelper');
var swords = [];
var anvilInventory = 0;
for (var slot = 0; slot < inventory.size(); slot++) {
    var stack = inventory.getStack(slot);
    if (stack.isEmpty()) continue;
    var itemId = String(itemRegistry.getId(stack.getItem()));
    if (itemId === 'minecraft:diamond_sword') {
        var component = enchantmentHelper.getEnchantments(stack);
        var entries = component.getEnchantmentEntries().iterator();
        var enchantments = {};
        while (entries.hasNext()) {
            var entry = entries.next();
            enchantments[String(entry.getKey().getIdAsString())] = entry.getIntValue();
        }
        swords.push({slot: slot, count: stack.getCount(), enchantments: enchantments});
    }
    if (itemId === 'minecraft:anvil') anvilInventory += stack.getCount();
}

var blocks = {
    'minecraft:anvil': 0,
    'minecraft:chipped_anvil': 0,
    'minecraft:damaged_anvil': 0
};
var shulkerBoxes = 0;
var origin = player.getBlockPos();
var BlockPos = Java.type('net.minecraft.util.math.BlockPos');
for (var dx = -6; dx <= 6; dx++) {
    for (var dy = -6; dy <= 6; dy++) {
        for (var dz = -6; dz <= 6; dz++) {
            var id = String(blockRegistry.getId(mc.world.getBlockState(
                new BlockPos(origin.getX() + dx, origin.getY() + dy, origin.getZ() + dz)
            ).getBlock()));
            if (Object.prototype.hasOwnProperty.call(blocks, id)) blocks[id]++;
            if (id === 'minecraft:shulker_box') shulkerBoxes++;
        }
    }
}
({
    swords: swords,
    anvil_inventory: anvilInventory,
    anvil_blocks: blocks,
    shulker_boxes: shulkerBoxes,
    screen_handler: player.currentScreenHandler.getClass().getSimpleName()
});
"""


def response_payload(result: object) -> dict:
    if not isinstance(result, dict):
        raise RuntimeError(f"Unexpected config response: {result!r}")
    payload = result.get("payload", result)
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected config payload: {payload!r}")
    return payload


def setting_value(payload: dict, key: str) -> object:
    namespace, path = key.split(":", 1)
    value: object = payload.get(namespace)
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise RuntimeError(f"Config setting not found: {key}")
        value = value[part]
    return value


def read_original_settings(client: McpClient) -> dict[str, bool]:
    result = client.call("config", request="GET_CONFIG", payload={})
    payload = response_payload(result)
    originals: dict[str, bool] = {}
    for name, key in SETTING_KEYS.items():
        value = setting_value(payload, key)
        if not isinstance(value, bool):
            raise RuntimeError(f"Expected boolean setting {name}, got {value!r}")
        originals[name] = value
    return originals


def write_settings(client: McpClient, values: dict[str, bool]) -> None:
    payload = {SETTING_KEYS[name]: value for name, value in values.items()}
    client.call("config", request="MODIFY_CONFIG", payload=payload)


def stack_with_enchantment(slot: int, enchantment: str, level: int) -> str:
    # 1.21.5+ ItemEnchantments codec is a plain id -> level map (no "levels" wrapper)
    components = '{"minecraft:stored_enchantments":{"' + enchantment + '":' + str(level) + "}}"
    return (
        "{Slot:"
        + str(slot)
        + 'b,id:"minecraft:enchanted_book",count:1,components:'
        + components
        + "}"
    )


def shulker_setblock_command(offset: tuple[int, int], books: list[tuple[str, int]]) -> str:
    x, z = offset
    entries = ",".join(stack_with_enchantment(slot, enchantment, level)
                        for slot, (enchantment, level) in enumerate(books))
    x_coord = f"~{x}" if x > 0 else f"~{x}"
    z_coord = f"~{z}" if z > 0 else f"~{z}"
    return f"/setblock {x_coord} ~ {z_coord} minecraft:shulker_box{{Items:[{entries}]}}"


def state_snapshot(client: McpClient) -> dict:
    state = js(client, STATE_JS)
    if not isinstance(state, dict):
        raise RuntimeError(f"Unexpected execute_js state result: {state!r}")
    return state


def block_total(state: dict) -> int:
    return sum(int(count) for count in state["anvil_blocks"].values())


def sword_counts(state: dict, target: dict[str, int]) -> tuple[int, int]:
    total = 0
    matched = 0
    for sword in state["swords"]:
        count = int(sword["count"])
        total += count
        if sword["enchantments"] == target:
            matched += count
    return total, matched


def progress_signature(state: dict) -> tuple:
    swords = tuple(
        (
            int(sword["slot"]),
            int(sword["count"]),
            tuple(sorted(sword["enchantments"].items())),
        )
        for sword in state["swords"]
    )
    blocks = tuple(sorted(state["anvil_blocks"].items()))
    return swords, int(state["anvil_inventory"]), blocks, state["screen_handler"]


def run_enchantment(client: McpClient, target: dict[str, int]) -> tuple[bool, dict]:
    before = state_snapshot(client)
    if int(before["shulker_boxes"]) != 3:
        raise RuntimeError(f"Expected 3 nearby book shulker boxes, found {before['shulker_boxes']}")
    if int(before["anvil_inventory"]) != 5:
        raise RuntimeError(f"Expected 5 inventory anvils before opening, found {before['anvil_inventory']}")
    sword_total, _ = sword_counts(before, target)
    if sword_total != 9:
        raise RuntimeError(f"Expected exactly 9 inventory diamond swords, found {sword_total}")
    if block_total(before) != 0:
        raise RuntimeError(f"Expected a clean area with no anvils, found {before['anvil_blocks']}")

    print("Opening the first anvil through AutoOpenScreen.getAnvilManager()", flush=True)
    accepted = js(
        client,
        "Java.type('me.matl114.hacks.modules.inv.AutoOpenScreen').INSTANCE"
        ".getAnvilManager().placeOrOpen(false, null, null, null); true",
    )
    if accepted is not True:
        raise RuntimeError(f"Anvil manager request was not submitted: {accepted!r}")

    deadline = time.monotonic() + 15
    opened_state = None
    while time.monotonic() < deadline:
        opened_state = state_snapshot(client)
        if opened_state["screen_handler"] == "AnvilScreenHandler":
            break
        time.sleep(0.1)
    if opened_state is None or opened_state["screen_handler"] != "AnvilScreenHandler":
        observed = None if opened_state is None else opened_state["screen_handler"]
        raise RuntimeError(f"Anvil screen did not open within 15 seconds; screen={observed}")

    if int(opened_state["anvil_inventory"]) != 4 or block_total(opened_state) != 1:
        raise RuntimeError(
            "Expected the manager to place one anvil from inventory; "
            f"inventory={opened_state['anvil_inventory']}, blocks={opened_state['anvil_blocks']}"
        )

    start = time.monotonic()
    last_change = start
    previous_signature = progress_signature(opened_state)
    previous_anvils = int(opened_state["anvil_inventory"])
    previous_blocks = dict(opened_state["anvil_blocks"])
    inventory_history = [(0.0, 5), (0.0, previous_anvils)]
    block_history = [(0.0, 0), (0.0, block_total(opened_state))]
    auto_reopened = False
    passed = False
    failure_reason = ""

    while True:
        poll_started = time.monotonic()
        elapsed = poll_started - start
        if elapsed >= 240:
            failure_reason = "240-second timeout"
            break

        # With no unit suffix Minecraft interprets this amount as XP points.
        client.call("chat", text="/xp add @s 100", waitMillis=0)
        state = state_snapshot(client)
        total_swords, matching_swords = sword_counts(state, target)
        anvil_inventory = int(state["anvil_inventory"])
        current_blocks = dict(state["anvil_blocks"])
        total_blocks = block_total(state)
        handler = state["screen_handler"]

        if anvil_inventory != previous_anvils:
            inventory_history.append((elapsed, anvil_inventory))
            if anvil_inventory < previous_anvils:
                # The first decrement was the initial placement; later decrements are replenishment items.
                if previous_anvils < 5 and handler == "AnvilScreenHandler" and matching_swords < 9:
                    auto_reopened = True
            previous_anvils = anvil_inventory

        if current_blocks != previous_blocks:
            block_history.append((elapsed, total_blocks))
            previous_blocks = current_blocks

        print(
            f"T+{elapsed:6.1f}s swords={matching_swords}/{total_swords} "
            f"anvils_inventory={anvil_inventory} nearby_anvils={current_blocks} "
            f"screen={handler} auto_reopened={auto_reopened}",
            flush=True,
        )

        signature = progress_signature(state)
        now = time.monotonic()
        if signature != previous_signature:
            last_change = now
            previous_signature = signature

        if total_swords == 9 and matching_swords == 9:
            passed = True
            break
        if now - start >= 240:
            failure_reason = "240-second timeout"
            break
        if now - last_change >= 60:
            failure_reason = "no observed state change for 60 seconds"
            break

        delay = 1.0 - (time.monotonic() - poll_started)
        if delay > 0:
            time.sleep(delay)

    final_state = state_snapshot(client)
    final_inventory = int(final_state["anvil_inventory"])
    anvils_used = 5 - final_inventory
    block_transitions = [f"{before_count}->{after_count}" for (_, before_count), (_, after_count)
                         in zip(block_history, block_history[1:])]
    inventory_transitions = [f"{count}" for _, count in inventory_history]
    print(
        "Anvils: "
        f"used/placed={anvils_used} of 5; inventory history={inventory_transitions}; "
        f"nearby block-count history={[count for _, count in block_history]}; "
        f"block-count transitions={block_transitions}",
        flush=True,
    )
    print(
        "Automatic anvil reopen after break: "
        f"{'YES' if auto_reopened else 'NO observed'}",
        flush=True,
    )
    if passed:
        print("PASS auto-enchantment: 9/9 diamond swords match the sword template", flush=True)
    else:
        print(f"FAIL auto-enchantment: {failure_reason}", flush=True)
    return passed, final_state


def main() -> int:
    parser = argparse.ArgumentParser(description="Run EnchantHelper auto-enchantment end to end")
    add_common_arguments(parser)
    args = parser.parse_args()

    client: McpClient | None = None
    original_settings: dict[str, bool] | None = None
    template_snapshot_taken = False
    passed = False
    failed = False

    try:
        client = make_client(args.url)
        client.wait_ready(timeout=60)
        if not execute_js_enabled():
            raise RuntimeError(
                'execute_js is disabled; set "enableExecuteJs": true in '
                "run/config/controller-mcp.json and restart the client"
            )

        selected_world = ensure_in_world(client, args.world)
        print(f"World: {selected_world or 'already connected'}", flush=True)
        prepare_case(client)
        cmd(client, "/fill ~-8 ~ ~-8 ~8 ~4 ~8 air")
        cmd(client, "/fill ~-8 ~-1 ~-8 ~8 ~-1 ~8 stone")

        original_settings = read_original_settings(client)
        write_settings(client, {name: True for name in SETTING_KEYS})

        js(client, SNAPSHOT_TEMPLATES_JS, session=SCRIPT_SESSION)
        template_snapshot_taken = True
        target = js(client, SET_BEST_TEMPLATE_JS, session=SCRIPT_SESSION)
        if target != BEST_SWORD_ENCHANTMENTS:
            raise RuntimeError(
                "setBestEnchantments produced an unexpected sword template: "
                f"expected {BEST_SWORD_ENCHANTMENTS}, got {target}"
            )

        cmd(client, "/xp set @s 0 levels")
        cmd(client, "/give @s minecraft:diamond_sword 9")
        cmd(client, "/give @s minecraft:anvil 5")

        books = [
            (enchantment, level)
            for enchantment, level in BEST_SWORD_ENCHANTMENTS.items()
            for _ in range(9)
        ]
        for index, offset in enumerate(SHULKER_OFFSETS):
            contents = books[index * 27:(index + 1) * 27]
            cmd(client, shulker_setblock_command(offset, contents))

        passed, _ = run_enchantment(client, target)
        if not passed:
            failed = True
    except Exception as exc:
        failed = True
        print(f"FAIL setup: {exc}; {diagnostic(client) if client is not None else 'client unavailable'}", flush=True)
    finally:
        if client is not None:
            if original_settings is not None:
                try:
                    write_settings(client, {name: False for name in SETTING_KEYS})
                except Exception as exc:
                    failed = True
                    print(f"FAIL cleanup disabling auto-enchant: {exc}", flush=True)

            try:
                close_screen(client)
            except Exception as exc:
                failed = True
                print(f"FAIL cleanup closing screen: {exc}", flush=True)

            if template_snapshot_taken:
                try:
                    js(client, RESTORE_TEMPLATES_JS, session=SCRIPT_SESSION)
                except Exception as exc:
                    failed = True
                    print(f"FAIL cleanup restoring templates: {exc}", flush=True)

            if original_settings is not None:
                try:
                    write_settings(client, original_settings)
                    print("Restored original auto-enchant settings", flush=True)
                except Exception as exc:
                    failed = True
                    print(f"FAIL cleanup restoring settings: {exc}", flush=True)

            try:
                cleanup_client(client)
            except Exception as exc:
                failed = True
                print(f"FAIL cleanup releasing client controls: {exc}", flush=True)

            try:
                client.call("execute_js", action="close", session=SCRIPT_SESSION)
            except Exception:
                pass

    return 0 if passed and not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
