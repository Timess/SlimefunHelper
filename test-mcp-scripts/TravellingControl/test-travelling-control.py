#!/usr/bin/env python3
"""Controller-MCP replenish-flow and cancellation scenarios for TravellingControl."""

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

MODULE = "Travel"
MANAGER_CLASS = "me.matl114.hacks.modules.move.TravelManager"
SESSION = "test-travelling-control"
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
COMPLETE_LOG_HINT = "补给完成"
CANCELLED_LOG_HINT = "已取消降落补给"
# LANDING can last less than one poll when the player glides low: the landed log counts as seen too
LANDED_LOG_HINT = "已落地"
REPLENISH_LOG_HINTS = ("补给", "降落", "烟花", "鞘翅")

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


def prepare_platform() -> tuple[int, int, int]:
    client.call("slimefunhelper", action="disable", module="ElytraReplenish")
    cmd("/gamemode creative")
    position = pose().get("position", {})
    x = math.floor(float(position.get("x", 0)))
    z = math.floor(float(position.get("z", 0)))
    y = max(90, math.floor(float(position.get("y", 80))) + 12)
    cmd(f"/execute in minecraft:overworld run fill {x - 16} {y - 1} {z - 16} {x + 16} {y + 5} {z + 16} air")
    cmd(f"/execute in minecraft:overworld run fill {x - 16} {y - 1} {z - 16} {x + 16} {y - 1} {z + 16} stone")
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
    encoded = []
    for slot, (item_id, count, component) in enumerate(entries):
        encoded.append(f'{{slot:{slot},item:{{id:"{item_id}",count:{count}{component}}}}}')
    return "minecraft:shulker_box[container=[" + ",".join(encoded) + "]]"


def firework_component(duration: int) -> str:
    return (
        ',components:{"minecraft:fireworks":'
        + f"{{flight_duration:{duration},explosions:[]}}"
        + "}"
    )


def install_full_supply() -> int:
    cmd("/item replace entity @s hotbar.0 with minecraft:ender_chest 1")
    # a Silk Touch pickaxe so the placed ender chest is mined back as an ender chest (by hand it drops nothing)
    cmd('/item replace entity @s hotbar.1 with minecraft:netherite_pickaxe[enchantments={"minecraft:silk_touch":1}]')
    boxes = [
        shulker([(XP_BOTTLE, 64, "") for _ in range(4)]),
        shulker([(ELYTRA, 1, "")]),
        shulker([(TOTEM, 1, "") for _ in range(4)]),
        shulker([(ROCKET, 64, firework_component(3)) for _ in range(3)]),
    ]
    for slot, box in enumerate(boxes):
        cmd(f"/item replace entity @s enderchest.{slot} with {box} 1", wait_ms=100)
    return len(boxes)


def probe() -> dict:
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
JSON.stringify({counts:counts, fireworks:fireworks, totems:totems, health:player.getHealth()});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected player probe result: {value!r}")
    return value


def travel_probe() -> dict:
    # the travel and its replenish flow live in TravelManager; a running travel has a started, unpaused task
    code = f"""
var TM = Java.type('{MANAGER_CLASS}').INSTANCE;
function field(name) {{
  var f = TM.getClass().getDeclaredField(name);
  f.setAccessible(true);
  return f.get(TM);
}}
var task = TM.getCurrentTask();
JSON.stringify({{
  flow:String(field('replenishFlow')),
  travelTaskActive:TM.getCurrentInfo() != null && field('taskStarted') == true && task != null && !task.isPause(),
  fallFlying:mc.player.isFallFlying(),
  onGround:mc.player.isOnGround(),
  health:mc.player.getHealth()
}});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected travel probe result: {value!r}")
    return value


def ender_shulker_count() -> int:
    text = " ".join(cmd("/data get entity @s EnderItems", wait_ms=500))
    return len(re.findall(r'id:\s*"minecraft:shulker_box"', text))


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


def player_death_count(seq: int, health_dead: bool) -> int:
    death_words = re.compile(r"\b(died|was slain|fell from|drowned|blew up|burned to death)\b", re.I)
    return int(health_dead or any(death_words.search(message) for message in chat_since(seq)))


def configure_travel() -> None:
    set_settings(
        {
            "control-type": "ELYTRA_PITCH40_OPTIMIZED",
            # replenish without fireworks only triggers when the control type uses fireworks (pitch-40 pull-up)
            "pitch-40-firework-pullup": True,
            "replenish-without-fireworks": True,
            "replenish-totem-threshold": 2,
        }
    )


def prepare_gliding_player(y: int) -> None:
    cmd(f"/item replace entity @s armor.chest with {ELYTRA}")
    cmd("/item replace entity @s hotbar.0 with minecraft:ender_chest 1")
    # a Silk Touch pickaxe so the placed ender chest is mined back as an ender chest (by hand it drops nothing)
    cmd('/item replace entity @s hotbar.1 with minecraft:netherite_pickaxe[enchantments={"minecraft:silk_touch":1}]')
    cmd("/gamemode survival")
    cmd("/effect give @s minecraft:resistance infinite 4 true")
    cmd(f"/execute in minecraft:overworld run tp @s ~ {y + 30} ~", wait_ms=1000)
    # Gliding starts on a jump press while already falling; a press right after the teleport (no downward speed yet)
    # is ignored and holding the key does not retry, so wait to fall and pulse jump until gliding.
    time.sleep(0.6)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        state = travel_probe()
        if state.get("fallFlying"):
            client.call("input")
            log("GLIDE STARTED", json.dumps(state))
            return
        client.call("input", jump=True, durationMillis=150)
        time.sleep(0.35)
    raise RuntimeError("player did not enter elytra gliding after falling and pressing jump")


def start_travel(x: int, y: int, z: int) -> dict:
    target = (x + 10000, y, z + 10000)
    result = client.call(
        "client_command",
        provider="slimefunhelper",
        # MainCommand "travel" already consumes the first word: "/!!travel to x y z" ("travel travel to" only prints help)
        args=f"travel to {target[0]} {target[1]} {target[2]}",
        waitMillis=500,
    )
    if result.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle travel command: {result}")
    return {"target": target, "command": result.get("dispatched")}


def cancel_travel() -> dict:
    result = client.call(
        "client_command",
        provider="slimefunhelper",
        args="travel cancel",
        waitMillis=500,
    )
    if result.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle travel cancel: {result}")
    return result


def run_phase(phase: str, duration: float) -> dict:
    result: dict = {"phase": phase, "pass": False, "duration": duration}
    seq = chat_seq()
    started_at = time.monotonic()
    health_dead = False
    states = ["IDLE"]
    try:
        x, y, z = prepare_platform()
        initial_boxes = install_full_supply()
        configure_travel()
        prepare_gliding_player(y)
        travel_command = start_travel(x, y, z)
        result["travelCommand"] = travel_command
        log("TRAVEL START", json.dumps(travel_command))
        deadline = time.monotonic() + duration
        cancelled = False
        cancel_snapshot = None
        cancel_seq = None
        no_actions_after_cancel = False

        while time.monotonic() < deadline:
            state = travel_probe()
            flow = state.get("flow")
            if flow and states[-1] != flow:
                states.append(flow)
                log("FLOW", json.dumps({"phase": phase, **state, "states": states}))
            health = player_info().get("health")
            health_dead = health_dead or (health is not None and float(health) <= 0)
            if phase == "cancel" and flow == "REPLENISHING" and not cancelled:
                cancel_result = cancel_travel()
                result["cancelCommand"] = cancel_result.get("dispatched")
                cancel_seq = chat_seq()
                cancelled = True
                cancel_snapshot = probe()
                log("CANCEL REQUESTED", json.dumps({"state": state, "inventory": cancel_snapshot}))
                settle_deadline = time.monotonic() + 5
                unchanged = True
                flow_idle = True
                while time.monotonic() < settle_deadline:
                    after = travel_probe()
                    current_probe = probe()
                    flow_idle = flow_idle and after.get("flow") == "IDLE"
                    unchanged = unchanged and current_probe == cancel_snapshot
                    health = player_info().get("health")
                    health_dead = health_dead or (health is not None and float(health) <= 0)
                    log("CANCEL SAMPLE", json.dumps({"state": after, "inventory": current_probe}))
                    time.sleep(0.5)
                post_cancel_messages = chat_since(cancel_seq or seq)
                no_new_replenish_logs = not any(
                    hint in message for message in post_cancel_messages for hint in REPLENISH_LOG_HINTS
                )
                control = client.call("input", forward=True, durationMillis=250)
                client.call("input")
                no_actions_after_cancel = bool(flow_idle and unchanged and no_new_replenish_logs)
                result.update(
                    {
                        "statesObserved": states,
                        "cancelFlowIdle": flow_idle,
                        "inventoryUnchangedForFiveSeconds": unchanged,
                        "noNewReplenishLogsForFiveSeconds": no_new_replenish_logs,
                        "noFurtherReplenishActionsForFiveSeconds": no_actions_after_cancel,
                        "cancelLogAppeared": any(CANCELLED_LOG_HINT in message for message in chat_since(seq)),
                        "controlInputAccepted": bool(control.get("active") is not False),
                    }
                )
                break
            if (
                phase == "replenish-flow"
                and "REPLENISHING" in states
                and flow == "IDLE"
                and state.get("travelTaskActive")
                and any(COMPLETE_LOG_HINT in message for message in chat_since(seq))
            ):
                break
            time.sleep(0.25)

        final_state = travel_probe()
        sample = probe()
        messages = chat_since(seq)
        storage = nearby_storage_blocks()
        ender_boxes = ender_shulker_count()
        result.update(
            {
                "elapsed": round(time.monotonic() - started_at, 1),
                "statesObserved": states,
                "finalFlow": final_state.get("flow"),
                "travelTaskActive": final_state.get("travelTaskActive"),
                "playerFallFlying": final_state.get("fallFlying"),
                "fireworksByDuration": sample.get("fireworks", {}),
                "shulkerBoxesInEnderChest": ender_boxes,
                "initialShulkerBoxes": initial_boxes,
                "nearbyStorageBlocks": storage,
                "nearbyStorageBlockCount": len(storage),
                "deaths": player_death_count(seq, health_dead),
                "completeLogAppeared": any(COMPLETE_LOG_HINT in message for message in messages),
                "cancelLogAppeared": any(CANCELLED_LOG_HINT in message for message in messages),
                "landedLogAppeared": any(LANDED_LOG_HINT in message for message in messages),
            }
        )
        landing_seen = "LANDING" in states or result["landedLogAppeared"]
        if phase == "replenish-flow":
            result["pass"] = bool(
                landing_seen
                and "REPLENISHING" in states
                and final_state.get("flow") == "IDLE"
                and result["completeLogAppeared"]
                and final_state.get("travelTaskActive")
                and sample.get("fireworks", {}).get("3", 0) >= 64
                and ender_boxes == initial_boxes
                and not storage
                and result["deaths"] == 0
            )
        else:
            result["pass"] = bool(
                cancelled
                and landing_seen
                and "REPLENISHING" in states
                and result.get("cancelFlowIdle")
                and result["cancelLogAppeared"]
                and result.get("controlInputAccepted")
                and no_actions_after_cancel
                and result["deaths"] == 0
            )
    except Exception as exc:  # noqa: BLE001 - retain one RESULT record for each selected phase
        result["error"] = repr(exc)
        log("PHASE ERROR", phase, repr(exc))
    finally:
        try:
            client.call("input")
        except Exception:
            pass
        try:
            cancel_travel()
        except Exception:
            pass
        try:
            cmd("/effect clear @s")
        except Exception as exc:  # noqa: BLE001
            log("cleanup effect error", repr(exc))
    log("RESULT", json.dumps(result, ensure_ascii=False))
    return result


PHASES = {"replenish-flow": run_phase, "cancel": run_phase}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TravellingControl replenish-flow controller-MCP phases.")
    add_kit_path_arg(parser)
    parser.add_argument("--phase", choices=[*PHASES, "all"], default="all")
    parser.add_argument("--duration", type=float, default=90, help="maximum seconds per phase (default: 90)")
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--out", default=str(LOG_DIR / "test-travelling-control.log"))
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
