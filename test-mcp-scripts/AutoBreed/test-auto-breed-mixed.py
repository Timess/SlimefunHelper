#!/usr/bin/env python3
# Test flow: AutoBreed automation counts every food on its own and is not held up by a missing one.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats.
#          The fenced pen of test-auto-breed-turtle-pen.py with a closed floor: turtles, cows, pigs, chickens, a baby
#          turtle and a calf. The player has enough carrots, too little seagrass and no wheat or seeds. The chest
#          has several stacks of seagrass, wheat and carrots, but no seeds.
#   Steps: 1. Start automation and wait until everything but the chickens is fed.
#          2. Put seeds into the chest and wait for the automatic retry (600 ticks) to feed the chickens.
#   Pass:  X1 turtles, cows and pigs are fed although the seeds are missing.
#          X2 the player walks no route while only unfeedable animals are left, and plans no round for them.
#          X3 seagrass and wheat were taken one stack each, carrots (enough carried) not at all.
#          X4 the chickens are fed after the refill.
#          X5 no baby was fed: automation.feed-baby is off, while the manual enable-feed-baby is on.
#          X6 each food was used exactly once per adult.
#          X7 with one seed for three chickens no round holds the other two.
#   Fail:  A check fails or a controller operation errors.
# Usage: python test-mcp-scripts/AutoBreed/test-auto-breed-mixed.py --kit-path <kit-path> [--url URL] [--world NAME]
#        [--out FILE]

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


manual = load("manual", "test-auto-breed-manual.py")
base = manual.base
log, js, cmd = base.log, base.js, base.cmd

ORIGIN = (0, 200, 0)
ADULTS = {"turtle": ("seagrass", 3), "cow": ("wheat", 3), "pig": ("carrot", 3), "chicken": ("wheat_seeds", 3)}
CARRIED = {"seagrass": 1, "wheat": 0, "carrot": 10, "wheat_seeds": 1}
CHEST = {"seagrass": 128, "wheat": 128, "carrot": 128, "wheat_seeds": 0}
BABIES = ("turtle", "cow")


def names(kind: str) -> list[str]:
    return [f"sfh-m-{kind}-{i}" for i in range(ADULTS[kind][1])]


def chest_counts(client) -> dict[str, int]:
    x, y, z = ORIGIN
    raw = " ".join(cmd(client, f"data get block {x - 1} {y} {z} Items", wait_ms=400))
    counts = dict.fromkeys(CHEST, 0)
    for compound in re.findall(r"\{([^{}]*)\}", raw):
        item = re.search(r'id\s*:\s*"minecraft:(\w+)"', compound)
        count = re.search(r"count\s*:\s*(\d+)", compound)
        if item and item.group(1) in counts:
            counts[item.group(1)] += int(count.group(1)) if count else 1
    return counts


def state(client) -> dict:
    return json.loads(str(js(
        client,
        f"var m = {base.MODULE_EXPR}; var p = mc.player;"
        "JSON.stringify({stage: String(m.getStageName()), round: Number(m.getRoundSize()),"
        " pos: [p.getX(), p.getZ()]})",
    )))


def diagnose_chickens(client, chickens: list[str]) -> list:
    code = base.entity_scan_code(chickens).replace("e instanceof Turtle && ", "")
    original, base.entity_scan_code = base.entity_scan_code, lambda _: code
    try:
        return base.diagnose(client, chickens)
    finally:
        base.entity_scan_code = original


def run(client, args, results: list[bool]) -> None:
    def check(check_id: str, passed: bool, detail: str) -> None:
        results.append(passed)
        log("PASS" if passed else "FAIL", check_id, "-", detail)

    base.ensure_world(client, args.world)
    x, y, z = ORIGIN
    try:
        base.snapshot_and_configure(
            client,
            "{enableFeedBaby:true,entityWhitelist:new (Java.type('me.matl114.hacks.utils.config.EntityTypeEntrySet'))("
            "new (Java.type('me.matl114.hacks.utils.config.Regex'))('^(turtle|cow|pig|chicken)$'))}",
        )
        cmd(client, "gamemode creative")
        cmd(client, f"tp @s {x + 0.5} {y} {z + 0.5}")
        time.sleep(1.0)
        base.build_pen(client, ORIGIN, 16, [], 0)
        cmd(client, f"kill @e[tag={base.TURTLE_TAG}]")
        cmd(client, f"kill @e[tag={manual.TAG}]")
        cmd(client, f"fill {x + 2} {y - 1} {z + 2} {x + 6} {y - 1} {z + 15} minecraft:stone")
        slot = 0
        for food, count in CHEST.items():
            for _ in range(count // 64):
                cmd(client, f"item replace block {x - 1} {y} {z} container.{slot} with minecraft:{food} 64", wait_ms=100)
                slot += 1
        row = 0
        for kind in ADULTS:
            for name in names(kind):
                # an animal as small as a chicken is out of reach in the middle column: keep them still at the walls
                still = kind == "chicken"
                column = 2.8 + (3.4 if row % 2 else 0) if still else 2.8 + 1.7 * (row % 3)
                cmd(client, f"summon minecraft:{kind} {x + column} {y} {z + 3.5 + 3 * (row // 3)} "
                            f'{{NoAI:{int(still)}b,Age:0,PersistenceRequired:1b,CustomName:"{name}",Tags:["{manual.TAG}"]}}', wait_ms=100)
                row += 1
        for i, kind in enumerate(BABIES):
            cmd(client, f"summon minecraft:{kind} {x + 3.5 + i} {y} {z + 14} {{Age:-24000,PersistenceRequired:1b,"
                        f'CustomName:"sfh-m-baby-{kind}",Tags:["{manual.TAG}"]}}', wait_ms=100)
        cmd(client, "clear @s")
        for food, count in CARRIED.items():
            if count:
                cmd(client, f"give @s minecraft:{food} {count}", wait_ms=100)
        cmd(client, "gamemode survival")
        cmd(client, f"tp @s {x + 0.5} {y} {z + 0.5}")
        time.sleep(0.5)
        js(client, f"{base.MODULE_EXPR}.automationEnable.set(true); true")

        first = [n for kind in ADULTS if kind != "chicken" for n in names(kind)]
        chickens = names("chicken")

        def fed() -> set[str]:
            return {n for n, record in manual.limits(client).items() if record["time"]}

        rounds, deadline = [], time.monotonic() + 45
        while time.monotonic() < deadline:
            now, done = state(client), fed()
            if now["round"]:
                rounds.append(now["round"])
            if set(first) <= done and now["stage"] == "PAUSE" and now["round"] == 0:
                break
            time.sleep(0.4)
        time.sleep(1.5)
        done = fed()
        check("X1", set(first) <= done, f"fed={sorted(done)}; missing={sorted(set(first) - done)}")
        check("X7", len(done & set(chickens)) == 1 and bool(rounds) and max(rounds) <= len(first) + 1,
              f"chickens fed with one seed={sorted(done & set(chickens))}; largest round={max(rounds, default=0)}")
        idle = [state(client)]
        for _ in range(6):
            time.sleep(0.5)
            idle.append(state(client))
        moved = max(abs(s["pos"][i] - idle[0]["pos"][i]) for s in idle for i in (0, 1))
        check("X2", all(s["round"] == 0 for s in idle) and moved < 0.5,
              f"stages={[s['stage'] for s in idle]}; moved={moved:.2f}")
        chest = chest_counts(client)
        taken = {food: CHEST[food] - count for food, count in chest.items()}
        check("X3", taken == {"seagrass": 64, "wheat": 64, "carrot": 0, "wheat_seeds": 0}, f"taken={taken}")

        cmd(client, f"item replace block {x - 1} {y} {z} container.26 with minecraft:wheat_seeds 16")
        started = time.monotonic()
        stages = []
        while time.monotonic() - started < 50 and not set(chickens) <= fed():
            now = state(client)
            if not stages or stages[-1] != now["stage"]:
                stages.append(now["stage"])
                log("STAGE", f"{time.monotonic() - started:.1f}s", now, "seeds held",
                    manual.food_counts(client)["wheat_seeds"])
                if now["stage"] == "WAIT_REFRESH":
                    for row in diagnose_chickens(client, chickens):
                        log("DIAG", row)
            time.sleep(0.4)
        done = fed()
        check("X4", set(chickens) <= done, f"chickens={sorted(done & set(chickens))}; {time.monotonic() - started:.0f}s")
        babies = {n: r["count"] for n, r in manual.limits(client).items() if n.startswith("sfh-m-baby-")}
        check("X5", len(babies) == 2 and not any(babies.values()), f"baby feed counts={babies}")
        js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
        held, chest = manual.food_counts(client), chest_counts(client)
        used = {food: CARRIED[food] + CHEST[food] + (16 if food == "wheat_seeds" else 0) - held[food] - chest[food]
                for food in CHEST}
        check("X6", used == {food: count for food, count in ADULTS.values()}, f"used={used}")
    finally:
        try:
            js(client, f"{base.MODULE_EXPR}.automationEnable.set(false); true")
            cmd(client, f"kill @e[tag={manual.TAG}]")
        finally:
            try:
                base.restore_settings(client)
            finally:
                client.call("execute_js", action="close", session=base.SESSION)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AutoBreed mixed animal automation checks.")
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
        passed = len(results) == 7 and all(results)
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
