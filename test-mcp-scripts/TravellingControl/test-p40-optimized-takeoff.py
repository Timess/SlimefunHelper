#!/usr/bin/env python3
# Test flow: ELYTRA_PITCH40_OPTIMIZED takes off through ElytraExtra.checkStartFallFlying with the elytra only in the
#   inventory (nothing on the chest).
#   Why: checkStartFallFlying now calls checkGliding once, and its ThreadLocal makes the switchFallFlying listener
#   onCheckStartAutoSwitch (priority 1, after the ElytraHandlers) swap an elytra in whatever the auto-switch setting,
#   marking autoSwitchTransaction.
#   Setup: local world with cheats; a stone platform; survival with resistance; one elytra and one stack of fireworks
#   (flight duration 3) in the main inventory, chest slot empty. ElytraExtra auto-switch, armor fly and glide blink
#   are turned off, so only onCheckStartAutoSwitch can put the elytra on. Travel: control-type
#   ELYTRA_PITCH40_OPTIMIZED, pitch-40 firework pull-up on, replenish off, height band platform+40 .. platform+80.
#   Steps: 1. start "travel to" a target 2000 blocks away while standing on the platform.
#          2. poll every 100 ms: the chain jumps (autoTakeoff on the ground), then in the air swaps the elytra onto
#             the chest and starts gliding.
#          3. keep polling: the pull-up launches fireworks and the task reaches startWork (above max height, falling).
#          4. cancel the travel, restore every changed setting.
#   Pass:  gliding starts within 15 s; at that moment the chest holds the elytra, it left its inventory slot, and
#          autoSwitchTransaction is true (with auto switch off only onCheckStartAutoSwitch sets it); then startWork
#          within 90 s with fewer fireworks than at start.
#          The first glide must hold until startWork: no 0.2 s sample on the ground or out of the glide (a
#          rocket fired only after landing wastes the takeoff); the rocket uses are logged with their tick and y.
#   Fail:  no gliding, gliding without the elytra on the chest, the transaction not set, a landing before
#          startWork, or no startWork.
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient  # noqa: E402

MODULE = "Travel"
SESSION = "test-p40-optimized-takeoff"
MODE = "ELYTRA_PITCH40_OPTIMIZED"
MANAGER_CLASS = "me.matl114.hacks.modules.move.TravelManager"
EXTRA_CLASS = "me.matl114.hacks.modules.move.ElytraExtra"
MOV_TASKS_CLASS = "me.matl114.hacks.MovTasks"
# ElytraExtra flags the test turns off, restored at the end
EXTRA_FLAGS = ["autoSwitch", "armorFly", "elytraBlinkEnable"]
# TravellingControl settings the test changes: config key -> field
TRAVEL_SETTINGS = {
    "control-type": "controlType",
    "min-height": "minHeight",
    "max-height": "maxHeight",
    "replenish-without-fireworks": "replenishWithoutFireworks",
    "pitch-40-firework-pullup": "pitch40FireworkPullup",
    "clear-target-when-exit": "clearTargetWhenExit",
}
ELYTRA_SLOT = 9  # main inventory, not hotbar
ROCKET_SLOT = 10

client: McpClient


def cmd(text: str, wait_ms: int = 250) -> list[str]:
    result = client.call("chat", text=text, waitMillis=wait_ms)
    return [entry.get("text") or "" for entry in result.get("feedback", [])]


def execute_js(code: str) -> object:
    value = client.call("execute_js", code=code, session=SESSION).get("value")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


JS_HELPERS = r"""
function field(obj, name) {
  if (obj == null) return null;
  var c = obj.getClass();
  while (c != null) {
    try { var f = c.getDeclaredField(name); f.setAccessible(true); return f.get(obj); }
    catch (e) { c = c.getSuperclass(); }
  }
  return null;
}
function control() {
  var f = Java.type('""" + MOV_TASKS_CLASS + r"""').class.getDeclaredField('travellingControl');
  f.setAccessible(true);
  return f.get(null);
}
var Registry = Java.type('net.minecraft.registry.Registries');
var Slot = Java.type('net.minecraft.entity.EquipmentSlot');
function itemId(stack) { return stack.isEmpty() ? 'empty' : String(Registry.ITEM.getId(stack.getItem())); }
"""


def probe() -> dict:
    code = JS_HELPERS + f"""
var TM = Java.type('{MANAGER_CLASS}').INSTANCE;
var EX = Java.type('{EXTRA_CLASS}').INSTANCE;
var task = TM.getCurrentTask();
var p = mc.player;
var inv = p.getInventory();
var rockets = 0;
for (var i = 0; i < 36; i++) {{
  var s = inv.getStack(i);
  if (itemId(s) == 'minecraft:firework_rocket') rockets += s.getCount();
}}
JSON.stringify({{
  tick: Java.type('me.matl114.managers.Tasks').getTick(),
  travelling: TM.isTravelling(),
  taskClass: task == null ? null : String(task.getClass().getSimpleName()),
  taskPaused: task == null ? null : task.isPause() == true,
  startWork: task == null ? null : field(task, 'startWork') == true,
  heightState: task == null ? null : ['TOO_LOW', 'TOO_HIGH', 'STABLE'][field(task, 'heightMachine').getState()],
  fallFlying: p.isFallFlying(),
  onGround: p.isOnGround(),
  chest: itemId(p.getEquippedStack(Slot.CHEST)),
  elytraSlot: itemId(inv.getStack({ELYTRA_SLOT - 9 + 9})),
  autoSwitchTransaction: EX.autoSwitchTransaction == true,
  autoSwitch: EX.autoSwitch.get() == true,
  rockets: rockets,
  y: p.getY(),
  vy: p.getVelocity().y
}});
"""
    value = execute_js(code)
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected probe result: {value!r}")
    return value


def snapshot_settings() -> tuple[dict, dict]:
    code = JS_HELPERS + f"""
var EX = Java.type('{EXTRA_CLASS}').INSTANCE;
var c = control();
JSON.stringify({{
  extra: {{{", ".join(f"'{name}': EX.{name}.get() == true" for name in EXTRA_FLAGS)}}},
  travel: {{{", ".join(f"'{key}': String(c.{name}.get())" for key, name in TRAVEL_SETTINGS.items())}}}
}});
"""
    value = execute_js(code)
    travel = {}
    for key, raw in value["travel"].items():
        if raw in ("true", "false"):
            travel[key] = raw == "true"
        elif raw.lstrip("-").isdigit():
            travel[key] = int(raw)
        else:
            travel[key] = raw
    return value["extra"], travel


def set_extra_flags(values: dict) -> None:
    assigns = " ".join(f"EX.{name}.set({'true' if value else 'false'});" for name, value in values.items())
    execute_js(f"var EX = Java.type('{EXTRA_CLASS}').INSTANCE; {assigns} 'ok';")


def set_travel_settings(values: dict) -> None:
    # set on the config refs directly: the controller's slimefunhelper bridge is built against an older module API
    # (NoClassDefFoundError BaseModule$WrapperConfigRef on this branch)
    assigns = []
    for key, value in values.items():
        name = TRAVEL_SETTINGS[key]
        if key == "control-type":
            assigns.append(
                f"c.{name}.set(Java.type('me.matl114.hacks.modules.move.TravellingControl$Type').valueOf('{value}'));"
            )
        elif isinstance(value, bool):
            assigns.append(f"c.{name}.set({'true' if value else 'false'});")
        else:
            assigns.append(f"c.{name}.set(Java.type('java.lang.Integer').valueOf({int(value)}));")
    execute_js(JS_HELPERS + "var c = control(); " + " ".join(assigns) + " 'ok';")


def travel_command(args: str) -> None:
    result = client.call("client_command", provider="slimefunhelper", args=args, waitMillis=500)
    if result.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle {args!r}: {result}")


def prepare() -> tuple[int, int, int]:
    cmd("/gamemode creative")
    pos = client.call("player", mode="pose").get("pose", {}).get("position", {})
    x, z = math.floor(float(pos.get("x", 0))), math.floor(float(pos.get("z", 0)))
    y = max(100, math.floor(float(pos.get("y", 80))) + 12)
    cmd(f"/fill {x - 8} {y - 1} {z - 8} {x + 8} {y + 4} {z + 8} air")
    cmd(f"/fill {x - 8} {y - 1} {z - 8} {x + 8} {y - 1} {z + 8} stone")
    cmd(f"/tp @s {x + 0.5} {y} {z + 0.5}", wait_ms=1000)
    cmd("/effect clear @s")
    cmd("/clear @s")
    cmd("/item replace entity @s armor.chest with air")
    cmd("/item replace entity @s weapon.offhand with air")
    cmd(f"/item replace entity @s inventory.{ELYTRA_SLOT - 9} with minecraft:elytra 1")
    cmd(
        f"/item replace entity @s inventory.{ROCKET_SLOT - 9} with "
        "minecraft:firework_rocket[fireworks={flight_duration:3}] 64"
    )
    cmd("/gamemode survival")
    cmd("/effect give @s minecraft:resistance infinite 4 true")
    time.sleep(1.0)
    return x, y, z


def main() -> int:
    global client
    parser = argparse.ArgumentParser(description=__doc__)
    add_kit_path_arg(parser)
    parser.add_argument("--takeoff-timeout", type=float, default=15.0)
    parser.add_argument("--work-timeout", type=float, default=90.0)
    args = parser.parse_args()

    client = McpClient()
    client.wait_ready(timeout=60)
    if not client.call("connection").get("inWorld"):
        raise SystemExit("join a local world with cheats first")

    extra_before, travel_before = snapshot_settings()
    print("SETTINGS BEFORE", json.dumps({"extra": extra_before, "travel": travel_before}), flush=True)
    result = {"pass": False}
    try:
        x, y, z = prepare()
        set_extra_flags({name: False for name in EXTRA_FLAGS})
        set_travel_settings(
            {
                "control-type": MODE,
                "pitch-40-firework-pullup": True,
                "replenish-without-fireworks": False,
                "clear-target-when-exit": False,
                "min-height": y + 40,
                "max-height": y + 80,
            }
        )
        start = probe()
        print("START", json.dumps(start), flush=True)
        if start["chest"] != "empty" or start["elytraSlot"] != "minecraft:elytra":
            raise RuntimeError(f"bad setup: {start}")

        target = (x + 2000, y, z)
        travel_command(f"travel to {target[0]} {target[1]} {target[2]}")

        # 2. takeoff
        takeoff = None
        trace = []
        deadline = time.monotonic() + args.takeoff_timeout
        while time.monotonic() < deadline:
            state = probe()
            trace.append({k: state[k] for k in ("tick", "onGround", "fallFlying", "chest", "autoSwitchTransaction", "y")})
            if state["fallFlying"]:
                takeoff = state
                break
            time.sleep(0.1)
        print("TAKEOFF TRACE", json.dumps(trace[-12:]), flush=True)
        print("TAKEOFF", json.dumps(takeoff), flush=True)
        result["takeoff"] = takeoff
        takeoff_ok = bool(
            takeoff
            and takeoff["chest"] == "minecraft:elytra"
            and takeoff["elytraSlot"] == "empty"
            and takeoff["autoSwitchTransaction"]
            and not takeoff["autoSwitch"]
        )
        result["takeoffOk"] = takeoff_ok

        # 3. pull-up to startWork
        work = None
        last = takeoff
        # after the takeoff: every rocket used (tick, y), and every sample back on the ground (a wasted takeoff)
        rocket_uses = []
        landings = []
        if takeoff:
            if takeoff["rockets"] < start["rockets"]:
                rocket_uses.append({"tick": takeoff["tick"], "y": round(takeoff["y"], 2), "atTakeoffSample": True})
            rockets = takeoff["rockets"]
            deadline = time.monotonic() + args.work_timeout
            while time.monotonic() < deadline:
                last = probe()
                if last["rockets"] < rockets:
                    rocket_uses.append(
                        {"tick": last["tick"], "y": round(last["y"], 2), "fallFlying": last["fallFlying"],
                         "onGround": last["onGround"]}
                    )
                    rockets = last["rockets"]
                if last["onGround"] or not last["fallFlying"]:
                    landings.append({"tick": last["tick"], "y": round(last["y"], 2), "onGround": last["onGround"]})
                if last["startWork"]:
                    work = last
                    break
                if not last["travelling"]:
                    break
                time.sleep(0.2)
        print("ROCKET USES", json.dumps(rocket_uses[:12]), flush=True)
        print("NOT GLIDING SAMPLES", len(landings), json.dumps(landings[:12]), flush=True)
        print("WORK", json.dumps(work or last), flush=True)
        result["work"] = work or last
        result["rocketUses"] = rocket_uses[:12]
        result["notGlidingSamples"] = len(landings)
        # the first takeoff must hold: no sample on the ground or out of the glide before startWork
        work_ok = bool(work and work["rockets"] < start["rockets"] and work["fallFlying"] and not landings)
        result["workOk"] = work_ok
        result["pass"] = takeoff_ok and work_ok
    finally:
        try:
            travel_command("travel cancel")
        except Exception as error:  # noqa: BLE001
            print("CANCEL FAILED", error, flush=True)
        set_extra_flags(extra_before)
        set_travel_settings(travel_before)
        print("SETTINGS RESTORED", json.dumps(snapshot_settings()), flush=True)
    print("RESULT", json.dumps(result), flush=True)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
