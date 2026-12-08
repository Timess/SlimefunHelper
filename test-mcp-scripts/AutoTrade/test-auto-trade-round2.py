#!/usr/bin/env python3
# Test flow: AutoTrade test (3) - second round after the refresh time (C3.3). In the same 48-cleric hall as
#            test-auto-trade-hall.py (functions reused from it), automation trades every cleric once, waits at the
#            anchor while the refresh time runs, and trades every cleric again once its own refresh time has passed.
#   Setup: same as test-auto-trade-hall.py (Fabric dev client with controller-mcp + JsRunner, local world with cheats,
#          default save "villager-test"). The player starts with an empty inventory; the supply chest holds 8x64
#          emerald blocks (two rounds need 3456 emeralds = 384 blocks). automation.refresh-time is set to
#          --refresh-time seconds (x20 ticks) for the test; AutoTrade settings are snapshotted and restored.
#   Steps: 1. Build the hall and start automation (the start becomes the anchor).
#          2. Round 1: wait until all 48 clerics are traded, AutoTrade is idle (PAUSE / WAIT_VILLAGER_REFRESH) and the
#             bottle total is stable.
#             Record every cleric's trade time (AutoTrade.getTradeTime).
#          3. Restock: the clerics have NoAI and cannot restock at their workstation, so the script resets the
#             experience-bottle offer's uses to 0 on every cleric (what a real restock does). This must happen before
#             the first cleric's refresh time ends, otherwise the run is aborted.
#          4. Cooldown: until (first round-1 trade time + refresh time - 1 s) poll only the stage (~0.1 s): PATH finds
#             no due cleric and AutoTrade waits in WAIT_VILLAGER_REFRESH at the anchor (no GO_STORE / STORE / CRAFT,
#             no trade time changes).
#          5. Round 2: WAIT_VILLAGER_REFRESH lasts one full refresh time from after the last round-1 trade, so every
#             cleric is due when PATH plans again; wait until every cleric has a newer trade time, AutoTrade is idle
#             and the bottle total is stable, or --timeout.
#   Checks: C1 round 1 trades all 48; C2 the run restocked in time; C3 cooldown waits in WAIT_VILLAGER_REFRESH at
#           the anchor with no trade; C4 round 2 re-trades all 48; C5 no cleric was re-traded before its own trade time +
#           refresh time; C6 1152 experience bottles in total; C7 3456 emeralds spent; C8 every bottle offer used up
#           again (uses 12); C9 ends in PAUSE at the anchor, inventory not busy, no screen; C10 no bottles left in
#           the inventory; C11 round 2 is one pass: a single trip back to the anchor (GO_STORE) after it started.
#   Pass:  every check passes.
#   Fail:  any check fails, or the controller/tool operation errors or times out.
#   Output: test-mcp-scripts/logs/test-auto-trade-round2.log by default (override with --out).
# Usage: python test-mcp-scripts/AutoTrade/test-auto-trade-round2.py --kit-path <kit-path> [--url URL] [--world NAME]
#        [--out FILE] [--refresh-time SECONDS] [--timeout SECONDS] [--emerald-block-amount N]

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("hall", HERE / "test-auto-trade-hall.py")
hall = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hall)

log = hall.log
js = hall.js
cmd = hall.cmd

SUPPLY_STACKS = 8
BOTTLES_PER_ROUND = 48 * 12
EMERALDS_PER_ROUND = 48 * 36
STAGE_CODE = (
    f"var m = {hall.MODULE_EXPR}; var f = m.getClass().getDeclaredField('machine'); f.setAccessible(true);"
    "['PATH','PAUSE','GO_STORE','STORE','CRAFT','WAIT_VILLAGER_REFRESH'][f.get(m).getState()]"
)
TRADE_TIMES_CODE = (
    f"var m = {hall.MODULE_EXPR}; var r = {{}}; for (var e of mc.world.getEntities()) {{"
    " if (e.hasCustomName()) { var n = e.getCustomName().getString(); if (n.startsWith('sfh-hall-')) {"
    " var t = m.getTradeTime(e); r[n] = t == null ? null : Number(t); } } }"
    " JSON.stringify(r)"
)


def read_trade_times(client) -> dict[str, float | None]:
    return {name: (None if t is None else float(t)) for name, t in json.loads(str(js(client, TRADE_TIMES_CODE))).items()}


def wait_round_done(client, discharge_positions, deadline: float, done, label: str, started: float) -> dict | None:
    """Poll until done(state) holds with AutoTrade idle, no screen and a bottle total stable for 12 polls."""
    previous_total = None
    stable = 0
    poll_index = 0
    stage_sequence: list[str] = []
    while time.monotonic() < deadline:
        state = hall.read_poll_state(client, discharge_positions)
        total = int(state["bottleTotal"])
        stable = stable + 1 if total == previous_total else 1
        previous_total = total
        if not stage_sequence or stage_sequence[-1] != state["stage"]:
            stage_sequence.append(state["stage"])
        poll_index += 1
        if poll_index % 4 == 1:
            log(
                "POLL", label, f"elapsed={time.monotonic() - started:.1f}s",
                f"pos=({float(state['x']):.2f},{float(state['z']):.2f})", f"traded={state['traded']}/48",
                f"bottleTotal={total}", f"emeralds={state['counts']['minecraft:emerald']}",
                f"emerald_blocks={state['counts']['minecraft:emerald_block']}", f"screen={state['screen']}",
                f"busy={state['busy']}", f"stage={state['stage']}",
            )
        if done(state) and state["screen"] == "null" and state["stage"] in hall.IDLE_STAGES and stable >= 12:
            log(label, "stage sequence:", "->".join(stage_sequence))
            state["stageSequence"] = stage_sequence
            return state
        time.sleep(0.5)
    log(label, "timed out; stage sequence:", "->".join(stage_sequence))
    return None


def run_tests(client, world_name: str, refresh_time: int, timeout: int, emerald_block_amount: int) -> list[dict]:
    results: list[dict] = []
    settings_snapshot_started = False

    def check(name: str, ok: bool, detail: str) -> None:
        entry = {"check": name, "pass": bool(ok), "detail": detail}
        results.append(entry)
        log("PASS" if ok else "FAIL", name, "-", detail)
        log("RESULT", json.dumps(entry, ensure_ascii=False))

    try:
        hall.ensure_world(client, world_name)
        js(client, f"{hall.MODULE_EXPR}.automationEnable.set(false); true")
        time.sleep(0.5)
        hall.close_screen(client)
        x, y, z = hall.origin_position(client)
        log("origin", json.dumps({"x": x, "y": y, "z": z}))
        log("mode", json.dumps({"refresh_time": refresh_time, "supply_stacks": SUPPLY_STACKS,
                                "emerald_block_amount": emerald_block_amount}))
        hall.build_hall(client, x, y, z, 0, True, SUPPLY_STACKS)
        supply_pos = (x - 1, y, z)
        discharge_positions = [(x + 1, y, z), (x + 1, y, z - 1)]

        settings_snapshot_started = True
        hall.snapshot_and_configure_autotrade(client, emerald_block_amount)
        js(client, f"{hall.MODULE_EXPR}.refreshTime.set({refresh_time * 20}); true")

        started = time.monotonic()
        deadline = started + timeout
        js(client, f"{hall.MODULE_EXPR}.automationEnable.set(true); true")

        # round 1
        round1_state = wait_round_done(client, discharge_positions, deadline,
                                       lambda s: s["traded"] == 48, "round1", started)
        round1_times = read_trade_times(client)
        traded1 = {name: t for name, t in round1_times.items() if t is not None}
        check("C1 round 1 trades all 48", round1_state is not None and len(traded1) == 48,
              f"traded={len(traded1)}/48 after {time.monotonic() - started:.1f}s")
        if round1_state is None or len(traded1) != 48:
            return results
        first_trade = min(traded1.values())
        last_trade = max(traded1.values())
        log("round 1 trade time span", f"{(last_trade - first_trade) / 1000:.1f}s")

        # restock the experience-bottle offer (index 3) of every cleric, as a workstation restock would
        cmd(client, "execute as @e[type=villager,tag=sfh-hall] run data modify entity @s Offers.Recipes[3].uses set value 0",
            wait_ms=500)
        now_ms = float(js(client, "Number(java.lang.System.currentTimeMillis())"))
        restock_margin = first_trade + refresh_time * 1000 - now_ms
        check("C2 restocked before the refresh time ends", restock_margin > 2000,
              f"restocked {restock_margin / 1000:.1f}s before the first cleric's refresh time ends (expect >2s);"
              " raise --refresh-time if this fails")
        if restock_margin <= 2000:
            return results

        # cooldown: nothing may happen until the first cleric's refresh time has passed
        cooldown_end_ms = first_trade + refresh_time * 1000 - 1000
        cooldown_stages: list[str] = []
        while float(js(client, "Number(java.lang.System.currentTimeMillis())")) < cooldown_end_ms:
            stage = str(js(client, STAGE_CODE))
            if not cooldown_stages or cooldown_stages[-1] != stage:
                cooldown_stages.append(stage)
            time.sleep(0.05)
        cooldown_state = hall.read_poll_state(client, discharge_positions)
        cooldown_times = read_trade_times(client)
        changed = [name for name, t in cooldown_times.items() if t != round1_times.get(name)]
        anchor_dist = math.hypot(float(cooldown_state["x"]) - (x + 0.5), float(cooldown_state["z"]) - (z + 0.5))
        check("C3 cooldown waits in WAIT_VILLAGER_REFRESH",
              bool(cooldown_stages) and cooldown_stages[-1] == "WAIT_VILLAGER_REFRESH"
              and not set(cooldown_stages) - {"PAUSE", "PATH", "WAIT_VILLAGER_REFRESH"}
              and not changed and anchor_dist <= 2.5,
              f"stages during cooldown={'->'.join(cooldown_stages)} (expect ending in WAIT_VILLAGER_REFRESH, no"
              f" GO_STORE/STORE/CRAFT), trade times changed="
              f"{changed[:6]} (expect none), distance to anchor={anchor_dist:.2f} (expect <=2.5)")

        # round 2
        def round2_done(state) -> bool:
            return all(v["time"] is not None and float(v["time"]) > traded1.get(v["name"], math.inf)
                       for v in state["hall"]) and len(state["hall"]) == 48

        round2_state = wait_round_done(client, discharge_positions, deadline, round2_done, "round2", started)
        elapsed = time.monotonic() - started
        js(client, f"{hall.MODULE_EXPR}.automationEnable.set(false); true")
        time.sleep(0.5)
        final_state = hall.read_poll_state(client, discharge_positions)
        round2_times = read_trade_times(client)
        retraded = {name: t for name, t in round2_times.items()
                    if t is not None and name in traded1 and t > traded1[name]}
        check("C4 round 2 re-trades all 48", round2_state is not None and len(retraded) == 48,
              f"re-traded={len(retraded)}/48, elapsed={elapsed:.1f}s (timeout={timeout}s)")
        early = [f"{name}:{(t - traded1[name]) / 1000:.1f}s" for name, t in retraded.items()
                 if t - traded1[name] < refresh_time * 1000]
        gaps = [(t - traded1[name]) / 1000 for name, t in retraded.items()]
        check("C5 nobody re-traded before its refresh time", not early,
              f"re-traded early={early[:6]} (expect none); gap min/max="
              f"{min(gaps, default=0):.1f}/{max(gaps, default=0):.1f}s (refresh {refresh_time}s)")

        chest_labels = ["supply", "discharge-1", "discharge-2"]
        chest_contents = {label: hall.read_chest_counts(client, label, pos)
                          for label, pos in zip(chest_labels, [supply_pos] + discharge_positions)}
        player_bottles = int(final_state["counts"]["minecraft:experience_bottle"])
        discharge_bottles = sum(chest_contents[label].get("minecraft:experience_bottle", 0)
                                for label in chest_labels[1:])
        check("C6 experience bottles", player_bottles + discharge_bottles == 2 * BOTTLES_PER_ROUND,
              f"player={player_bottles}, discharge={discharge_bottles} (expect {2 * BOTTLES_PER_ROUND} in total)")

        starting_value = SUPPLY_STACKS * 64 * 9
        remaining_value = (int(final_state["counts"]["minecraft:emerald"])
                           + 9 * int(final_state["counts"]["minecraft:emerald_block"])
                           + 9 * chest_contents["supply"].get("minecraft:emerald_block", 0)
                           + sum(c.get("minecraft:emerald", 0) for c in chest_contents.values()))
        spent = starting_value - remaining_value
        check("C7 emeralds spent", spent == 2 * EMERALDS_PER_ROUND,
              f"spent={spent} (expect {2 * EMERALDS_PER_ROUND}); starting={starting_value}, remaining={remaining_value}")

        short = []
        for i in range(24):
            for label in ("L", "R"):
                name = f"sfh-hall-{label}-{i}"
                feedback = ""
                for _ in range(3):
                    feedback = "\n".join(cmd(
                        client,
                        f"data get entity @e[type=villager,tag=sfh-hall,name={name},limit=1] Offers.Recipes[3].uses",
                        wait_ms=400))
                    if feedback.strip():
                        break
                match = re.search(r"data:\s*(\d+)", feedback)
                if not feedback.strip():
                    short.append(f"{label}{i}:no-reply")
                elif (int(match.group(1)) if match else 0) != 12:
                    short.append(f"{label}{i}:{int(match.group(1)) if match else 0}")
        check("C8 bottle offers used up again", not short, f"clerics whose bottle offer uses != 12: {short[:8]}")

        sequence = (round2_state or {}).get("stageSequence", [])
        trips = sum(1 for previous, stage in zip(sequence, sequence[1:]) if stage == "GO_STORE")
        check("C11 round 2 in one pass", round2_state is not None and trips == 1,
              f"GO_STORE entries in round 2={trips} (expect 1); stage sequence={'->'.join(sequence)}")

        idle = round2_state or final_state
        anchor_dist = math.hypot(float(idle["x"]) - (x + 0.5), float(idle["z"]) - (z + 0.5))
        check("C9 ends paused at the anchor",
              idle["stage"] in hall.IDLE_STAGES and anchor_dist <= 2.5 and final_state["busy"] is False
              and final_state["screen"] == "null",
              f"stage={idle['stage']}, distance to anchor={anchor_dist:.2f}, busy={final_state['busy']},"
              f" screen={final_state['screen']}")
        check("C10 everything stored", int(idle["counts"]["minecraft:experience_bottle"]) == 0,
              f"experience bottles left in the inventory={idle['counts']['minecraft:experience_bottle']} (expect 0)")
    finally:
        for step, action in (
            ("automation", lambda: js(client, f"{hall.MODULE_EXPR}.automationEnable.set(false); true")),
            ("close_screen", lambda: hall.close_screen(client)),
            ("villagers", lambda: cmd(client, "kill @e[type=villager,tag=sfh-hall]")),
        ):
            try:
                action()
            except Exception as exc:  # noqa: BLE001
                log(f"cleanup {step} error:", repr(exc))
        if settings_snapshot_started:
            try:
                hall.restore_autotrade(client)
            except Exception as exc:  # noqa: BLE001
                log("cleanup restore_autotrade error:", repr(exc))
        try:
            client.call("execute_js", action="close", session=hall.SESSION)
        except Exception:
            pass
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AutoTrade second-round (refresh time) controller-MCP check.")
    hall.add_kit_path_arg(parser)
    parser.add_argument("--url", default=hall.DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--world", default=hall.DEFAULT_WORLD,
                        help=f"local save to join when not in a world (default: {hall.DEFAULT_WORLD})")
    parser.add_argument("--out", default=str(hall.LOG_DIR / (Path(__file__).stem + ".log")), help="output log file path")
    parser.add_argument("--refresh-time", type=int, default=90,
                        help="AutoTrade automation.refresh-time in seconds during the test (default: 90); must be"
                             " longer than round 1 takes")
    parser.add_argument("--timeout", type=int, default=600, help="total automation timeout in seconds (default: 600)")
    parser.add_argument("--emerald-block-amount", type=int, default=192,
                        help="AutoTrade emerald-block-amount during the test (default: 192)")
    args = parser.parse_args()
    if args.refresh_time <= 0 or args.timeout <= 0:
        parser.error("--refresh-time and --timeout must be positive")

    client = hall.McpClient(url=args.url)
    results: list[dict] = []
    exit_code = 0
    try:
        client.wait_ready(timeout=60)
        results = run_tests(client, args.world, args.refresh_time, args.timeout, args.emerald_block_amount)
    except hall.McpToolError as exc:
        log("TOOL ERROR:", repr(exc), json.dumps(exc.result, ensure_ascii=False)[:800])
        exit_code = 2
    except Exception as exc:  # noqa: BLE001
        log("SCRIPT ERROR:", repr(exc))
        exit_code = 2
    finally:
        passed = sum(1 for r in results if r.get("pass"))
        failed = len(results) - passed
        summary = {"passed": passed, "failed": failed, "pass": exit_code == 0 and bool(results) and failed == 0}
        log("SUMMARY", json.dumps(summary, ensure_ascii=False))
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("\n".join(hall.log_lines) + "\n", encoding="utf-8")
    if exit_code != 0:
        return exit_code
    return 1 if any(not r.get("pass") for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
