#!/usr/bin/env python3
# Test flow: AutoBreed automation gives an animal that is out of reach a short time to come closer, then rests.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats.
#          The pen of test-auto-breed-turtle-pen.py with two motionless (NoAI) turtles: one beside the wall and one
#          exactly in the middle, which no wall is close enough to.
#   Steps: 1. Start automation; the turtle at the wall is fed. Wait for WAIT_REFRESH.
#          2. Start automation again and move the middle turtle to the wall 4 seconds later.
#   Pass:  R1 the middle turtle is never fed and the group rests about 10 seconds after the last feeding.
#          R2 the turtle that comes within reach in time is fed before the group rests.
#          R3 on an open strip a turtle that leaves the search radius while the player walks to it is not followed,
#             and one that is outside from the start is not visited (pen-only off, radius 32).
#   Fail:  A check fails or a controller operation errors.
# Usage: python test-mcp-scripts/AutoBreed/test-auto-breed-reach.py --kit-path <kit-path> [--url URL] [--world NAME]
#        [--out FILE]

from __future__ import annotations

import argparse
import importlib.util
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("turtle_pen", HERE / "test-auto-breed-turtle-pen.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
log, js, cmd = base.log, base.js, base.cmd
WALL, MIDDLE = "sfh-turtle-wall", "sfh-turtle-middle"


def run(client, args, results: list[bool]) -> None:
    def check(check_id: str, passed: bool, detail: str) -> None:
        results.append(passed)
        log("PASS" if passed else "FAIL", check_id, "-", detail)

    def watch(move_after: float | None) -> tuple[dict, float | None]:
        """Runs automation until the group rests; returns the feed times and the seconds from feeding to rest."""
        js(client, f"{base.MODULE_EXPR}.automationEnable.set(true); true")
        started, wall_fed, moved = time.monotonic(), None, False
        while time.monotonic() - started < 25:
            state = base.poll_state(client, [WALL, MIDDLE])
            if wall_fed is None and state["times"].get(WALL):
                wall_fed = time.monotonic()
            if move_after is not None and wall_fed and not moved and time.monotonic() - wall_fed > move_after:
                moved = True
                cmd(client, f"tp @e[name={MIDDLE}] 2.6 200 8.5", wait_ms=50)
            if state["stage"] == "WAIT_REFRESH":
                js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
                return state["times"], time.monotonic() - wall_fed if wall_fed else None
            time.sleep(0.25)
        js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
        return state["times"], None

    def summon_turtles() -> None:
        cmd(client, f"kill @e[tag={base.TURTLE_TAG}]")
        for name, column in ((WALL, 2.6), (MIDDLE, 4.5)):
            cmd(client, f"summon minecraft:turtle {column} 200 {5.5 if name == WALL else 8.5} {{NoAI:1b,Age:0,"
                        f'PersistenceRequired:1b,CustomName:"{name}",Tags:["{base.TURTLE_TAG}"]}}')

    base.ensure_world(client, args.world)
    try:
        base.snapshot_and_configure(client)
        cmd(client, "gamemode creative")
        cmd(client, "tp @s 0.5 200 0.5")
        time.sleep(1.0)
        base.build_pen(client, (0, 200, 0), 16, [], 0)
        summon_turtles()
        cmd(client, "clear @s")
        cmd(client, f"give @s {base.SEAGRASS} 16")
        cmd(client, "gamemode survival")
        cmd(client, "tp @s 0.5 200 0.5")
        time.sleep(0.5)
        times, rest = watch(None)
        check("R1", times.get(MIDDLE) is None and rest is not None and 9 <= rest <= 14,
              f"feed times={times}; rest after {rest and round(rest, 1)}s")
        cmd(client, "tp @s 0.5 200 0.5")
        # fresh turtles: the server refuses to feed the ones that are still in love
        summon_turtles()
        time.sleep(0.5)
        times, rest = watch(4)
        check("R2", bool(times.get(MIDDLE)) and rest is not None, f"feed times={times}; rest after {rest and round(rest, 1)}s")

        cmd(client, f"kill @e[tag={base.TURTLE_TAG}]")
        cmd(client, "gamemode creative")
        cmd(client, "tp @s 0.5 200 -19.5")
        time.sleep(1.0)
        cmd(client, "fill -2 199 -80 2 199 -18 minecraft:stone")
        for name, row in ((WALL, -44.5), (MIDDLE, -58.5)):
            cmd(client, f"summon minecraft:turtle 0.5 200 {row} {{NoAI:1b,Age:0,PersistenceRequired:1b,"
                        f'CustomName:"{name}",Tags:["{base.TURTLE_TAG}"]}}')
        cmd(client, "gamemode survival")
        cmd(client, "tp @s 0.5 200 -19.5")
        js(client, f"{base.MODULE_EXPR}.penOnly.set(false); {base.MODULE_EXPR}.automationEnable.set(true); true")
        started, farthest, moved = time.monotonic(), 0.0, False
        while time.monotonic() - started < 20:
            state = base.poll_state(client, [WALL, MIDDLE])
            farthest = max(farthest, -19.5 - state["pos"][2])
            if farthest > 5 and not moved:
                moved = True
                cmd(client, f"tp @e[name={WALL}] 0.5 200 -70.5", wait_ms=50)
            if state["stage"] == "WAIT_REFRESH":
                break
            time.sleep(0.2)
        time.sleep(2)
        state = base.poll_state(client, [WALL, MIDDLE])
        farthest = max(farthest, -19.5 - state["pos"][2])
        check("R3", moved and farthest < 32 and state["stage"] == "WAIT_REFRESH" and not any(state["times"].values()),
              f"moved={moved}; farthest={farthest:.1f} blocks; stage={state['stage']}; feed times={state['times']}")
    finally:
        try:
            js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
            cmd(client, f"kill @e[tag={base.TURTLE_TAG}]")
        finally:
            try:
                base.restore_settings(client)
            finally:
                client.call("execute_js", action="close", session=base.SESSION)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AutoBreed out-of-reach checks.")
    base.add_kit_path_arg(parser)
    parser.add_argument("--url", default=base.DEFAULT_URL)
    parser.add_argument("--world", default=base.DEFAULT_WORLD)
    parser.add_argument("--out", default=str(base.LOG_DIR / (Path(__file__).stem + ".log")))
    args = parser.parse_args()
    results: list[bool] = []
    passed = False
    try:
        client = base.McpClient(url=args.url)
        client.wait_ready(timeout=60)
        run(client, args, results)
        passed = len(results) == 3 and all(results)
    except Exception as exc:
        log("SCRIPT ERROR", repr(exc))
    finally:
        log("SUMMARY", json.dumps({"passed": sum(results), "failed": len(results) - sum(results), "pass": passed}))
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("\n".join(base.log_lines) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
