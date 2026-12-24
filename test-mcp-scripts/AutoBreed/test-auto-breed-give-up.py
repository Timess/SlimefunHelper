#!/usr/bin/env python3
# Test flow: AutoBreed automation gives up on turtles it cannot get to and on feedings the server did not accept.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats.
#          The pen of test-auto-breed-turtle-pen.py with motionless (NoAI) turtles; "enable" and "enable-breed" off.
#   Steps: unreachable: a second closed pen shares the east wall. One turtle at that wall is also near the south
#          wall, one is only near the shared wall, one is at the free west wall.
#          cooldown: one turtle has 8 seconds of breeding cooldown left, one has 5 minutes.
#   Pass:  G1 the turtle near two walls is fed from the reachable one, the one at the west wall is fed too.
#          G2 the turtle behind the shared wall is not fed and the group rests instead of waiting for it.
#          G3 the first feeding of both turtles is not recorded; the first turtle is fed once its cooldown ends.
#          G4 the other turtle never gets a feed time, exactly one seagrass is used and the group rests.
#   Fail:  A check fails or a controller operation errors.
# Usage: python test-mcp-scripts/AutoBreed/test-auto-breed-give-up.py --kit-path <kit-path>
#        [--part unreachable|cooldown|all] [--url URL] [--world NAME] [--out FILE]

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
A, B, C = "sfh-turtle-a", "sfh-turtle-b", "sfh-turtle-c"


def run(client, args, results: list[bool]) -> None:
    def check(check_id: str, passed: bool, detail: str) -> None:
        results.append(passed)
        log("PASS" if passed else "FAIL", check_id, "-", detail)

    def prepare(turtles: list[tuple[str, float, float, int]]) -> None:
        cmd(client, "gamemode creative")
        cmd(client, "tp @s 0.5 200 0.5")
        time.sleep(1.0)
        cmd(client, "fill 8 199 -2 13 203 19 minecraft:air")
        base.build_pen(client, (0, 200, 0), 16, [], 0)
        cmd(client, f"kill @e[tag={base.TURTLE_TAG}]")
        for name, x, z, age in turtles:
            cmd(client, f"summon minecraft:turtle {x} 200 {z} {{NoAI:1b,Age:{age},PersistenceRequired:1b,"
                        f'CustomName:"{name}",Tags:["{base.TURTLE_TAG}"]}}')
        cmd(client, "clear @s")
        cmd(client, f"give @s {base.SEAGRASS} 16")
        cmd(client, "gamemode survival")
        cmd(client, "tp @s 0.5 200 0.5")

    def watch(limit: float) -> tuple[dict, dict, float | None]:
        """Runs automation until the group rests: last state, seconds until each feed time, seconds until the rest."""
        js(client, f"{base.MODULE_EXPR}.automationEnable.set(true); true")
        started, fed = time.monotonic(), {}
        while time.monotonic() - started < limit:
            state = base.poll_state(client, [A, B, C])
            for name, value in state["times"].items():
                if value and name not in fed:
                    fed[name] = round(time.monotonic() - started, 1)
            if state["stage"] == "WAIT_REFRESH":
                return state, fed, round(time.monotonic() - started, 1)
            time.sleep(0.25)
        return state, fed, None

    base.ensure_world(client, args.world)
    try:
        base.snapshot_and_configure(client)
        if args.part in ("all", "unreachable"):
            prepare([(A, 6.4, 14.5, 0), (B, 6.4, 9.5, 0), (C, 2.6, 12.5, 0)])
            cmd(client, "fill 8 199 0 12 199 17 minecraft:stone")
            for box in ("8 200 0 12 200 0", "8 200 17 12 200 17", "12 200 0 12 200 17"):
                cmd(client, f"fill {box} minecraft:oak_fence")
            state, fed, rest = watch(50)
            ruled_out = js(client, f"var f = {base.MODULE_EXPR}.getClass().getDeclaredField('unreachableStands');"
                                   f"f.setAccessible(true); f.get({base.MODULE_EXPR}).size()")
            check("G1", A in fed and C in fed and int(ruled_out) > 1, f"fed after={fed}; footholds ruled out={ruled_out}")
            check("G2", B in state["times"] and B not in fed and rest is not None,
                  f"rest after {rest}s; stage={state['stage']}; pos={state['pos']}")
            js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
        if args.part in ("all", "cooldown"):
            prepare([(A, 2.6, 5.5, 160), (B, 2.6, 7.5, 6000)])
            state, fed, rest = watch(55)
            check("G3", 8 <= fed.get(A, 0) <= 25, f"fed after={fed}")
            check("G4", B in state["times"] and B not in fed and state["seagrass"] == 15 and rest is not None,
                  f"rest after {rest}s; seagrass={state['seagrass']}/16")
    finally:
        try:
            js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
            cmd(client, f"kill @e[tag={base.TURTLE_TAG}]")
            cmd(client, "fill 8 199 -2 13 203 19 minecraft:air")
        finally:
            try:
                base.restore_settings(client)
            finally:
                client.call("execute_js", action="close", session=base.SESSION)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AutoBreed give-up checks.")
    base.add_kit_path_arg(parser)
    parser.add_argument("--part", choices=("all", "unreachable", "cooldown"), default="all")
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
        passed = len(results) == (4 if args.part == "all" else 2) and all(results)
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
