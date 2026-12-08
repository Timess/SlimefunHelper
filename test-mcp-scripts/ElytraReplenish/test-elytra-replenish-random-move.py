#!/usr/bin/env python3
"""Controller-MCP robustness test: ElytraReplenish while the player moves around at random.

Same setup and pass conditions as the full-supply phase of test-elytra-replenish.py (Elytra at 10% with
Mending, shulker supply in the ender chest), but while the replenish runs the script keeps pushing the
player in random directions inside a radius around the start point ("effective range"). Moves are sent
with the `input` tool (WASD + optional jump for a random duration); while a container screen is open the
input tool refuses movement, so the script then nudges the player with a small client velocity instead.
A random yaw is also set now and then. Every replenish step (mine, place, open screen, pick up drops)
must cope with that: the run passes only when the future completes normally within the time limit with
the full supply result and no storage block left behind.

Each sample also records the manager's current task class, so a stuck run shows where it stopped.
Results: one JSON RESULT line per round, plus SUMMARY; the log goes to test-mcp-scripts/logs/.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import random
import sys
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import DEFAULT_URL, McpClient  # noqa: E402

# reuse the platform / supply / probe helpers of the base ElytraReplenish test
_BASE_PATH = Path(__file__).resolve().with_name("test-elytra-replenish.py")
_spec = importlib.util.spec_from_file_location("elytra_replenish_base", _BASE_PATH)
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

MODULE = base.MODULE
MODULE_CLASS = base.MODULE_CLASS
ELYTRA = base.ELYTRA
XP_BOTTLE = base.XP_BOTTLE
ENDER_CHEST = base.ENDER_CHEST

client: McpClient
log_lines: list[str] = []


def log(*parts: object) -> None:
    line = " ".join(str(part) for part in parts)
    print(line, flush=True)
    log_lines.append(line)


# the base helpers log into their own list; route them here as well
base.log = log

STATE_JS = (
    f"var E = Java.type('{MODULE_CLASS}');"
    "var F = globalThis.__elytraReplenishFuture;"
    "var mf = E.INSTANCE.getClass().getDeclaredField('manager');"
    "mf.setAccessible(true);"
    "var m = mf.get(E.INSTANCE);"
    "var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager');"
    "var tf = RM.class.getDeclaredField('currentTask');"
    "tf.setAccessible(true);"
    "var t = tf.get(m);"
    "var screen = mc.currentScreen == null ? null : String(mc.currentScreen.getClass().getSimpleName());"
    "JSON.stringify({done:F.isDone(), exceptional:F.isCompletedExceptionally(), cancelled:F.isCancelled(),"
    " active:m.isReplenishing(), task: t == null ? null : String(t.getClass().getName()), screen: screen});"
)

MOVE_KEYS = ["forward", "back", "left", "right"]


def horizontal_offset(anchor: tuple[float, float]) -> tuple[float, float, float, float]:
    """Return (dx, dz, distance, yaw) of the player relative to the anchor."""
    p = base.pose()
    position = p.get("position", {})
    dx = float(position.get("x", 0)) - anchor[0]
    dz = float(position.get("z", 0)) - anchor[1]
    return dx, dz, math.hypot(dx, dz), float(p.get("yaw", 0.0))


def keys_towards(yaw: float, tx: float, tz: float) -> list[str]:
    """WASD keys that move the player along world direction (tx, tz) given its yaw."""
    rad = math.radians(yaw)
    # Minecraft: forward = (-sin(yaw), cos(yaw)), left = (cos(yaw), sin(yaw))
    forward = -math.sin(rad) * tx + math.cos(rad) * tz
    left = math.cos(rad) * tx + math.sin(rad) * tz
    keys = []
    if abs(forward) > 0.3:
        keys.append("forward" if forward > 0 else "back")
    if abs(left) > 0.3:
        keys.append("left" if left > 0 else "right")
    return keys or ["forward"]


def velocity_nudge(tx: float, tz: float, strength: float) -> None:
    length = math.hypot(tx, tz) or 1.0
    vx = tx / length * strength
    vz = tz / length * strength
    base.execute_js(
        f"if (mc.player != null) mc.player.addVelocity({vx:.4f}, 0.0, {vz:.4f});"
        "JSON.stringify({ok:true});"
    )


def random_move(rng: random.Random, anchor: tuple[float, float], radius: float, stats: dict) -> None:
    """One random disturbance; heads back towards the anchor when at the edge of the radius."""
    dx, dz, distance, yaw = horizontal_offset(anchor)
    stats["maxDistance"] = max(stats["maxDistance"], round(distance, 2))
    if distance > radius:
        # outside the effective range: go back towards the anchor
        tx, tz = -dx, -dz
        stats["returns"] += 1
    else:
        angle = rng.uniform(0, 2 * math.pi)
        tx, tz = math.cos(angle), math.sin(angle)
    if rng.random() < 0.25:
        # whole degrees: Graal only converts a JS number to a Java float without loss
        new_yaw = rng.randint(-180, 179)
        try:
            base.execute_js(f"if (mc.player != null) mc.player.setYaw({new_yaw}); JSON.stringify({{ok:true}});")
            stats["yawChanges"] += 1
            yaw = float(new_yaw)
        except Exception as exc:  # noqa: BLE001 - a failed disturbance must not end the round
            stats["disturbErrors"] += 1
            log("YAW ERROR", repr(exc))
    duration = rng.randint(150, 600)
    keys = keys_towards(yaw, tx, tz)
    args = {key: True for key in keys}
    if rng.random() < 0.2:
        args["jump"] = True
    try:
        client.call("input", durationMillis=duration, **args)
        stats["inputMoves"] += 1
    except Exception as exc:  # noqa: BLE001 - a screen is open: the input tool refuses movement
        stats["inputRefused"] += 1
        try:
            velocity_nudge(tx, tz, 0.25)
            stats["velocityNudges"] += 1
        except Exception as nudge_exc:  # noqa: BLE001
            stats["disturbErrors"] += 1
            log("NUDGE ERROR", repr(nudge_exc))
        if stats["inputRefused"] <= 3:
            log("INPUT REFUSED", repr(exc))


def run_round(index: int, duration: float, radius: float, seed: int) -> dict:
    phase = f"random-move-{index}"
    rng = random.Random(seed)
    result: dict = {"phase": phase, "pass": False, "seed": seed, "radius": radius, "duration": duration}
    seq = base.chat_seq()
    started_at = time.monotonic()
    health_dead = False
    timed_out = False
    stats = {
        "inputMoves": 0,
        "inputRefused": 0,
        "velocityNudges": 0,
        "yawChanges": 0,
        "returns": 0,
        "disturbErrors": 0,
        "maxDistance": 0.0,
    }
    tasks_seen: dict[str, int] = {}
    last_task = None
    last_task_since = time.monotonic()
    longest_task_stall = 0.0
    try:
        x, y, z = base.prepare_platform()
        anchor = (x + 0.5, z + 0.5)
        cmd = base.cmd
        cmd(
            f'/item replace entity @s armor.chest with {ELYTRA}'
            '[damage=389,enchantments={"minecraft:mending":1}]'
        )
        initial_boxes = base.fill_supply("full-supply")
        threshold = 2
        base.setup_replenish_settings(threshold)
        cmd("/gamemode survival")
        cmd("/effect give @s minecraft:resistance infinite 4 true")
        client.call("slimefunhelper", action="enable", module=MODULE)
        start = base.execute_js(
            f"var E = Java.type('{MODULE_CLASS}');"
            "globalThis.__elytraReplenishFuture = E.INSTANCE.requestReplenish();"
            "JSON.stringify({started:true});"
        )
        log("START", json.dumps({"phase": phase, "platform": [x, y, z], "boxes": initial_boxes, "js": start}))

        deadline = time.monotonic() + duration
        future_done = False
        while time.monotonic() < deadline:
            state = base.execute_js(STATE_JS)
            if not isinstance(state, dict):
                raise RuntimeError(f"unexpected replenish state: {state!r}")
            future_done = bool(state.get("done"))
            task = state.get("task")
            now = time.monotonic()
            if task != last_task:
                longest_task_stall = max(longest_task_stall, now - last_task_since)
                last_task, last_task_since = task, now
                if task:
                    tasks_seen[task] = tasks_seen.get(task, 0) + 1
            health = base.player_info().get("health")
            health_dead = health_dead or (health is not None and float(health) <= 0)
            log("SAMPLE", json.dumps({"phase": phase, **state, "health": health, **stats}))
            if future_done:
                break
            random_move(rng, anchor, radius, stats)
            time.sleep(rng.uniform(0.1, 0.5))
        else:
            timed_out = True
        longest_task_stall = max(longest_task_stall, time.monotonic() - last_task_since)
        # stop any held movement before reading the result
        try:
            client.call("input")
        except Exception:  # noqa: BLE001
            pass

        sample = base.inventory_probe()
        ender = base.ender_item_counts()
        storage = base.nearby_storage_blocks()
        future_state = base.execute_js(
            "var F = globalThis.__elytraReplenishFuture;"
            "var err = null;"
            "if (F.isCompletedExceptionally()) { try { F.join(); } catch (e) { err = String(e); } }"
            "JSON.stringify({done:F.isDone(), exceptional:F.isCompletedExceptionally(), cancelled:F.isCancelled(),"
            " error: err});"
        )
        fireworks = sample.get("fireworks", {})
        elytra_ratio = (
            sample["chestElytraRemaining"] / sample["chestElytraMax"]
            if sample.get("chestElytraRemaining") is not None and sample.get("chestElytraMax")
            else 0
        )
        result.update(
            {
                "elapsed": round(time.monotonic() - started_at, 1),
                "future": future_state,
                "timedOut": timed_out,
                "lastTask": last_task,
                "longestTaskStallSeconds": round(longest_task_stall, 1),
                "tasksSeen": tasks_seen,
                "movement": stats,
                "initialShulkerBoxes": initial_boxes,
                "shulkerBoxesInEnderChest": ender.get("minecraft:shulker_box", 0),
                "chestElytraRemainingRatio": round(elytra_ratio, 3),
                "totemsInventoryAndOffhand": sample.get("totems", 0),
                "fireworksByDuration": fireworks,
                "xpBottlesInBackpack": sample.get("counts", {}).get(XP_BOTTLE, 0),
                "enderChestInBackpack": sample.get("counts", {}).get(ENDER_CHEST, 0),
                "nearbyStorageBlocks": storage,
                "deaths": base.deaths_seen(seq, health_dead),
            }
        )
        result["pass"] = bool(
            future_state.get("done")
            and not future_state.get("exceptional")
            and not timed_out
            and stats["inputMoves"] + stats["velocityNudges"] > 0
            and elytra_ratio >= 0.8
            and sample.get("totems", 0) >= threshold
            and fireworks.get("3", 0) >= 64
            and sample.get("counts", {}).get(XP_BOTTLE, 0) == 0
            and result["shulkerBoxesInEnderChest"] == initial_boxes
            and sample.get("counts", {}).get(ENDER_CHEST, 0) >= 1
            and not storage
            and result["deaths"] == 0
        )
    except Exception as exc:  # noqa: BLE001 - keep one RESULT record per round
        result["error"] = repr(exc)
        log("ROUND ERROR", phase, repr(exc))
    finally:
        for cleanup in (
            lambda: client.call("input"),
            lambda: client.call("slimefunhelper", action="disable", module=MODULE),
            lambda: base.cmd("/effect clear @s"),
        ):
            try:
                cleanup()
            except Exception as exc:  # noqa: BLE001
                log("cleanup error", repr(exc))
    log("RESULT", json.dumps(result, ensure_ascii=False))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="ElytraReplenish under random player movement.")
    add_kit_path_arg(parser)
    parser.add_argument("--rounds", type=int, default=3, help="independent replenish runs (default: 3)")
    parser.add_argument("--duration", type=float, default=150, help="maximum seconds per round (default: 150)")
    parser.add_argument(
        "--radius", type=float, default=3.0, help="effective range: max horizontal blocks from the start (default: 3)"
    )
    parser.add_argument("--seed", type=int, default=None, help="base random seed (default: time based)")
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--out", default=str(LOG_DIR / "test-elytra-replenish-random-move.log"))
    args = parser.parse_args()
    if args.duration <= 0 or args.rounds <= 0 or args.radius <= 0:
        parser.error("--duration, --rounds and --radius must be greater than zero")

    global client
    client = McpClient(url=args.url)
    base.client = client
    seed = args.seed if args.seed is not None else int(time.time())
    results: list[dict] = []
    try:
        client.wait_ready(timeout=60)
        base.ensure_world()
        for index in range(args.rounds):
            results.append(run_round(index, args.duration, args.radius, seed + index))
    except Exception as exc:  # noqa: BLE001
        log("SCRIPT ERROR", repr(exc))
        if not results:
            failed = {"phase": "random-move-0", "pass": False, "error": repr(exc)}
            log("RESULT", json.dumps(failed, ensure_ascii=False))
            results.append(failed)
    finally:
        try:
            client.call("execute_js", action="close", session=base.SESSION)
        except Exception:  # noqa: BLE001
            pass
        summary = [
            {
                "phase": row.get("phase"),
                "pass": row.get("pass"),
                "seed": row.get("seed"),
                "elapsed": row.get("elapsed"),
                "lastTask": row.get("lastTask"),
                "error": row.get("error"),
            }
            for row in results
        ]
        log("SUMMARY", json.dumps(summary, ensure_ascii=False))
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return 1 if not results or any(not row.get("pass") for row in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
