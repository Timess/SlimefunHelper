#!/usr/bin/env python3
# Test flow: Drive a standalone ReplenishManager through tight-slot edge cases:
#            1. find_item_tight_slots  - FindItemTask requests 65 items with only 2 empty slots; expect 64
#               delivered and 1 empty slot kept so the shulker box is picked up and returned.
#            2. replenish_tight_slots  - ReplenishTask requests 65 items with only 2 empty slots; same checks.
#            3. xp_mending_tight_slots - XpMendingTask repairs 1 damaged pickaxe with plenty of XP in the ender
#               chest while leaving only 2 empty slots; expect full repair and leftover bottles returned.
#   Setup: Fabric dev client with controller-mcp + JsRunner in run/mods, enableExecuteJs=true in
#          run/config/controller-mcp.json, a local world with cheats (default save "batchmine-test2").
#          The script joins the world if needed, moves the player to a cleared stone platform at
#          (1000, 150, 1000), clears inventory/ender chest per case, and ticks ReplenishManager on
#          PreHandleInputEvents.
#   Pass: Each case finishes without failure, meets its item/durability/empty-slot counts, returns all
#         shulker boxes to the ender chest, and leaves 0 placed storage blocks or dropped items.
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


def shulker_spec(items: list[tuple[str, int]]) -> str:
    entries = []
    for slot, (item_id, count) in enumerate(items):
        full_id = item_id if item_id.startswith("minecraft:") else f"minecraft:{item_id}"
        entries.append(f'{{slot:{slot},item:{{id:"{full_id}",count:{int(count)}}}}}')
    return "minecraft:shulker_box[container=[" + ",".join(entries) + "]]"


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
