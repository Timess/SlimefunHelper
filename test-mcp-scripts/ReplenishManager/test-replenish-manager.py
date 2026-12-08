#!/usr/bin/env python3
# Test flow: Drive a standalone ReplenishManager through tight-slot edge cases:
#            1. find_item_tight_slots  - FindItemTask requests 65 items with only 2 empty slots; expect 64
#               delivered and 1 empty slot kept so the shulker box is picked up and returned.
#            2. replenish_tight_slots  - ReplenishTask requests 65 items with only 2 empty slots; same checks.
#            3. find_item_fills_backpack - Hotbar slots 5-8 and main slots 18-35 empty (empties on both sides of
#               quick move's hotbar-first fill order), a box of 27 stacks and a request far above the room;
#               FindItemTask must fill every empty slot but the one the box comes back into (21 stacks).
#            4. replenish_fills_backpack - Same layout with a box of 27 stacks of duration-3 rockets;
#               ReplenishTask (firework template) must also deliver 21 stacks.
#            5. xp_mending_tight_slots - XpMendingTask repairs 1 damaged pickaxe with plenty of XP in the ender
#               chest while leaving only 2 empty slots; expect full repair and leftover bottles returned.
#            6. custom_data_firework_xp - Box items carry extra custom_data (as a ViaVersion translation leaves);
#               ReplenishTask (firework template, duration 3) supplies 64 rockets and XpMendingTask repairs the
#               pickaxe from the tagged bottles; expect the tagged items matched and leftover bottles returned.
#            7. xp_mending_hands - The selected slot holds a damaged Mending sword and the off hand a damaged Mending
#               shield, neither a target; the target pickaxe is in the main inventory. Expect the XP need to ignore
#               both, the pickaxe repaired, sword and shield not repaired, the shield back in the off hand
#               and the selected slot restored.
#            8. box_open_refused - The box in the ender chest is locked, so the server never opens it; expect the
#               inventory step skipped, the box mined, picked up and returned, and no block or drop left.
#            9. ender_chest_silk_shovel_preferred - Silk touch on a slower shovel in the main inventory beats a
#               faster plain pickaxe; expect the ender chest item back and all tools/selection restored.
#            10. ender_chest_silk_fastest - Choose the fastest silk-touch pickaxe; expect the ender chest item
#               back and all tools/selection restored.
#   Setup: Fabric dev client with controller-mcp + JsRunner in run/mods, enableExecuteJs=true in
#          run/config/controller-mcp.json, a local world with cheats (default save "batchmine-test2").
#          The script joins the world if needed, moves the player to a cleared stone platform at
#          (1000, 150, 1000), clears inventory/ender chest per case, and ticks ReplenishManager on
#          PreHandleInputEvents.
#   Pass: Each case finishes without failure, meets its item/durability/empty-slot counts, returns all
#         shulker boxes to the ender chest, mines ender chests back as items with silk-touch tools, restores
#         tool slots and the selected hotbar slot, and leaves 0 placed storage blocks or dropped items.
# Usage: python test-mcp-scripts/ReplenishManager/test-replenish-manager.py --kit-path <kit-path> [--world NAME] [case ...]

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import DEFAULT_URL, McpClient  # noqa: E402

SESSION = "sfh-test-replenish-manager"
OX, OZ = 1000, 1000
Y0 = 150  # stone floor; player stands at y = 151
ALL_SHULKERS = [
    "minecraft:shulker_box",
    "minecraft:white_shulker_box",
    "minecraft:orange_shulker_box",
    "minecraft:magenta_shulker_box",
    "minecraft:light_blue_shulker_box",
    "minecraft:yellow_shulker_box",
    "minecraft:lime_shulker_box",
    "minecraft:pink_shulker_box",
    "minecraft:gray_shulker_box",
    "minecraft:light_gray_shulker_box",
    "minecraft:cyan_shulker_box",
    "minecraft:purple_shulker_box",
    "minecraft:blue_shulker_box",
    "minecraft:brown_shulker_box",
    "minecraft:green_shulker_box",
    "minecraft:red_shulker_box",
    "minecraft:black_shulker_box",
]
STORAGE_BLOCKS = ALL_SHULKERS + ["minecraft:ender_chest", "minecraft:crafting_table"]


def cmd(client: McpClient, text: str, wait_ms: int = 150) -> list[str]:
    result = client.call("chat", text="/" + text.lstrip("/"), waitMillis=wait_ms)
    return [entry.get("text") or "" for entry in result.get("feedback", [])]


def js(client: McpClient, code: str, timeout_ms: int = 30000):
    result = client.call("execute_js", code=code, session=SESSION, timeoutMillis=timeout_ms)
    if not isinstance(result, dict) or not result.get("ok"):
        raise RuntimeError(f"execute_js failed: {result}")
    return result.get("value")


def wait_for_player(client: McpClient, seconds: int = 120) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if client.call("execute_js", code="mc.player != null && mc.world != null").get("value"):
                client.call(
                    "execute_js",
                    code="if (mc.player.isDead()) { mc.player.requestRespawn(); mc.setScreen(null); } true",
                )
                time.sleep(1)
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError("player did not join the world in time")


def shulker_spec(items: list[tuple]) -> str:
    """Each item is (id, count) or (id, count, components SNBT such as '"minecraft:custom_data":{a:1b}')."""
    entries = []
    for slot, (item_id, count, *rest) in enumerate(items):
        full_id = item_id if item_id.startswith("minecraft:") else f"minecraft:{item_id}"
        components = f",components:{{{rest[0]}}}" if rest and rest[0] else ""
        entries.append(f'{{slot:{slot},item:{{id:"{full_id}",count:{int(count)}{components}}}}}')
    return "minecraft:shulker_box[container=[" + ",".join(entries) + "]]"


# custom_data a protocol translator (ViaVersion-like) leaves on items; ReplenishTemplate must ignore it
VIA_CUSTOM_DATA = '"minecraft:custom_data":{ViaVersion:{original:"1.12.2",display:{Name:"via"}}}'


def silk_pick_spec(damage: int = 0) -> str:
    return (
        "minecraft:netherite_pickaxe"
        f"[enchantments={{mending:1,silk_touch:1,efficiency:5,unbreaking:3}},damage={damage}]"
    )


def reset_arena_and_items(client: McpClient) -> None:
    cmd(client, f"fill {OX - 8} {Y0 - 4} {OZ - 8} {OX + 8} {Y0 + 8} {OZ + 8} air")
    cmd(client, f"fill {OX - 8} {Y0} {OZ - 8} {OX + 8} {Y0} {OZ + 8} stone")
    cmd(client, f"kill @e[type=item,x={OX},y={Y0},z={OZ},distance=..24]")
    cmd(client, "clear @s")
    cmd(client, "xp set @s 0 levels")
    cmd(client, "xp set @s 0 points")
    for slot in range(27):
        cmd(client, f"item replace entity @s enderchest.{slot} with air", wait_ms=30)
    cmd(client, f"tp @s {OX + 0.5} {Y0 + 1} {OZ + 0.5} 0 0")
    time.sleep(0.5)


def give_loadout(client: McpClient, slots: list[str]) -> None:
    if len(slots) > 36:
        raise ValueError(f"loadout exceeds 36 slots: {len(slots)}")
    for slot, spec in enumerate(slots):
        if not spec:
            continue
        target = f"hotbar.{slot}" if slot < 9 else f"inventory.{slot - 9}"
        cmd(client, f"item replace entity @s {target} with {spec}", wait_ms=40)


def inventory_snapshot(client: McpClient) -> tuple[Counter, int, list[dict]]:
    inv = client.call("player", mode="inventory").get("inventory", {})
    counts: Counter[str] = Counter()
    used_main = set()
    items = []
    for stack in inv.get("nonEmptySlots", []):
        slot = stack.get("slot", 99)
        if slot < 36:
            used_main.add(slot)
        item_id = stack.get("id")
        if item_id:
            counts[item_id] += int(stack.get("count", 0))
        items.append(stack)
    return counts, 36 - len(used_main), items


def ender_counts(client: McpClient) -> Counter:
    """Pair each SNBT item id with its adjacent count, including items nested in shulker components."""
    import re

    text = " ".join(cmd(client, "data get entity @s EnderItems", wait_ms=600))
    counts: Counter[str] = Counter()
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        depth = 0
        quoted = escaped = False
        end = None
        for idx in range(start, len(text)):
            c = text[idx]
            if quoted:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    quoted = False
            elif c == '"':
                quoted = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end = idx
                    break
        if end is None:
            continue
        body = text[start + 1:end]
        fields = []
        field_start = 0
        curly = square = 0
        quoted = escaped = False
        for idx, c in enumerate(body):
            if quoted:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    quoted = False
            elif c == '"':
                quoted = True
            elif c == "{":
                curly += 1
            elif c == "}":
                curly -= 1
            elif c == "[":
                square += 1
            elif c == "]":
                square -= 1
            elif c == "," and curly == 0 and square == 0:
                fields.append(body[field_start:idx])
                field_start = idx + 1
        fields.append(body[field_start:])
        item_id = count = None
        for field in fields:
            id_m = re.match(r'\s*id\s*:\s*"([^"]+)"\s*$', field)
            cnt_m = re.match(r"\s*count\s*:\s*(\d+)\s*[bBsSlL]?\s*$", field)
            if id_m:
                item_id = id_m.group(1)
            elif cnt_m:
                count = int(cnt_m.group(1))
        if item_id is not None and count is not None:
            counts[item_id] += count
    return counts


SETUP_JS = r"""
if (typeof sfhRm === 'undefined') {
  sfhRm = { manager: null, active: false, startedAt: 0 };
}
if (!sfhRm.activeTaskMethod) {
  var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
  var activeTaskMethod = RM.class.getDeclaredMethod('activeTask');
  activeTaskMethod.setAccessible(true);
  sfhRm.activeTaskMethod = activeTaskMethod;
}
if (!sfhRm.registered) {
  var Listener = Java.type('me.matl114.events.Listener');
  Listener.getPreHandleInputEvents()['registerHandler(java.util.function.Predicate)'](function (e) {
    if (!sfhRm.active || sfhRm.manager == null || mc.player == null) { return true; }
    sfhRm.manager.tick();
    if (sfhRm.manager.isFinished()) {
      sfhRm.active = false;
    }
    return true;
  });
  sfhRm.registered = true;
}
true;
"""

SAMPLER_JS = r"""
if (!sfhRm.samplerRegistered) {
  var Listener = Java.type('me.matl114.events.Listener');
  var Registries = Java.type('net.minecraft.registry.Registries');
  var Enchantments = Java.type('net.minecraft.enchantment.Enchantments');
  var ItemStackUtils = Java.type('me.matl114.utils.ItemStackUtils');
  Listener.getPreHandleInputEvents()['registerHandler(java.util.function.Predicate)'](function (e) {
    if (sfhRm.active && mc.player != null) {
      var stack = mc.player.getMainHandStack();
      var key = 'minecraft:air';
      if (stack != null && !stack.isEmpty()) {
        key = String(Registries.ITEM.getId(stack.getItem()));
        if (ItemStackUtils.getEnchantmentLevel(stack, Enchantments.SILK_TOUCH) > 0) {
          key += '#silk';
        }
      }
      if (!sfhRm.mainHandSeen) sfhRm.mainHandSeen = {};
      sfhRm.mainHandSeen[key] = true;
    }
    return true;
  });
  sfhRm.samplerRegistered = true;
}
true;
"""

RESET_SAMPLER_JS = "sfhRm.mainHandSeen = {}; true;"
MAIN_HAND_SEEN_JS = "Object.keys(sfhRm.mainHandSeen || {});"
SELECTED_SLOT_JS = "mc.player.getInventory().getSelectedSlot();"
SELECT_SLOT_JS = r"""
var PlayerInteractionAccess = Java.type('me.matl114.accessors.hacks.PlayerInteractionAccess');
mc.player.getInventory().setSelectedSlot({slot});
PlayerInteractionAccess.of(mc.interactionManager).syncSelectedHotbar({slot});
true;
"""

STOP_JS = r"""
if (typeof sfhRm !== 'undefined') {
  sfhRm.active = false;
  if (sfhRm.manager != null && sfhRm.manager.isRunning()) {
    sfhRm.manager.cancel();
  }
  sfhRm.manager = null;
}
true;
"""

STATE_JS = r"""
(function () {
  var m = typeof sfhRm === 'undefined' ? null : sfhRm.manager;
  if (m == null) return { hasManager: false };
  var task = sfhRm.activeTaskMethod.invoke(m);
  return {
    hasManager: true,
    active: sfhRm.active,
    started: m.isStarted(),
    running: m.isRunning(),
    finished: m.isFinished(),
    failed: m.isFailed(),
    task: task == null ? null : String(task.getClass().getSimpleName())
  };
})();
"""

START_FIND_ITEM_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var Items = Java.type('net.minecraft.item.Items');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
sfhRm.manager = RM.of(RM.findItem(function (s) { return s.isOf(Items.COOKED_BEEF); }, function () { return 65; }));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

START_FIND_BEEF_64_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var Items = Java.type('net.minecraft.item.Items');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
sfhRm.manager = RM.of(RM.findItem(function (s) { return s.isOf(Items.COOKED_BEEF); }, function () { return 64; }));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

START_FIND_BEEF_ALL_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var Items = Java.type('net.minecraft.item.Items');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
sfhRm.manager = RM.of(RM.findItem(function (s) { return s.isOf(Items.COOKED_BEEF); }, function () { return 64 * 36; }));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

START_REPLENISH_ROCKETS_ALL_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var ERM = Java.type('me.matl114.hacks.utils.survival.ElytraReplenishManager');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
sfhRm.manager = RM.of(RM.replenishItem(ERM.fireworkTemplate(3), 64 * 36));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

START_REPLENISH_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var ReplenishTask = Java.type('me.matl114.hacks.utils.survival.replenish.ReplenishTask');
var Items = Java.type('net.minecraft.item.Items');
var ItemStack = Java.type('net.minecraft.item.ItemStack');
var List = Java.type('java.util.List');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
var req = List.of(new ItemStack(Items.COOKED_BEEF, 64), new ItemStack(Items.COOKED_BEEF, 1));
sfhRm.manager = RM.of(new ReplenishTask(req));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

START_XP_MENDING_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var Items = Java.type('net.minecraft.item.Items');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
sfhRm.manager = RM.of(RM.xpMending(function (s) { return s.isOf(Items.NETHERITE_PICKAXE); }));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

START_FIREWORK_XP_JS = r"""
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');
var ERM = Java.type('me.matl114.hacks.utils.survival.ElytraReplenishManager');
var Items = Java.type('net.minecraft.item.Items');
if (sfhRm.manager != null && sfhRm.manager.isRunning()) sfhRm.manager.cancel();
sfhRm.manager = RM.of(
  RM.replenishItem(ERM.fireworkTemplate(3), 64),
  RM.xpMending(function (s) { return s.isOf(Items.NETHERITE_PICKAXE); }));
sfhRm.manager.start();
sfhRm.active = true;
true;
"""

TAGGED_ITEMS_JS = r"""
(function () {
  var DCT = Java.type('net.minecraft.component.DataComponentTypes');
  var Items = Java.type('net.minecraft.item.Items');
  var inv = mc.player.getInventory();
  var r = { fireworks: 0, fireworksTaggedD3: 0, bottles: 0, bottlesTagged: 0 };
  for (var i = 0; i < 36; i++) {
    var s = inv.getStack(i);
    var tagged = s.get(DCT.CUSTOM_DATA) != null;
    if (s.isOf(Items.FIREWORK_ROCKET)) {
      r.fireworks += s.getCount();
      var f = s.get(DCT.FIREWORKS);
      if (tagged && f != null && f.flightDuration() == 3) r.fireworksTaggedD3 += s.getCount();
    } else if (s.isOf(Items.EXPERIENCE_BOTTLE)) {
      r.bottles += s.getCount();
      if (tagged) r.bottlesTagged += s.getCount();
    }
  }
  return r;
})();
"""

PICK_DAMAGE_JS = r"""
(function () {
  var Items = Java.type('net.minecraft.item.Items');
  var inv = mc.player.getInventory();
  for (var i = 0; i < 36; i++) {
    var s = inv.getStack(i);
    if (s.isOf(Items.NETHERITE_PICKAXE)) {
      return { slot: i, damage: s.getDamage(), maxDamage: s.getMaxDamage(), remaining: s.getMaxDamage() - s.getDamage() };
    }
  }
  return null;
})();
"""

SILK_LEVELS_JS = r"""
(function () {
  var ItemStackUtils = Java.type('me.matl114.utils.ItemStackUtils');
  var Enchantments = Java.type('net.minecraft.enchantment.Enchantments');
  var inv = mc.player.getInventory();
  var levels = [];
  for (var i = 0; i < 36; i++) {
    levels.push(ItemStackUtils.getEnchantmentLevel(inv.getStack(i), Enchantments.SILK_TOUCH));
  }
  return levels;
})();
"""

CASES = {}


def case(name: str, seconds: float = 45.0):
    def decorator(fn):
        CASES[name] = (fn, seconds)
        return fn

    return decorator


def setup_tight_backpack(client: McpClient, *, pick_damage: int, box_items: list[tuple[str, int]]) -> None:
    reset_arena_and_items(client)
    loadout = [silk_pick_spec(pick_damage), "minecraft:ender_chest 1"] + ["minecraft:stone 64"] * 32
    give_loadout(client, loadout)  # 34 slots used -> exactly 2 empty slots (slots 34 and 35)
    cmd(client, f"item replace entity @s enderchest.0 with {shulker_spec(box_items)}", wait_ms=250)


def setup_silk_case(client: McpClient, loadout: list[str]) -> None:
    reset_arena_and_items(client)
    give_loadout(client, loadout)
    cmd(
        client,
        f"item replace entity @s enderchest.0 with {shulker_spec([('minecraft:cooked_beef', 64)])}",
        wait_ms=250,
    )
    js(client, SELECT_SLOT_JS.replace("{slot}", "0"))
    js(client, RESET_SAMPLER_JS)


def check_tight_supply(client: McpClient, state: dict | None, trace: list) -> dict:
    inv_counts, empty, _ = inventory_snapshot(client)
    e_counts = ender_counts(client)
    placed_total = client.call(
        "world",
        mode="scan",
        blocks=STORAGE_BLOCKS,
        x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
        x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
        pageSize=50,
    ).get("total", 0)
    drops = client.call("entity", mode="range", radius=16).get("entities", [])
    item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
    beef = inv_counts.get("minecraft:cooked_beef", 0)
    shulkers_ender = e_counts.get("minecraft:shulker_box", 0)
    shulkers_inv = inv_counts.get("minecraft:shulker_box", 0)
    ok = bool(
        state
        and state.get("finished")
        and not state.get("failed")
        and beef == 64
        and empty == 1
        and shulkers_ender == 1
        and shulkers_inv == 0
        and placed_total == 0
        and len(item_drops) == 0
    )
    return {
        "ok": ok,
        "state": state,
        "beefInv": beef,
        "beefEnder": e_counts.get("minecraft:cooked_beef", 0),
        "emptySlots": empty,
        "shulkersEnder": shulkers_ender,
        "shulkersInv": shulkers_inv,
        "placedStorage": placed_total,
        "itemDrops": len(item_drops),
        "trace": trace[::4],
    }


@case("find_item_tight_slots", seconds=45.0)
def run_find_item_tight_slots(client: McpClient, seconds: float) -> dict:
    setup_tight_backpack(client, pick_damage=0, box_items=[("minecraft:cooked_beef", 64)] * 2)
    return run_rm_case(client, START_FIND_ITEM_JS, seconds, lambda s, t: check_tight_supply(client, s, t))


@case("replenish_tight_slots", seconds=45.0)
def run_replenish_tight_slots(client: McpClient, seconds: float) -> dict:
    setup_tight_backpack(client, pick_damage=0, box_items=[("minecraft:cooked_beef", 64)] * 2)
    return run_rm_case(client, START_REPLENISH_JS, seconds, lambda s, t: check_tight_supply(client, s, t))


# empty hotbar slots 5-8 and main slots 18-35: quick move fills the hotbar (8 -> 0) before the main inventory
# (35 -> 9), so a reserve guessed from the highest PlayerInventory index (35) is filled once the hotbar is full
FILL_LOADOUT = (
    [silk_pick_spec(0), "minecraft:ender_chest 1"] + ["minecraft:stone 64"] * 3 + [""] * 4
    + ["minecraft:stone 64"] * 9 + [""] * 18
)
FILL_EMPTY = FILL_LOADOUT.count("")  # 22: the box taken from the ender chest frees its slot again when placed
FILL_STACKS = FILL_EMPTY - 1  # every empty slot but the one the box is mined back into


def run_fill_backpack(client: McpClient, seconds: float, start_js: str, item: tuple) -> dict:
    reset_arena_and_items(client)
    give_loadout(client, FILL_LOADOUT)
    cmd(client, f"item replace entity @s enderchest.0 with {shulker_spec([item] * 27)}", wait_ms=300)
    item_id = item[0]

    def check(state: dict | None, trace: list) -> dict:
        inv_counts, empty, _ = inventory_snapshot(client)
        e_counts = ender_counts(client)
        placed_total = client.call(
            "world",
            mode="scan",
            blocks=STORAGE_BLOCKS,
            x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
            x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
            pageSize=50,
        ).get("total", 0)
        drops = client.call("entity", mode="range", radius=16).get("entities", [])
        item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
        supplied = inv_counts.get(item_id, 0)
        ok = bool(
            state
            and state.get("finished")
            and not state.get("failed")
            and supplied == 64 * FILL_STACKS
            and e_counts.get(item_id, 0) == 64 * (27 - FILL_STACKS)
            and empty == 1
            and e_counts.get("minecraft:shulker_box", 0) == 1
            and inv_counts.get("minecraft:shulker_box", 0) == 0
            and placed_total == 0
            and len(item_drops) == 0
        )
        return {
            "ok": ok,
            "state": state,
            "suppliedStacks": supplied / 64,
            "expectedStacks": FILL_STACKS,
            "enderItems": e_counts.get(item_id, 0),
            "emptySlots": empty,
            "shulkersEnder": e_counts.get("minecraft:shulker_box", 0),
            "shulkersInv": inv_counts.get("minecraft:shulker_box", 0),
            "placedStorage": placed_total,
            "itemDrops": len(item_drops),
            "trace": trace[::4],
        }

    return run_rm_case(client, start_js, seconds, check)


@case("find_item_fills_backpack", seconds=60.0)
def run_find_item_fills_backpack(client: McpClient, seconds: float) -> dict:
    return run_fill_backpack(client, seconds, START_FIND_BEEF_ALL_JS, ("minecraft:cooked_beef", 64))


@case("replenish_fills_backpack", seconds=60.0)
def run_replenish_fills_backpack(client: McpClient, seconds: float) -> dict:
    rocket = ("minecraft:firework_rocket", 64, '"minecraft:fireworks":{flight_duration:3b}')
    return run_fill_backpack(client, seconds, START_REPLENISH_ROCKETS_ALL_JS, rocket)


@case("xp_mending_tight_slots", seconds=90.0)
def run_xp_mending_tight_slots(client: McpClient, seconds: float) -> dict:
    setup_tight_backpack(client, pick_damage=2000, box_items=[("minecraft:experience_bottle", 64)] * 6)

    def check(state: dict | None, trace: list) -> dict:
        inv_counts, empty, _ = inventory_snapshot(client)
        e_counts = ender_counts(client)
        pick_info = js(client, PICK_DAMAGE_JS)
        placed_total = client.call(
            "world",
            mode="scan",
            blocks=STORAGE_BLOCKS,
            x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
            x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
            pageSize=50,
        ).get("total", 0)
        drops = client.call("entity", mode="range", radius=16).get("entities", [])
        item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
        bottles_inv = inv_counts.get("minecraft:experience_bottle", 0)
        bottles_ender = e_counts.get("minecraft:experience_bottle", 0)
        shulkers_ender = e_counts.get("minecraft:shulker_box", 0)
        shulkers_inv = inv_counts.get("minecraft:shulker_box", 0)
        ok = bool(
            state
            and state.get("finished")
            and not state.get("failed")
            and pick_info is not None
            and pick_info["damage"] == 0
            and bottles_inv == 0
            and 0 < bottles_ender < 384
            and empty == 2
            and shulkers_ender == 1
            and shulkers_inv == 0
            and placed_total == 0
            and len(item_drops) == 0
        )
        return {
            "ok": ok,
            "state": state,
            "pick": pick_info,
            "bottlesInv": bottles_inv,
            "bottlesEnder": bottles_ender,
            "emptySlots": empty,
            "shulkersEnder": shulkers_ender,
            "shulkersInv": shulkers_inv,
            "placedStorage": placed_total,
            "itemDrops": len(item_drops),
            "trace": trace[::4],
        }

    return run_rm_case(client, START_XP_MENDING_JS, seconds, check)


@case("custom_data_firework_xp", seconds=90.0)
def run_custom_data_firework_xp(client: McpClient, seconds: float) -> dict:
    reset_arena_and_items(client)
    loadout = [silk_pick_spec(2000), "minecraft:ender_chest 1"] + ["minecraft:stone 64"] * 20
    give_loadout(client, loadout)  # 22 slots used -> 14 empty slots
    firework_components = VIA_CUSTOM_DATA + ',"minecraft:fireworks":{flight_duration:3b}'
    box_items = [("minecraft:firework_rocket", 64, firework_components)] * 2
    box_items += [("minecraft:experience_bottle", 64, VIA_CUSTOM_DATA)] * 5
    cmd(client, f"item replace entity @s enderchest.0 with {shulker_spec(box_items)}", wait_ms=250)

    def check(state: dict | None, trace: list) -> dict:
        inv_counts, empty, _ = inventory_snapshot(client)
        e_counts = ender_counts(client)
        tagged = js(client, TAGGED_ITEMS_JS)
        pick_info = js(client, PICK_DAMAGE_JS)
        placed_total = client.call(
            "world",
            mode="scan",
            blocks=STORAGE_BLOCKS,
            x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
            x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
            pageSize=50,
        ).get("total", 0)
        drops = client.call("entity", mode="range", radius=16).get("entities", [])
        item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
        bottles_ender = e_counts.get("minecraft:experience_bottle", 0)
        shulkers_ender = e_counts.get("minecraft:shulker_box", 0)
        shulkers_inv = inv_counts.get("minecraft:shulker_box", 0)
        ok = bool(
            state
            and state.get("finished")
            and not state.get("failed")
            and tagged["fireworks"] == 64
            and tagged["fireworksTaggedD3"] == 64
            and tagged["bottles"] == 0
            and pick_info is not None
            # mending stops once a round no longer lowers the estimated need; a point or two may stay
            and pick_info["damage"] <= 4
            and 0 < bottles_ender < 320
            and e_counts.get("minecraft:firework_rocket", 0) == 64
            and empty == 13
            and shulkers_ender == 1
            and shulkers_inv == 0
            and placed_total == 0
            and len(item_drops) == 0
        )
        return {
            "ok": ok,
            "state": state,
            "tagged": tagged,
            "pick": pick_info,
            "fireworksEnder": e_counts.get("minecraft:firework_rocket", 0),
            "bottlesEnder": bottles_ender,
            "emptySlots": empty,
            "shulkersEnder": shulkers_ender,
            "shulkersInv": shulkers_inv,
            "placedStorage": placed_total,
            "itemDrops": len(item_drops),
            "trace": trace[::4],
        }

    return run_rm_case(client, START_FIREWORK_XP_JS, seconds, check)


HAND_ITEMS_JS = r"""
(function () {
  var Items = Java.type('net.minecraft.item.Items');
  var MM = Java.type('me.matl114.hacks.utils.survival.MendingManager');
  var inv = mc.player.getInventory();
  var r = { selected: inv.getSelectedSlot(), sword: null, pick: null,
            xpNeed: MM.calculateXPCount(function (s) { return s.isOf(Items.NETHERITE_PICKAXE); }) };
  for (var i = 0; i < 36; i++) {
    var s = inv.getStack(i);
    if (s.isOf(Items.DIAMOND_SWORD)) r.sword = { slot: i, damage: s.getDamage() };
    if (s.isOf(Items.NETHERITE_PICKAXE)) r.pick = { slot: i, damage: s.getDamage() };
  }
  var off = mc.player.getOffHandStack();
  r.offhand = { item: String(off.getItem()), damage: off.getDamage() };
  return r;
})();
"""


@case("xp_mending_hands", seconds=90.0)
def run_xp_mending_hands(client: McpClient, seconds: float) -> dict:
    reset_arena_and_items(client)
    loadout = [""] * 36
    loadout[0] = "minecraft:diamond_sword[enchantments={mending:1},damage=1000]"  # selected, not a target
    loadout[1] = "minecraft:ender_chest 1"
    for slot in range(2, 9):
        loadout[slot] = "minecraft:stone 64"
    loadout[20] = silk_pick_spec(2000)  # the only target, outside the hotbar
    give_loadout(client, loadout)
    cmd(client, "item replace entity @s weapon.offhand with minecraft:shield[enchantments={mending:1},damage=200]")
    cmd(
        client,
        f"item replace entity @s enderchest.0 with {shulker_spec([('minecraft:experience_bottle', 64)] * 5)}",
        wait_ms=250,
    )
    js(client, SELECT_SLOT_JS.replace("{slot}", "0"))
    before = js(client, HAND_ITEMS_JS)

    def check(state: dict | None, trace: list) -> dict:
        after = js(client, HAND_ITEMS_JS)
        inv_counts, empty, _ = inventory_snapshot(client)
        e_counts = ender_counts(client)
        placed_total = client.call(
            "world",
            mode="scan",
            blocks=STORAGE_BLOCKS,
            x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
            x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
            pageSize=50,
        ).get("total", 0)
        drops = client.call("entity", mode="range", radius=16).get("entities", [])
        item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
        ok = bool(
            state
            and state.get("finished")
            and not state.get("failed")
            # hand items that are not targets are not part of the XP need: 2000 damage -> 1000 XP
            and before["xpNeed"] == 1000
            and after["pick"] is not None
            and after["pick"]["damage"] <= 4
            # not repaired (it may lose a little durability when it is in hand while the box is mined)
            and after["sword"] is not None
            and after["sword"]["damage"] >= 1000
            and after["offhand"]["item"] == "minecraft:shield"
            and after["offhand"]["damage"] == 200
            and after["selected"] == 0
            and inv_counts.get("minecraft:experience_bottle", 0) == 0
            and e_counts.get("minecraft:shulker_box", 0) == 1
            and inv_counts.get("minecraft:shulker_box", 0) == 0
            and placed_total == 0
            and len(item_drops) == 0
        )
        return {
            "ok": ok,
            "state": state,
            "before": before,
            "after": after,
            "bottlesEnder": e_counts.get("minecraft:experience_bottle", 0),
            "emptySlots": empty,
            "placedStorage": placed_total,
            "itemDrops": len(item_drops),
            "trace": trace[::4],
        }

    return run_rm_case(client, START_XP_MENDING_JS, seconds, check)


@case("box_open_refused", seconds=60.0)
def run_box_open_refused(client: McpClient, seconds: float) -> dict:
    reset_arena_and_items(client)
    give_loadout(client, [silk_pick_spec(0), "minecraft:ender_chest 1"] + ["minecraft:stone 64"] * 20)
    # a locked box: the server answers the open request without a screen (container.isLocked)
    locked_box = shulker_spec([("minecraft:cooked_beef", 64)])[:-1] + ',lock={items:"minecraft:diamond"}]'
    cmd(client, f"item replace entity @s enderchest.0 with {locked_box}", wait_ms=250)

    def check(state: dict | None, trace: list) -> dict:
        inv_counts, empty, _ = inventory_snapshot(client)
        e_counts = ender_counts(client)
        placed_total = client.call(
            "world",
            mode="scan",
            blocks=STORAGE_BLOCKS,
            x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
            x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
            pageSize=50,
        ).get("total", 0)
        drops = client.call("entity", mode="range", radius=16).get("entities", [])
        item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
        tasks = [entry[1] for entry in trace]
        ok = bool(
            state
            and state.get("finished")
            and "MineEnderBlockTask" in tasks
            and inv_counts.get("minecraft:cooked_beef", 0) == 0
            and e_counts.get("minecraft:cooked_beef", 0) == 64
            and e_counts.get("minecraft:shulker_box", 0) == 1
            and inv_counts.get("minecraft:shulker_box", 0) == 0
            and inv_counts.get("minecraft:ender_chest", 0) == 1
            and empty == 14
            and placed_total == 0
            and len(item_drops) == 0
        )
        return {
            "ok": ok,
            "state": state,
            "beefInv": inv_counts.get("minecraft:cooked_beef", 0),
            "beefEnder": e_counts.get("minecraft:cooked_beef", 0),
            "shulkersEnder": e_counts.get("minecraft:shulker_box", 0),
            "shulkersInv": inv_counts.get("minecraft:shulker_box", 0),
            "enderChestInv": inv_counts.get("minecraft:ender_chest", 0),
            "emptySlots": empty,
            "placedStorage": placed_total,
            "itemDrops": len(item_drops),
            "trace": trace[::4],
        }

    return run_rm_case(client, START_FIND_BEEF_64_JS, seconds, check)


def check_silk_case(
    client: McpClient,
    state: dict | None,
    trace: list,
    *,
    expected_slots: dict[int, str],
    must_see: str,
    must_not_see: list[str],
    silk_slots: list[int] | None = None,
) -> dict:
    inv_counts, _, items = inventory_snapshot(client)
    item_slots = {int(item.get("slot", 99)): item.get("id") for item in items}
    slot_matches = {
        slot: item_slots.get(slot) == item_id
        for slot, item_id in expected_slots.items()
    }
    e_counts = ender_counts(client)
    placed_total = client.call(
        "world",
        mode="scan",
        blocks=STORAGE_BLOCKS,
        x1=OX - 8, y1=Y0 - 2, z1=OZ - 8,
        x2=OX + 8, y2=Y0 + 6, z2=OZ + 8,
        pageSize=50,
    ).get("total", 0)
    drops = client.call("entity", mode="range", radius=16).get("entities", [])
    item_drops = [e for e in drops if e.get("type") == "minecraft:item"]
    ender_chests = inv_counts.get("minecraft:ender_chest", 0)
    obsidian = inv_counts.get("minecraft:obsidian", 0)
    beef = inv_counts.get("minecraft:cooked_beef", 0)
    shulkers_ender = e_counts.get("minecraft:shulker_box", 0)
    shulkers_inv = sum(inv_counts.get(item_id, 0) for item_id in ALL_SHULKERS)
    selected_slot = js(client, SELECTED_SLOT_JS)
    main_hand_seen = list(js(client, MAIN_HAND_SEEN_JS) or [])
    silk_levels = list(js(client, SILK_LEVELS_JS) or [])
    silk_slots_ok = all(int(silk_levels[slot]) > 0 for slot in (silk_slots or []))
    forbidden_seen = [sample for sample in must_not_see if sample in main_hand_seen]
    ok = bool(
        state
        and state.get("finished")
        and not state.get("failed")
        and all(slot_matches.values())
        and ender_chests == 1
        and obsidian == 0
        and beef == 64
        and shulkers_ender == 1
        and shulkers_inv == 0
        and placed_total == 0
        and len(item_drops) == 0
        and selected_slot == 0
        and must_see in main_hand_seen
        and not forbidden_seen
        and silk_slots_ok
    )
    return {
        "ok": ok,
        "state": state,
        "expectedSlots": expected_slots,
        "slotItems": {slot: item_slots.get(slot) for slot in expected_slots},
        "slotMatches": slot_matches,
        "silkLevels": {slot: silk_levels[slot] for slot in (silk_slots or [])},
        "silkSlotsOk": silk_slots_ok,
        "enderChestInv": ender_chests,
        "obsidianInv": obsidian,
        "beefInv": beef,
        "shulkersEnder": shulkers_ender,
        "shulkersInv": shulkers_inv,
        "placedStorage": placed_total,
        "itemDrops": len(item_drops),
        "selectedSlot": selected_slot,
        "mainHandSeen": main_hand_seen,
        "mustSee": must_see,
        "mustNotSeeFound": forbidden_seen,
        "trace": trace[::4],
    }


@case("ender_chest_silk_shovel_preferred", seconds=90.0)
def run_ender_chest_silk_shovel_preferred(client: McpClient, seconds: float) -> dict:
    loadout = [""] * 36
    loadout[0] = "minecraft:netherite_pickaxe[enchantments={efficiency:5}]"
    loadout[1] = "minecraft:ender_chest 1"
    loadout[20] = "minecraft:iron_shovel[enchantments={silk_touch:1}]"
    setup_silk_case(client, loadout)
    return run_rm_case(
        client,
        START_FIND_BEEF_64_JS,
        seconds,
        lambda s, t: check_silk_case(
            client,
            s,
            t,
            expected_slots={0: "minecraft:netherite_pickaxe", 20: "minecraft:iron_shovel"},
            must_see="minecraft:iron_shovel#silk",
            must_not_see=[],
        ),
    )


@case("ender_chest_silk_fastest", seconds=60.0)
def run_ender_chest_silk_fastest(client: McpClient, seconds: float) -> dict:
    loadout = [""] * 36
    loadout[0] = "minecraft:stone 64"
    loadout[1] = "minecraft:ender_chest 1"
    loadout[3] = "minecraft:iron_pickaxe[enchantments={silk_touch:1}]"
    loadout[7] = "minecraft:netherite_pickaxe[enchantments={efficiency:5}]"
    loadout[25] = "minecraft:netherite_pickaxe[enchantments={silk_touch:1,efficiency:5}]"
    setup_silk_case(client, loadout)
    return run_rm_case(
        client,
        START_FIND_BEEF_64_JS,
        seconds,
        lambda s, t: check_silk_case(
            client,
            s,
            t,
            expected_slots={
                3: "minecraft:iron_pickaxe",
                7: "minecraft:netherite_pickaxe",
                25: "minecraft:netherite_pickaxe",
            },
            must_see="minecraft:netherite_pickaxe#silk",
            must_not_see=["minecraft:iron_pickaxe#silk"],
            silk_slots=[25],
        ),
    )


def run_rm_case(client: McpClient, start_js: str, seconds: float, evaluate) -> dict:
    js(client, STOP_JS)
    js(client, start_js)
    began = time.time()
    state = None
    trace = []
    while time.time() - began < seconds:
        time.sleep(0.25)
        state = js(client, STATE_JS)
        trace.append((round(time.time() - began, 2), state.get("task"), state.get("finished"), state.get("failed")))
        if state.get("finished"):
            break
    js(client, STOP_JS)
    time.sleep(0.3)
    result = evaluate(state, trace)
    result["secs"] = round(time.time() - began, 1)
    return result


def prepare(client: McpClient, world_name: str) -> None:
    connection = client.call("connection")
    if not connection.get("inWorld"):
        worlds = client.call("local_world", action="list").get("worlds", [])
        names = {w.get("name") for w in worlds}
        chosen = world_name if world_name in names else next(
            (w["name"] for w in sorted(worlds, key=lambda x: x.get("lastPlayed", 0), reverse=True)
             if w.get("loadableWithoutPrompt", True)),
            None,
        )
        if not chosen:
            raise RuntimeError("no loadable local world available")
        client.call("local_world", action="join", name=chosen, waitMillis=90000)
    wait_for_player(client)
    cmd(client, "effect give @s resistance infinite 4 true")
    for command in (
        "difficulty peaceful",
        "gamemode survival",
        "gamerule doDaylightCycle false",
        "time set day",
        f"execute in minecraft:overworld run tp @s {OX + 0.5} {Y0 + 1} {OZ + 0.5}",
    ):
        cmd(client, command)
    time.sleep(2)
    js(client, SETUP_JS)
    js(client, SAMPLER_JS)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_kit_path_arg(parser)
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--world", default="batchmine-test2", help="local save to join when not in a world")
    parser.add_argument("cases", nargs="*", help=f"cases to run (default all): {', '.join(CASES)}")
    args = parser.parse_args()
    unknown = [n for n in args.cases if n not in CASES]
    if unknown:
        parser.error(f"unknown case(s): {', '.join(unknown)}")

    client = McpClient(url=args.url)
    client.wait_ready(timeout=60)
    prepare(client, args.world)
    results = []
    for name in (args.cases or list(CASES)):
        fn, seconds = CASES[name]
        res = {"case": name, **fn(client, seconds)}
        results.append(res)
        print(json.dumps(res, ensure_ascii=False), flush=True)
    passed = sum(1 for r in results if r["ok"])
    print("PASS" if passed == len(results) else "FAIL", passed, "/", len(results), flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
