#!/usr/bin/env python3
"""Controller-MCP scenarios for ElytraReplenish.

Run against a connected development client with cheats enabled. Phases rebuild a
small platform at the current X/Z in the overworld and use a shulker supply in
the player's ender chest. The replenish settings setup also enables AttackAura, so a
mob spawning on the platform (e.g. a zombie) is killed instead of stalling the replenish.
The script records one JSON RESULT line per phase.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import DEFAULT_URL, McpClient  # noqa: E402

MODULE = "ElytraReplenish"
MODULE_CLASS = "me.matl114.hacks.modules.survival.ElytraReplenish"
SESSION = "test-elytra-replenish"
ELYTRA = "minecraft:elytra"
XP_BOTTLE = "minecraft:experience_bottle"
TOTEM = "minecraft:totem_of_undying"
ROCKET = "minecraft:firework_rocket"
ENDER_CHEST = "minecraft:ender_chest"
SHULKER_BLOCKS = [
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

client: McpClient
log_lines: list[str] = []


def log(*parts: object) -> None:
    line = " ".join(str(part) for part in parts)
    print(line, flush=True)
    log_lines.append(line)


def cmd(text: str, wait_ms: int = 250) -> list[str]:
    result = client.call("chat", text=text, waitMillis=wait_ms)
    return [entry.get("text") or "" for entry in result.get("feedback", [])]


def ensure_world() -> None:
    if client.call("connection").get("inWorld"):
        return
    worlds = client.call("local_world", action="list").get("worlds", [])
    usable = [world for world in worlds if world.get("loadableWithoutPrompt", True)]
    usable.sort(key=lambda world: world.get("lastPlayed", 0), reverse=True)
    if not usable:
        raise RuntimeError("no loadable local world; join or create one before running this script")
    selected = usable[0]
    joined = client.call("local_world", action="join", name=selected["name"], waitMillis=120000)
    if not joined.get("inWorld"):
        raise RuntimeError(f"could not join local world {selected.get('name')}: {joined}")


def module_info(module: str = MODULE) -> dict:
    return client.call("slimefunhelper", action="get", module=module)


def set_settings(values: dict, module: str = MODULE) -> None:
    info = module_info(module)
    settings = {entry["key"]: entry for entry in info.get("settings", [])}
    payload = {}
    for key, value in values.items():
        setting = settings.get(key) or next(
            (entry for name, entry in settings.items() if name.endswith("." + key)), None
        )
        if setting is None:
            raise RuntimeError(f"unknown setting {key!r} for {module}; found {sorted(settings)}")
        payload[f"slimefunhelper:{info.get('group')}.{module}.settings.{setting['path']}"] = value
    client.call("config", request="MODIFY_CONFIG", payload=payload)


def chat_seq() -> int:
    return int(client.call("chat_history", limit=1).get("nextSeq", 0))


def chat_since(seq: int) -> list[str]:
    return [
        entry.get("text", "")
        for entry in client.call("chat_history", sinceSeq=seq, limit=1000).get("messages", [])
    ]


def execute_js(code: str) -> object:
    result = client.call("execute_js", code=code, session=SESSION)
    value = result.get("value")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def pose() -> dict:
    return client.call("player", mode="pose").get("pose", {})


def player_info() -> dict:
    result = client.call("player", mode="info")
    return result.get("info", result)


def setup_replenish_settings(totem_threshold: int) -> None:
    """Settings the replenish run needs: the totem threshold, and AttackAura so a mob spawning on the platform
    (e.g. a zombie hitting the player) is killed instead of stalling the replenish."""
    set_settings({"totem-threshold": totem_threshold})
    client.call("slimefunhelper", action="enable", module="AttackAura")


def prepare_platform() -> tuple[int, int, int]:
    client.call("slimefunhelper", action="disable", module=MODULE)
    cmd("/gamemode creative")
    position = pose().get("position", {})
    x = math.floor(float(position.get("x", 0)))
    z = math.floor(float(position.get("z", 0)))
    y = max(90, math.floor(float(position.get("y", 80))) + 12)
    cmd(f"/execute in minecraft:overworld run fill {x - 8} {y - 1} {z - 8} {x + 8} {y + 5} {z + 8} air")
    cmd(f"/execute in minecraft:overworld run fill {x - 8} {y - 1} {z - 8} {x + 8} {y - 1} {z + 8} stone")
    cmd(f"/execute in minecraft:overworld run tp @s {x + 0.5} {y} {z + 0.5}", wait_ms=1000)
    cmd("/effect clear @s")
    cmd("/clear @s")
    cmd("/item replace entity @s armor.chest with air")
    cmd("/item replace entity @s weapon.offhand with air")
    for slot in range(27):
        cmd(f"/item replace entity @s enderchest.{slot} with air", wait_ms=50)
    cmd("/kill @e[type=minecraft:item,distance=..16]")
    return x, y, z


def shulker(entries: list[tuple[str, int, str]]) -> str:
    """Build a 1.21.11 shulker item component from item id/count/component triples."""
    encoded = []
    for slot, (item_id, count, component) in enumerate(entries):
        encoded.append(
            f'{{slot:{slot},item:{{id:"{item_id}",count:{count}{component}}}}}'
        )
    return "minecraft:shulker_box[container=[" + ",".join(encoded) + "]]"


def firework_component(duration: int) -> str:
    return (
        ',components:{"minecraft:fireworks":'
        + f"{{flight_duration:{duration},explosions:[]}}"
        + "}"
    )


def fill_supply(phase: str) -> int:
    """Install the phase's boxes; return the initial shulker count in the ender chest."""
    cmd("/item replace entity @s hotbar.0 with minecraft:ender_chest 1")
    # a Silk Touch pickaxe so the placed ender chest is mined back as an ender chest (by hand it drops nothing)
    cmd('/item replace entity @s hotbar.1 with minecraft:netherite_pickaxe[enchantments={"minecraft:silk_touch":1}]')
    if phase == "no-elytra":
        boxes = [shulker([])]
    else:
        bottles = [(XP_BOTTLE, 64, "") for _ in range(4)]
        spare_elytra = [(ELYTRA, 1, "")]
        totems = [(TOTEM, 1, "") for _ in range(4)]
        if phase == "prefer-duration-2":
            # no duration 3: duration 2 must be taken before duration 1, which stays in the box
            rockets = [(ROCKET, 64, firework_component(1))] + [(ROCKET, 64, firework_component(2))] * 2
        else:
            rocket_duration = 1 if phase == "fallback-duration" else 3
            rockets = [
                (ROCKET, 64, firework_component(rocket_duration))
                for _ in range(3)
            ]
        boxes = [shulker(bottles), shulker(spare_elytra), shulker(totems), shulker(rockets)]
    for slot, box in enumerate(boxes):
        cmd(f"/item replace entity @s enderchest.{slot} with {box} 1", wait_ms=100)
    return len(boxes)


def inventory_probe() -> dict:
    code = r"""
var Registry = Java.type('net.minecraft.registry.Registries');
var Data = Java.type('net.minecraft.component.DataComponentTypes');
var player = mc.player;
var inv = player.getInventory();
var counts = {};
var fireworks = {};
function idOf(stack) {
  return stack == null || stack.isEmpty() ? null : String(Registry.ITEM.getId(stack.getItem()));
}
for (var i = 0; i < 36; i++) {
  var stack = inv.getStack(i);
  var id = idOf(stack);
  if (id == null) continue;
  counts[id] = (counts[id] || 0) + stack.getCount();
  if (id == 'minecraft:firework_rocket') {
    var component = stack.get(Data.FIREWORKS);
    var duration = component == null ? -1 : component.flightDuration();
    fireworks[String(duration)] = (fireworks[String(duration)] || 0) + stack.getCount();
  }
}
var offhand = player.getOffHandStack();
var offhandId = idOf(offhand);
var totems = counts['minecraft:totem_of_undying'] || 0;
if (offhandId == 'minecraft:totem_of_undying') totems += offhand.getCount();
var chest = player.getEquippedStack(Java.type('net.minecraft.entity.EquipmentSlot').CHEST);
var chestId = idOf(chest);
var chestRemaining = chestId == 'minecraft:elytra' ? chest.getMaxDamage() - chest.getDamage() : null;
var chestMax = chestId == 'minecraft:elytra' ? chest.getMaxDamage() : null;
JSON.stringify({
  counts: counts,
  fireworks: fireworks,
  totems: totems,
  chestElytraRemaining: chestRemaining,
  chestElytraMax: chestMax,
  health: player.getHealth()
});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected player probe result: {value!r}")
    return value


def ender_item_counts() -> dict[str, int]:
    feedback = " ".join(cmd("/data get entity @s EnderItems", wait_ms=500))
    # Shulker boxes are unstackable; count their outer item records regardless of SNBT field order.
    return {"minecraft:shulker_box": len(re.findall(r'id:\s*"minecraft:shulker_box"', feedback))}


def nearby_storage_blocks() -> list[dict]:
    position = pose().get("position", {})
    x, y, z = (math.floor(float(position.get(axis, 0))) for axis in ("x", "y", "z"))
    result = client.call(
        "world",
        mode="scan",
        blocks=SHULKER_BLOCKS + [ENDER_CHEST],
        x1=x - 8,
        y1=y - 8,
        z1=z - 8,
        x2=x + 8,
        y2=y + 8,
        z2=z + 8,
        pageSize=500,
    )
    return result.get("matches", [])


def failure_log_seen(messages: list[str]) -> bool:
    # message.module.elytra-replenish.failed from the project translation.
    return any("鞘翅补给未完全成功" in message for message in messages)


def deaths_seen(seq: int, health_dead: bool) -> int:
    death_words = re.compile(r"\b(died|was slain|fell from|drowned|blew up|burned to death)\b", re.I)
    messages = chat_since(seq)
    return int(health_dead or any(death_words.search(message) for message in messages))


def run_supply_phase(phase: str, duration: float) -> dict:
    result: dict = {"phase": phase, "pass": False, "duration": duration}
    seq = chat_seq()
    started_at = time.monotonic()
    health_dead = False
    future_done = False
    timed_out = False
    try:
        x, y, z = prepare_platform()
        if phase == "no-elytra":
            # One durability remains; the item has no Mending and no spare Elytra is stored.
            cmd(f"/item replace entity @s armor.chest with {ELYTRA}[damage=431]")
        else:
            # Elytra has 10% durability remaining and Mending I.
            cmd(
                f'/item replace entity @s armor.chest with {ELYTRA}'
                '[damage=389,enchantments={"minecraft:mending":1}]'
            )
        initial_boxes = fill_supply(phase)
        threshold = 2
        setup_replenish_settings(threshold)
        cmd("/gamemode survival")
        cmd("/effect give @s minecraft:resistance infinite 4 true")
        client.call("slimefunhelper", action="enable", module=MODULE)
        start = execute_js(
            f"var E = Java.type('{MODULE_CLASS}');"
            "globalThis.__elytraReplenishFuture = E.INSTANCE.requestReplenish();"
            "JSON.stringify({started:true});"
        )
        log("START", json.dumps({"phase": phase, "platform": [x, y, z], "boxes": initial_boxes, "js": start}))

        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            state = execute_js(
                f"var E = Java.type('{MODULE_CLASS}');"
                "var F = globalThis.__elytraReplenishFuture;"
                "var mf = E.INSTANCE.getClass().getDeclaredField('manager');"
                "mf.setAccessible(true);"
                "var active = mf.get(E.INSTANCE).isReplenishing();"
                "JSON.stringify({done:F.isDone(), exceptional:F.isCompletedExceptionally(),"
                "cancelled:F.isCancelled(), active:active});"
            )
            if not isinstance(state, dict):
                raise RuntimeError(f"unexpected replenish state: {state!r}")
            future_done = bool(state.get("done"))
            health = player_info().get("health")
            health_dead = health_dead or (health is not None and float(health) <= 0)
            log("SAMPLE", json.dumps({"phase": phase, **state, "health": health}))
            if future_done:
                break
            time.sleep(0.5)
        else:
            timed_out = True

        sample = inventory_probe()
        ender = ender_item_counts()
        messages = chat_since(seq)
        storage = nearby_storage_blocks()
        future_state = execute_js(
            "var F = globalThis.__elytraReplenishFuture;"
            "JSON.stringify({done:F.isDone(), exceptional:F.isCompletedExceptionally(), cancelled:F.isCancelled()});"
        )
        result.update(
            {
                "elapsed": round(time.monotonic() - started_at, 1),
                "future": future_state,
                "timedOut": timed_out,
                "initialShulkerBoxes": initial_boxes,
                "shulkerBoxesInEnderChest": ender.get("minecraft:shulker_box", 0),
                "chestElytraRemaining": sample.get("chestElytraRemaining"),
                "chestElytraMax": sample.get("chestElytraMax"),
                "totemsInventoryAndOffhand": sample.get("totems", 0),
                "fireworksByDuration": sample.get("fireworks", {}),
                "xpBottlesInBackpack": sample.get("counts", {}).get(XP_BOTTLE, 0),
                "enderChestInBackpack": sample.get("counts", {}).get(ENDER_CHEST, 0),
                "nearbyStorageBlocks": storage,
                "nearbyStorageBlockCount": len(storage),
                "deaths": deaths_seen(seq, health_dead),
            }
        )
        if phase == "no-elytra":
            result["moduleFailureLogged"] = failure_log_seen(messages)
            result["failureLogMessages"] = messages
            # requestReplenish() returns the manager future directly and logs nothing on failure (the failed log
            # belongs to the emergency-landing path), so the exceptional future is the failure signal here.
            result["pass"] = bool(
                future_state.get("done")
                and future_state.get("exceptional")
                and result["shulkerBoxesInEnderChest"] == initial_boxes
                and result["deaths"] == 0
            )
        else:
            duration_key = {"fallback-duration": "1", "prefer-duration-2": "2"}.get(phase, "3")
            fireworks = sample.get("fireworks", {})
            # every lower duration than the one supplied must stay in the box
            lower_untouched = all(fireworks.get(str(d), 0) == 0 for d in range(1, int(duration_key)))
            elytra_ratio = (
                sample["chestElytraRemaining"] / sample["chestElytraMax"]
                if sample.get("chestElytraRemaining") is not None and sample.get("chestElytraMax")
                else 0
            )
            result["chestElytraRemainingRatio"] = round(elytra_ratio, 3)
            result["pass"] = bool(
                future_state.get("done")
                and not future_state.get("exceptional")
                and not timed_out
                and elytra_ratio >= 0.8
                and sample.get("totems", 0) >= threshold
                and fireworks.get(duration_key, 0) >= 64
                and lower_untouched
                and sample.get("counts", {}).get(XP_BOTTLE, 0) == 0
                and result["shulkerBoxesInEnderChest"] == initial_boxes
                and sample.get("counts", {}).get(ENDER_CHEST, 0) >= 1
                and not storage
                and result["deaths"] == 0
            )
    except Exception as exc:  # noqa: BLE001 - retain one RESULT record for each selected phase
        result["error"] = repr(exc)
        log("PHASE ERROR", phase, repr(exc))
    finally:
        try:
            client.call("slimefunhelper", action="disable", module=MODULE)
        except Exception as exc:  # noqa: BLE001
            log("cleanup disable error", repr(exc))
        try:
            cmd("/effect clear @s")
        except Exception as exc:  # noqa: BLE001
            log("cleanup effect error", repr(exc))
    log("RESULT", json.dumps(result, ensure_ascii=False))
    return result


PHASES = {
    "full-supply": run_supply_phase,
    "fallback-duration": run_supply_phase,
    "prefer-duration-2": run_supply_phase,
    "no-elytra": run_supply_phase,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ElytraReplenish controller-MCP phases.")
    add_kit_path_arg(parser)
    parser.add_argument("--phase", choices=[*PHASES, "all"], default="all")
    parser.add_argument("--duration", type=float, default=90, help="maximum seconds per phase (default: 90)")
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--out", default=str(LOG_DIR / "test-elytra-replenish.log"))
    args = parser.parse_args()
    if args.duration <= 0:
        parser.error("--duration must be greater than zero")

    global client
    client = McpClient(url=args.url)
    results: list[dict] = []
    selected = list(PHASES) if args.phase == "all" else [args.phase]
    try:
        client.wait_ready(timeout=60)
        ensure_world()
        for phase in selected:
            results.append(PHASES[phase](phase, args.duration))
    except Exception as exc:  # noqa: BLE001
        log("SCRIPT ERROR", repr(exc))
        if not results:
            for phase in selected:
                failed = {"phase": phase, "pass": False, "error": repr(exc)}
                log("RESULT", json.dumps(failed, ensure_ascii=False))
                results.append(failed)
    finally:
        try:
            client.call("execute_js", action="close", session=SESSION)
        except Exception:
            pass
        summary = [{"phase": row.get("phase"), "pass": row.get("pass"), "error": row.get("error")} for row in results]
        log("SUMMARY", json.dumps(summary, ensure_ascii=False))
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return 1 if not results or any(not row.get("pass") for row in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
