#!/usr/bin/env python3
"""Controller-MCP lifecycle scenarios for TravelManager, in the ELYTRA_PITCH40_OPTIMIZED mode.

Phases (one JSON RESULT line each):
  reconnect      leave the local world mid flight and join it again: the same task is paused (listeners kept) while
                 away, then resumed and flying toward the target again.
  replenish      run out of fireworks mid flight: the task is paused, lands, replenishes, and the same task and info
                 resume the flight.
  switch-mode    change control-type mid flight: the running task, its info and its motion are unchanged, and the
                 info still creates tasks of the type it was submitted with.
  double-submit  start a second travel while one runs: the first is cancelled (cancel future done, finish future not,
                 task unregistered), the second gets a new started task and flies toward its own target.

Run against a connected development client on a local (singleplayer) world with cheats; `reconnect` leaves and
rejoins that world. Settings the script changes are restored at the end.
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

MODULE = "Travel"
SESSION = "test-travel-lifecycle"
MODE = "ELYTRA_PITCH40_OPTIMIZED"
TASK_CLASS = "TravelPitch40Optimized"
OTHER_MODE = "MOV_VOID"
MANAGER_CLASS = "me.matl114.hacks.modules.move.TravelManager"
MOV_TASKS_CLASS = "me.matl114.hacks.MovTasks"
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
# message.module.travelling-control.* from the project translation
RELOAD_LOG_HINT = "上一个travel task重新加载完成"
REPLENISH_COMPLETE_LOG_HINT = "补给完成"
CANCEL_CURRENT_LOG_HINT = "上一个travel task仍旧在执行"
MODE_LOG_HINT = "当前运动类型"
# settings the script changes, with the TravellingControl field holding each, restored at the end
TOUCHED_SETTINGS = {
    "control-type": "controlType",
    "min-height": "minHeight",
    "max-height": "maxHeight",
    "replenish-without-fireworks": "replenishWithoutFireworks",
    "pitch-40-firework-pullup": "pitch40FireworkPullup",
    "replenish-totem-threshold": "replenishTotemThreshold",
    "clear-target-when-exit": "clearTargetWhenExit",
}
# horizontal blocks the player must gain toward the target over a progress window
MIN_PROGRESS = 40.0

client: McpClient
log_lines: list[str] = []


def log(*parts: object) -> None:
    line = " ".join(str(part) for part in parts)
    print(line, flush=True)
    log_lines.append(line)


def cmd(text: str, wait_ms: int = 250) -> list[str]:
    result = client.call("chat", text=text, waitMillis=wait_ms)
    return [entry.get("text") or "" for entry in result.get("feedback", [])]


def in_world() -> bool:
    return bool(client.call("connection").get("inWorld"))


def latest_world_name() -> str:
    worlds = client.call("local_world", action="list").get("worlds", [])
    usable = [world for world in worlds if world.get("loadableWithoutPrompt", True)]
    usable.sort(key=lambda world: world.get("lastPlayed", 0), reverse=True)
    if not usable:
        raise RuntimeError("no loadable local world; join or create one before running this script")
    return usable[0]["name"]


def join_world(name: str) -> None:
    joined = client.call("local_world", action="join", name=name, waitMillis=120000)
    if not joined.get("inWorld"):
        raise RuntimeError(f"could not join local world {name}: {joined}")


def ensure_world() -> None:
    if not in_world():
        join_world(latest_world_name())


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


def seen(seq: int, hint: str) -> bool:
    return any(hint in message for message in chat_since(seq))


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


def player_health() -> float | None:
    result = client.call("player", mode="info")
    health = result.get("info", result).get("health")
    return None if health is None else float(health)


# ---------------------------------------------------------------- probes

JS_HELPERS = r"""
var System = Java.type('java.lang.System');
function field(obj, name) {
  if (obj == null) return null;
  var c = obj.getClass();
  while (c != null) {
    try { var f = c.getDeclaredField(name); f.setAccessible(true); return f.get(obj); }
    catch (e) { c = c.getSuperclass(); }
  }
  return null;
}
function idOf(obj) { return obj == null ? null : System.identityHashCode(obj); }
"""


def manager_probe() -> dict:
    """TravelManager state and its current task and info; ids are identity hashes, to tell objects apart."""
    code = JS_HELPERS + f"""
var TM = Java.type('{MANAGER_CLASS}').INSTANCE;
var info = TM.getCurrentInfo();
var task = TM.getCurrentTask();
var taskInfo = field(task, 'info');
var machine = field(task, 'machine');
var player = mc.player;
JSON.stringify({{
  flow: String(field(TM, 'replenishFlow')),
  taskStarted: field(TM, 'taskStarted') == true,
  reconfiguring: field(TM, 'reconfiguring') == true,
  infoId: idOf(info),
  infoStop: info == null ? null : info.stop == true,
  taskId: idOf(task),
  taskClass: task == null ? null : String(task.getClass().getSimpleName()),
  taskPaused: task == null ? null : task.isPause() == true,
  taskInfoId: idOf(taskInfo),
  heightState: task == null ? null : ['TOO_LOW', 'TOO_HIGH', 'STABLE'][field(task, 'heightMachine').getState()],
  startWork: task == null ? null : field(task, 'startWork') == true,
  machineState: machine == null ? null : machine.getState(),
  inWorld: player != null,
  fallFlying: player != null && player.isFallFlying(),
  onGround: player != null && player.isOnGround(),
  x: player == null ? null : player.getX(),
  y: player == null ? null : player.getY(),
  z: player == null ? null : player.getZ()
}});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected manager probe result: {value!r}")
    return value


def remember_current(name: str) -> None:
    """Keeps the current info and task in the JS session as `name`, to inspect them after they are replaced."""
    execute_js(
        f"var TM = Java.type('{MANAGER_CLASS}').INSTANCE;"
        f"globalThis.__{name}Info = TM.getCurrentInfo(); globalThis.__{name}Task = TM.getCurrentTask(); 'ok';"
    )


def remembered_probe(name: str) -> dict:
    """The remembered info and task of `name`: their futures, and whether the task still holds its info."""
    code = JS_HELPERS + f"""
var info = globalThis.__{name}Info;
var task = globalThis.__{name}Task;
JSON.stringify({{
  infoStop: info == null ? null : info.stop == true,
  finishDone: info == null ? null : info.getFinishFuture().isDone(),
  cancelDone: info == null ? null : info.getCancelFuture().isDone(),
  taskHoldsInfo: field(task, 'info') != null,
  createdTaskClass: info == null ? null : String(info.createTask().getClass().getSimpleName())
}});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected remembered probe result: {value!r}")
    return value


def settings_snapshot() -> dict:
    fields = ", ".join(
        f"'{key}': String(control.{name}.get())" for key, name in TOUCHED_SETTINGS.items()
    )
    code = f"""
var f = Java.type('{MOV_TASKS_CLASS}').class.getDeclaredField('travellingControl');
f.setAccessible(true);
var control = f.get(null);
JSON.stringify({{{fields}}});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected settings snapshot: {value!r}")
    restored = {}
    for key, raw in value.items():
        if raw in ("true", "false"):
            restored[key] = raw == "true"
        elif re.fullmatch(r"-?\d+", raw):
            restored[key] = int(raw)
        else:
            restored[key] = raw
    return restored


def inventory_probe() -> dict:
    code = r"""
var Registry = Java.type('net.minecraft.registry.Registries');
var Data = Java.type('net.minecraft.component.DataComponentTypes');
var inv = mc.player.getInventory();
var fireworks = {};
for (var i = 0; i < 36; i++) {
  var stack = inv.getStack(i);
  if (stack.isEmpty() || String(Registry.ITEM.getId(stack.getItem())) != 'minecraft:firework_rocket') continue;
  var component = stack.get(Data.FIREWORKS);
  var duration = component == null ? -1 : component.flightDuration();
  fireworks[String(duration)] = (fireworks[String(duration)] || 0) + stack.getCount();
}
JSON.stringify({fireworks: fireworks});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected inventory probe result: {value!r}")
    return value


# ---------------------------------------------------------------- setup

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
    return ',components:{"minecraft:fireworks":' + f"{{flight_duration:{duration},explosions:[]}}" + "}"


def install_replenish_supply() -> int:
    """The ender chest supply the replenish phase lands for; returns its shulker count."""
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


def install_fireworks() -> None:
    """Rockets for the pitch-40 pull-ups of the phases that must not replenish."""
    for slot in range(2, 5):
        cmd(f"/item replace entity @s hotbar.{slot} with {ROCKET}[fireworks={{flight_duration:3}}] 64", wait_ms=100)


def configure_travel(y: int, replenish: bool) -> None:
    set_settings(
        {
            "control-type": MODE,
            "pitch-40-firework-pullup": True,
            # with no rockets carried this lands to replenish as soon as the player glides
            "replenish-without-fireworks": replenish,
            "replenish-totem-threshold": 2,
            "clear-target-when-exit": False,
            # a band above the platform, so the pull-up to it is short
            "min-height": y + 40,
            "max-height": y + 80,
        }
    )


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


def death_seen(seq: int, health_dead: bool) -> bool:
    death_words = re.compile(r"\b(died|was slain|fell from|drowned|blew up|burned to death)\b", re.I)
    return health_dead or any(death_words.search(message) for message in chat_since(seq))


def start_gliding(y: int) -> None:
    cmd(f"/item replace entity @s armor.chest with {ELYTRA}[unbreakable={{}}]")
    cmd("/gamemode survival")
    cmd("/effect give @s minecraft:resistance infinite 4 true")
    cmd(f"/execute in minecraft:overworld run tp @s ~ {y + 30} ~", wait_ms=1000)
    # Gliding starts on a jump press while already falling; a press right after the teleport (no downward speed yet)
    # is ignored and holding the key does not retry, so wait to fall and pulse jump until gliding.
    time.sleep(0.6)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if manager_probe().get("fallFlying"):
            client.call("input")
            return
        client.call("input", jump=True, durationMillis=150)
        time.sleep(0.35)
    raise RuntimeError("player did not enter elytra gliding after falling and pressing jump")


def travel_command(args: str) -> dict:
    # MainCommand "travel" already consumes the first word: "/!!travel to x y z"
    result = client.call("client_command", provider="slimefunhelper", args=args, waitMillis=500)
    if result.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle {args!r}: {result}")
    return result


def start_travel(target: tuple[int, int, int]) -> None:
    travel_command(f"travel to {target[0]} {target[1]} {target[2]}")


def cancel_travel() -> None:
    travel_command("travel cancel")


def horizontal_distance(state: dict, target: tuple[int, int, int]) -> float | None:
    if state.get("x") is None:
        return None
    return math.hypot(float(state["x"]) - target[0], float(state["z"]) - target[2])


def wait_for(predicate, timeout: float, label: str, interval: float = 0.5) -> dict:
    """Polls the manager until `predicate(state)`; returns the last state, with `timedOut` when it never held."""
    deadline = time.monotonic() + timeout
    state = manager_probe()
    while time.monotonic() < deadline:
        if predicate(state):
            return state
        time.sleep(interval)
        state = manager_probe()
    log("WAIT TIMEOUT", label, json.dumps(state))
    return {**state, "timedOut": True}


def working(state: dict) -> bool:
    """The pitch-40 loop runs: the task is started, not paused, and past its pull-up."""
    return bool(state.get("taskStarted") and not state.get("taskPaused") and state.get("startWork"))


def observe_progress(target: tuple[int, int, int], seconds: float, expect: dict) -> dict:
    """Samples the flight for `seconds`: distance gained toward `target`, and whether `expect` held in every sample."""
    first = manager_probe()
    start_distance = horizontal_distance(first, target)
    consistent = True
    flying_samples = 0
    samples = 0
    deadline = time.monotonic() + seconds
    state = first
    while time.monotonic() < deadline:
        time.sleep(0.5)
        state = manager_probe()
        samples += 1
        flying_samples += int(bool(state.get("fallFlying")))
        mismatch = {key: state.get(key) for key, value in expect.items() if state.get(key) != value}
        if mismatch:
            consistent = False
            log("PROGRESS MISMATCH", json.dumps(mismatch))
    end_distance = horizontal_distance(state, target)
    gained = None if start_distance is None or end_distance is None else round(start_distance - end_distance, 1)
    return {
        "gained": gained,
        "flyingRatio": round(flying_samples / samples, 2) if samples else 0,
        "consistent": consistent,
        "ok": bool(consistent and gained is not None and gained >= MIN_PROGRESS and samples and flying_samples / samples >= 0.8),
    }


def begin_flight(replenish: bool) -> tuple[tuple[int, int, int], int]:
    """Platform, settings and a glide; returns the platform position and the y of its floor."""
    x, y, z = prepare_platform()
    configure_travel(y, replenish)
    return (x, y, z), y


# ---------------------------------------------------------------- phases

def phase_reconnect(result: dict, seq: int) -> None:
    (x, y, z), _ = begin_flight(replenish=False)
    install_fireworks()
    start_gliding(y)
    target = (x + 10000, y, z + 10000)
    start_travel(target)
    before = wait_for(working, 60, "reconnect: working before leave")
    result["before"] = before
    if before.get("timedOut"):
        raise RuntimeError("the travel never reached its pitch-40 loop before leaving")

    world = latest_world_name()
    client.call("local_world", action="leave", waitMillis=30000)
    time.sleep(1.0)
    away = manager_probe()
    result["away"] = away
    log("AWAY", json.dumps(away))

    # leaving saved the world, so it is now the most recently played one
    join_world(latest_world_name() or world)
    after = wait_for(lambda s: s.get("inWorld") and not s.get("taskPaused"), 30, "reconnect: resumed")
    result["afterJoin"] = after
    rewoken = wait_for(working, 90, "reconnect: working after join")
    result["workingAfterJoin"] = not rewoken.get("timedOut")
    same = {"infoId": before["infoId"], "taskId": before["taskId"], "taskClass": TASK_CLASS}
    progress = observe_progress(target, 10, same) if result["workingAfterJoin"] else {"ok": False}
    result["progress"] = progress
    result["reloadLogged"] = seen(seq, RELOAD_LOG_HINT)
    result["pass"] = bool(
        # away: the same task, paused and still started (listeners kept), the info still running
        not away.get("inWorld")
        and away.get("taskPaused")
        and away.get("taskStarted")
        and away.get("infoId") == before["infoId"]
        and away.get("taskId") == before["taskId"]
        and away.get("taskInfoId") == before["infoId"]
        and away.get("infoStop") is False
        # back: the same task and info resumed, then flying toward the target again
        and not after.get("timedOut")
        and after.get("taskId") == before["taskId"]
        and after.get("infoId") == before["infoId"]
        and result["reloadLogged"]
        and progress["ok"]
    )


def phase_replenish(result: dict, seq: int) -> None:
    (x, y, z), _ = begin_flight(replenish=True)
    initial_boxes = install_replenish_supply()
    start_gliding(y)
    target = (x + 10000, y, z + 10000)
    start_travel(target)
    started = wait_for(lambda s: s.get("taskStarted") and s.get("infoId") is not None, 10, "replenish: started")
    result["started"] = started
    flows = ["IDLE"]
    paused_during_flow = True
    deadline = time.monotonic() + 120
    state = started
    health_dead = False
    while time.monotonic() < deadline:
        state = manager_probe()
        flow = state.get("flow")
        if flow != flows[-1]:
            flows.append(flow)
            log("FLOW", json.dumps(state))
        if flow in ("LANDING", "REPLENISHING"):
            paused_during_flow = paused_during_flow and bool(state.get("taskPaused"))
        health = player_health()
        health_dead = health_dead or (health is not None and health <= 0)
        if "REPLENISHING" in flows and flow == "IDLE":
            break
        time.sleep(0.25)
    result["flows"] = flows
    result["pausedDuringFlow"] = paused_during_flow
    done = manager_probe()
    result["afterReplenish"] = done
    refly = wait_for(lambda s: s.get("fallFlying"), 30, "replenish: flying again")
    result["flyingAgain"] = not refly.get("timedOut")
    sample = inventory_probe()
    storage = nearby_storage_blocks()
    ender_boxes = ender_shulker_count()
    result.update(
        {
            "completeLogged": seen(seq, REPLENISH_COMPLETE_LOG_HINT),
            "fireworksByDuration": sample.get("fireworks", {}),
            "shulkerBoxesInEnderChest": ender_boxes,
            "initialShulkerBoxes": initial_boxes,
            "nearbyStorageBlockCount": len(storage),
            "died": death_seen(seq, health_dead),
        }
    )
    result["pass"] = bool(
        "REPLENISHING" in flows
        and paused_during_flow
        and done.get("flow") == "IDLE"
        and result["completeLogged"]
        # the same info and task continue: resumed, not resubmitted
        and done.get("infoId") == started.get("infoId")
        and done.get("taskId") == started.get("taskId")
        and done.get("taskStarted")
        and not done.get("taskPaused")
        and done.get("infoStop") is False
        and result["flyingAgain"]
        and sample.get("fireworks", {}).get("3", 0) >= 64
        and ender_boxes == initial_boxes
        and not storage
        and not result["died"]
    )


def phase_switch_mode(result: dict, seq: int) -> None:
    (x, y, z), _ = begin_flight(replenish=False)
    install_fireworks()
    start_gliding(y)
    target = (x + 10000, y, z + 10000)
    start_travel(target)
    before = wait_for(working, 60, "switch-mode: working")
    result["before"] = before
    if before.get("timedOut"):
        raise RuntimeError("the travel never reached its pitch-40 loop")
    remember_current("switch")
    switch_seq = chat_seq()
    set_settings({"control-type": OTHER_MODE})
    same = {
        "infoId": before["infoId"],
        "taskId": before["taskId"],
        "taskClass": TASK_CLASS,
        "taskStarted": True,
        "taskPaused": False,
        "startWork": True,
    }
    progress = observe_progress(target, 10, same)
    result["progress"] = progress
    remembered = remembered_probe("switch")
    result["remembered"] = remembered
    messages = chat_since(switch_seq)
    result["restartLogged"] = any(
        CANCEL_CURRENT_LOG_HINT in message or MODE_LOG_HINT in message for message in messages
    )
    result["pass"] = bool(
        progress["ok"]
        and not result["restartLogged"]
        and remembered.get("infoStop") is False
        and remembered.get("taskHoldsInfo")
        # the factory stays bound to the type the travel was submitted with
        and remembered.get("createdTaskClass") == TASK_CLASS
    )


def phase_double_submit(result: dict, seq: int) -> None:
    (x, y, z), _ = begin_flight(replenish=False)
    install_fireworks()
    start_gliding(y)
    first_target = (x + 10000, y, z + 10000)
    start_travel(first_target)
    first = wait_for(working, 60, "double-submit: first working")
    result["first"] = first
    if first.get("timedOut"):
        raise RuntimeError("the first travel never reached its pitch-40 loop")
    remember_current("first")

    second_target = (x - 10000, y, z - 10000)
    second_seq = chat_seq()
    start_travel(second_target)
    right_after = manager_probe()
    result["rightAfterSecond"] = right_after
    first_after = remembered_probe("first")
    result["firstAfterSecond"] = first_after
    result["cancelCurrentLogged"] = seen(second_seq, CANCEL_CURRENT_LOG_HINT)
    second = wait_for(working, 60, "double-submit: second working")
    result["second"] = second
    progress = (
        observe_progress(
            second_target,
            10,
            {"infoId": right_after["infoId"], "taskId": right_after["taskId"], "taskClass": TASK_CLASS},
        )
        if not second.get("timedOut")
        else {"ok": False}
    )
    result["progress"] = progress
    result["pass"] = bool(
        # the first travel is cancelled, not finished, and its task unregistered
        first_after.get("infoStop") is True
        and first_after.get("cancelDone") is True
        and first_after.get("finishDone") is False
        and first_after.get("taskHoldsInfo") is False
        and result["cancelCurrentLogged"]
        # the second has a new task, started for the new info
        and right_after.get("infoId") not in (None, first["infoId"])
        and right_after.get("taskId") not in (None, first["taskId"])
        and right_after.get("taskClass") == TASK_CLASS
        and right_after.get("taskStarted")
        and not right_after.get("taskPaused")
        and right_after.get("taskInfoId") == right_after.get("infoId")
        and right_after.get("infoStop") is False
        and progress["ok"]
    )


PHASES = {
    "reconnect": phase_reconnect,
    "replenish": phase_replenish,
    "switch-mode": phase_switch_mode,
    "double-submit": phase_double_submit,
}


def run_phase(phase: str) -> dict:
    result: dict = {"phase": phase, "pass": False}
    seq = chat_seq()
    started_at = time.monotonic()
    try:
        PHASES[phase](result, seq)
    except Exception as exc:  # noqa: BLE001 - retain one RESULT record for each selected phase
        result["pass"] = False
        result["error"] = repr(exc)
        log("PHASE ERROR", phase, repr(exc))
    finally:
        result["elapsed"] = round(time.monotonic() - started_at, 1)
        for step in (lambda: client.call("input"), cancel_travel, lambda: cmd("/effect clear @s")):
            try:
                if in_world():
                    step()
            except Exception as exc:  # noqa: BLE001
                log("cleanup error", repr(exc))
    log("RESULT", json.dumps(result, ensure_ascii=False))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TravelManager lifecycle controller-MCP phases.")
    add_kit_path_arg(parser)
    parser.add_argument("--phase", choices=[*PHASES, "all"], default="all")
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--out", default=str(LOG_DIR / "test-travel-lifecycle.log"))
    args = parser.parse_args()

    global client
    client = McpClient(url=args.url)
    results: list[dict] = []
    selected = list(PHASES) if args.phase == "all" else [args.phase]
    original_settings: dict | None = None
    try:
        client.wait_ready(timeout=60)
        ensure_world()
        if client.call("connection").get("singleplayer") is False:
            raise RuntimeError("needs a local (singleplayer) world: the reconnect phase leaves and rejoins it")
        original_settings = settings_snapshot()
        log("ORIGINAL SETTINGS", json.dumps(original_settings, ensure_ascii=False))
        for phase in selected:
            if not in_world():
                ensure_world()
            results.append(run_phase(phase))
    except Exception as exc:  # noqa: BLE001
        log("SCRIPT ERROR", repr(exc))
        if not results:
            for phase in selected:
                failed = {"phase": phase, "pass": False, "error": repr(exc)}
                log("RESULT", json.dumps(failed, ensure_ascii=False))
                results.append(failed)
    finally:
        if original_settings is not None:
            try:
                set_settings(original_settings)
            except Exception as exc:  # noqa: BLE001
                log("restore settings error", repr(exc))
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
