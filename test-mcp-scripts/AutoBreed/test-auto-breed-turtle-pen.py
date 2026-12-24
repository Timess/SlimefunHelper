#!/usr/bin/env python3
# Test flow: AutoBreed automation feeds named adult turtles from outside a seven-wide pen and restocks seagrass.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats.
#          Teleport the player to the fixed site (--site-x, --build-y, --site-z; default 0 200 0, open air, so
#          reruns rebuild the same place), lay a stone platform there, and from that block build a fenced pen along +Z with two sand rows, three holes across
#          the floor, a stone trough and an outside walkway. Place a supply chest and an unfenced wild turtle.
#          Build in creative and run in survival. AutoBreed settings are snapshotted before setup.
#   Steps: 1. Give the player less seagrass than the number of pen turtles, teleport to the anchor and start.
#          2. Poll progress and position every second until all pen turtles have been fed and automation has
#             been idle (PAUSE or WAIT_REFRESH) for three polls, or the timeout expires.
#          3. Stop automation, check P1-P9, then log egg information after --breed-wait seconds.
#             Restore settings in finally and leave automation off.
#   Pass:  All pen turtles were fed, the wild turtle was untouched and the player stayed outside the pen.
#          The inventory was restocked before feeding went on, seagrass use matches and the final stage is idle.
#          Containers are scanned once however many restocks happen; with --refill-seagrass (supply ran out) twice.
#          No turtle is fed twice before the whole group rested, and a restock takes the needed number of stacks.
#   Fail:  A check fails, completion times out or a controller operation errors.
#   Output: test-mcp-scripts/logs/test-auto-breed-turtle-pen.log by default (override with --out).
# Usage: python test-mcp-scripts/AutoBreed/test-auto-breed-turtle-pen.py --kit-path <kit-path> [--url URL]
#        [--world NAME] [--site-x X] [--build-y Y] [--site-z Z] [--out FILE] [--timeout SECONDS] [--length BLOCKS] [--turtles COUNT]
#        [--initial-seagrass COUNT] [--supply-seagrass COUNT] [--breed-wait SECONDS]
#        [--supply-stack COUNT] [--feed-interval TICKS] [--lose-food] [--refill-seagrass COUNT]

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import DEFAULT_URL, McpClient, McpToolError  # noqa: E402

SESSION = "sfh-test-auto-breed-turtle-pen"
DEFAULT_WORLD = "villager-test"
MODULE_EXPR = "Java.type('me.matl114.hacks.SurvivalTasks').getAutoBreed()"
BARREL_SCORE = "sfh_open_barrel"
IDLE_STAGES = ("WAIT_REFRESH", "PAUSE")
WILD_NAME = "sfh-wild-turtle"
TURTLE_TAG = "sfh-turtle-pen"
SEAGRASS = "minecraft:seagrass"
FILL_LIMIT = 32768

log_lines: list[str] = []


def log(*parts: object) -> None:
    line = " ".join(str(part) for part in parts)
    print(line, flush=True)
    log_lines.append(line)


def js(client: McpClient, code: str, timeout_ms: int = 10000):
    result = client.call("execute_js", code=code, session=SESSION, timeoutMillis=timeout_ms)
    if not isinstance(result, dict) or not result.get("ok"):
        raise RuntimeError(f"execute_js failed: {result}\n{code}")
    return result.get("value")


def cmd(client: McpClient, text: str, wait_ms: int = 300) -> list[str]:
    result = client.call("chat", text="/" + text.lstrip("/"), waitMillis=wait_ms)
    return [entry.get("text") or "" for entry in result.get("feedback", [])]


def wait_for_player(client: McpClient, seconds: int = 120) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if js(client, "mc.player != null && mc.world != null"):
                js(client, "if (mc.player.isDead()) { mc.player.requestRespawn(); mc.setScreen(null); } true")
                time.sleep(1.0)
                return
        except Exception:
            pass
        time.sleep(1.0)
    raise RuntimeError("player did not join the world in time")


def ensure_world(client: McpClient, world_name: str) -> None:
    if not client.call("connection").get("inWorld"):
        worlds = client.call("local_world", action="list").get("worlds", [])
        names = {w.get("name") for w in worlds}
        chosen = world_name if world_name in names else next(
            (
                w["name"]
                for w in sorted(worlds, key=lambda w: w.get("lastPlayed", 0), reverse=True)
                if w.get("loadableWithoutPrompt", True)
            ),
            None,
        )
        if not chosen:
            raise RuntimeError("no loadable local world; join or create one before running this script")
        joined = client.call("local_world", action="join", name=chosen, waitMillis=120000)
        if not joined.get("inWorld"):
            raise RuntimeError(f"could not join local world {chosen}: {joined}")
    wait_for_player(client)


def snapshot_and_configure(client: McpClient, overrides: str = "{}") -> None:
    js(
        client,
        f"var m = {MODULE_EXPR};"
        "var settings = {automationEnable:false,enable:false,enableBreed:false,enableFeedBaby:false,automationFeedBaby:false,"
        "feedInterval:6000,searchRadius:32,penOnly:true,feedFromWall:true,penMaxSize:1024,"
        "entityWhitelist:new (Java.type('me.matl114.hacks.utils.config.EntityTypeEntrySet'))("
        "new (Java.type('me.matl114.hacks.utils.config.Regex'))('^(turtle)$'))};"
        f"Object.assign(settings, {overrides});"
        "var snapshot = {}; for (var key of Object.keys(settings)) snapshot[key] = m[key].get();"
        "sfhTurtleSettingsSnapshot = snapshot;"
        "for (var key of Object.keys(settings)) m[key].set(settings[key]); true",
    )


def restore_settings(client: McpClient) -> None:
    js(
        client,
        f"var m = {MODULE_EXPR};"
        "try {"
        " if (typeof sfhTurtleSettingsSnapshot !== 'undefined') {"
        "  for (var key of Object.keys(sfhTurtleSettingsSnapshot)) {"
        "   if (key !== 'automationEnable') m[key].set(sfhTurtleSettingsSnapshot[key]);"
        "  }"
        " }"
        "} finally { m.automationEnable.set(false); } true",
    )


def build_pen(client: McpClient, origin: tuple[int, int, int], length: int, names: list[str], supply: int,
              stack: int = 64) -> None:
    x, y, z = origin

    def fill(x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, block: str) -> None:
        rows = FILL_LIMIT // ((x2 - x1 + 1) * (y2 - y1 + 1))
        for start in range(z1, z2 + 1, rows):
            end = min(z2, start + rows - 1)
            cmd(client, f"fill {x + x1} {y + y1} {z + start} {x + x2} {y + y2} {z + end} minecraft:{block}")

    def summon(dx: int, dz: int, name: str) -> None:
        cmd(
            client,
            f'summon minecraft:turtle {x + dx + 0.5} {y} {z + dz + 0.5} '
            f'{{Age:0,PersistenceRequired:1b,CustomName:"{name}",Tags:["{TURTLE_TAG}"]}}',
        )

    end = max(length + 1, 7)
    cmd(client, "kill @e[type=minecraft:turtle,tag=" + TURTLE_TAG + "]")
    cmd(client, f"kill @e[type=minecraft:turtle,x={x - 4},y={y - 3},z={z},dx=12,dy=6,dz={end}]")
    for name in [*names, WILD_NAME]:
        cmd(client, f"kill @e[type=minecraft:turtle,name={name}]")

    fill(-6, 0, -2, 10, 3, end + 2, "air")
    fill(-6, -4, -2, 10, -1, end + 2, "air")
    fill(-6, -4, -2, 10, -4, end + 2, "stone")
    fill(-6, -1, -2, 10, -1, end + 2, "stone")
    cmd(client, f"kill @e[type=minecraft:item,x={x - 4},y={y - 3},z={z},dx=12,dy=6,dz={end}]")
    fill(2, -3, 2, 6, -3, length - 1, "stone")
    fill(2, -2, 2, 6, -1, length - 1, "air")
    for column in (3, 5):
        fill(column, -2, 2, column, -2, length - 1, "stone")
        fill(column, -1, 2, column, -1, length - 1, "sand")

    for column in (1, 7):
        fill(column, -2, 1, column, -1, length, "stone")
        fill(column, 0, 1, column, 0, length, "oak_fence")
    for row in (1, length):
        fill(1, -2, row, 7, -1, row, "stone")
        fill(1, 0, row, 7, 0, row, "oak_fence")

    for column in (0, 8):
        fill(column, -1, 0, column, -1, length + 1, "stone")
    for row in (0, length + 1):
        fill(0, -1, row, 8, -1, row, "stone")
    fill(-4, -1, 5, -2, -1, 7, "stone")
    cmd(client, f"setblock {x - 1} {y - 1} {z} minecraft:stone")
    cmd(client, f"setblock {x - 1} {y} {z} minecraft:chest[facing=east,type=single]")
    for slot, offset in enumerate(range(0, supply, stack)):
        cmd(client, f"item replace block {x - 1} {y} {z} container.{slot} with {SEAGRASS} {min(stack, supply - offset)}")
    # no seagrass here: only a container scan opens it, so its open count is the number of scans
    cmd(client, f"setblock {x - 4} {y} {z + 1} minecraft:barrel")
    cmd(client, f"item replace block {x - 4} {y} {z + 1} container.0 with minecraft:cobblestone 1")
    cmd(client, f"scoreboard objectives add {BARREL_SCORE} minecraft.custom:minecraft.open_barrel")
    cmd(client, f"scoreboard players set @s {BARREL_SCORE} 0")

    summon(-3, 6, WILD_NAME)
    rows = (len(names) + 1) // 2
    for i, name in enumerate(names):
        row = 3 + (i // 2) * (length - 5) // max(1, rows - 1)
        summon(3 if i % 2 == 0 else 5, row, name)


def entity_scan_code(names: list[str]) -> str:
    return (
        "var Turtle = Java.type('net.minecraft.entity.passive.TurtleEntity');"
        f"var names = {json.dumps(names)}; var turtles = {{}};"
        "for (var e of mc.world.getEntities()) {"
        " if (e instanceof Turtle && e.hasCustomName()) {"
        "  var name = String(e.getCustomName().getString());"
        "  if (names.indexOf(name) >= 0) turtles[name] = e;"
        " }"
        "}"
    )


def diagnose(client: McpClient, names: list[str]) -> list:
    """Per turtle: block pos, isFeedTarget, inLove, feed time, pen bounds and wall stand point (private methods)."""
    return json.loads(str(js(
        client,
        f"var m = {MODULE_EXPR}; var cls = m.getClass();"
        + entity_scan_code(names)
        + "function method(name) { for (var mm of cls.getDeclaredMethods()) if (mm.getName() == name) {"
        " mm.setAccessible(true); return mm; } return null; }"
        "function acc(o, name) { var f = o.getClass().getDeclaredMethod(name); f.setAccessible(true);"
        " return f.invoke(o); }"
        "var findPen = method('findPen'), stand = method('wallStandPoint'), target = method('isFeedTarget');"
        "var out = [];"
        "for (var name of Object.keys(turtles)) { var e = turtles[name]; var pen = findPen.invoke(m, e);"
        " var p = pen == null ? null : stand.invoke(m, e, pen);"
        " out.push({name: name, pos: e.getBlockPos().toShortString(), feedTarget: target.invoke(m, e),"
        "  inLove: e.isInLove(), feedTime: m.getFeedTime(e) == null ? null : String(m.getFeedTime(e)),"
        "  pen: pen == null ? null : acc(pen, 'minX') + '..' + acc(pen, 'maxX') + ',' + acc(pen, 'minZ') + '..'"
        "   + acc(pen, 'maxZ') + ' cells=' + acc(pen, 'cells').size(),"
        "  stand: p == null ? null : p.toShortString()}); }"
        "JSON.stringify(out)",
    )))


def poll_state(client: McpClient, names: list[str]) -> dict:
    return json.loads(str(js(
        client,
        f"var m = {MODULE_EXPR};"
        + entity_scan_code(names)
        + "var times = {}; for (var name of Object.keys(turtles)) {"
        " var t = m.getFeedTime(turtles[name]); times[name] = t == null ? null : String(t);"
        "}"
        "var inv = mc.player.getInventory(); var count = 0;"
        "var seagrass = Java.type('net.minecraft.item.Items').SEAGRASS;"
        "for (var i = 0; i < inv.size(); i++) {"
        " var stack = inv.getStack(i); if (stack.isOf(seagrass)) count += stack.getCount();"
        "}"
        "var p = mc.player; var a = m.getAnchor();"
        "JSON.stringify({stage:String(m.getStageName()),roundSize:Number(m.getRoundSize()),"
        "pos:[p.getX(),p.getY(),p.getZ()],anchor:a == null ? null : [a.getX(),a.getY(),a.getZ()],"
        "seagrass:count,times:times})",
    )))


def read_supply(client: McpClient, origin: tuple[int, int, int]) -> int:
    x, y, z = origin
    raw = "\n".join(cmd(client, f"data get block {x - 1} {y} {z} Items", wait_ms=500))
    log("CHEST supply RAW", raw)
    if not re.search(r"\[[^\n]*\]\s*$", raw):
        raise RuntimeError("could not read supply chest Items")
    count = 0
    for compound in re.findall(r"\{([^{}]*)\}", raw):
        if re.search(r'\bid\s*:\s*"minecraft:seagrass"', compound):
            match = re.search(r"\bcount\s*:\s*(\d+)", compound)
            count += int(match.group(1)) if match else 1
    return count


def log_eggs(client: McpClient, origin: tuple[int, int, int], length: int, names: list[str]) -> None:
    x, y, z = origin
    eggs = json.loads(str(js(
        client,
        entity_scan_code(names)
        + "var carrying = null; var visible = Object.keys(turtles).length;"
        "if (visible > 0) { try {"
        " carrying = 0; for (var name of Object.keys(turtles)) if (turtles[name].hasEgg()) carrying++;"
        "} catch (error) { carrying = null; } }"
        "var BlockPos = Java.type('net.minecraft.util.math.BlockPos');"
        "var egg = Java.type('net.minecraft.block.Blocks').TURTLE_EGG; var blocks = 0;"
        f"for (var col of [{x + 3},{x + 5}]) {{ for (var row = {z + 2}; row <= {z + length - 1}; row++) {{"
        f" if (mc.world.getBlockState(new BlockPos(col,{y},row)).isOf(egg)) blocks++;"
        "} } JSON.stringify({carrying:carrying,visible:visible,blocks:blocks})",
    )))
    log("INFO has_egg", "skipped" if eggs["carrying"] is None else f"{eggs['carrying']}/{eggs['visible']}")
    log("INFO turtle egg blocks on sand", eggs["blocks"])


def run_test(client: McpClient, args: argparse.Namespace, results: list[bool]) -> bool:
    def check(check_id: str, passed: bool, detail: str) -> None:
        results.append(passed)
        log("PASS" if passed else "FAIL", check_id, "-", detail)

    ensure_world(client, args.world)
    try:
        snapshot_and_configure(client, f"{{feedInterval:{args.feed_interval}}}")
        js(client, "if (mc.currentScreen != null) mc.player.closeHandledScreen(); true")
        cmd(client, "gamemode creative")
        cmd(client, "effect give @s minecraft:slow_falling 10 0 true")
        origin = (args.site_x, args.build_y, args.site_z)
        cmd(client, f"tp @s {origin[0] + 0.5} {origin[1]} {origin[2] + 0.5}")
        time.sleep(1.0)
        x, y, z = origin
        log("origin", origin)
        names = [f"sfh-turtle-{i}" for i in range(args.turtles)]
        targets = names + [WILD_NAME]
        build_pen(client, origin, args.length, names, args.supply_seagrass, args.supply_stack)
        cmd(client, "gamemode survival")
        cmd(client, "clear @s")
        cmd(client, f"give @s {SEAGRASS} {args.initial_seagrass}")
        cmd(client, f"tp @s {x + 0.5} {y} {z + 0.5}")
        js(client, f"{MODULE_EXPR}.automationEnable.set(true); true")

        started = time.monotonic()
        deadline = started + args.timeout
        stages: list[str] = []
        violations = []
        feed_times = {}
        seen = set()
        stable = 0
        stuck = 0
        restocked = False
        refilled = False
        lost = 0
        first_restock = None
        feedings = {name: [] for name in names}
        early = []
        last_seagrass = args.initial_seagrass
        while True:
            state = poll_state(client, targets)
            stage = state["stage"]
            if not stages or stage != stages[-1]:
                stages.append(stage)
                log("STAGE", " -> ".join(stages[-2:]))
            seen.update(state["times"])
            feed_times.update((name, value) for name, value in state["times"].items() if value is not None)
            for name, value in state["times"].items():
                if value is not None and name in feedings and value not in feedings[name]:
                    feedings[name].append(value)
                    if len(feedings[name]) > 1 and "WAIT_REFRESH" not in stages:
                        early.append(name)
            fed = sum(name in feed_times for name in names)
            pos = state["pos"]
            px, py, pz = map(math.floor, pos)
            if x + 2 <= px <= x + 6 and z + 2 <= pz <= z + args.length - 1:
                violations.append(pos)
                log("INSIDE PEN", pos)
            anchor = state["anchor"]
            elapsed = time.monotonic() - started
            log("POLL", f"elapsed={elapsed:.1f}s", f"stage={stage}", f"round={state['roundSize']}",
                f"pos={pos}", f"seagrass={state['seagrass']}", f"fed={fed}/{len(names)}")
            if state["seagrass"] > last_seagrass:
                restocked = True
                if first_restock is None:
                    first_restock = state["seagrass"] - last_seagrass
                if args.lose_food and not lost:
                    text = " ".join(cmd(client, "clear @s", wait_ms=500))
                    lost = int(re.search(r"\d+", text).group(0))
                    log("LOST", text)
                if args.refill_seagrass and not refilled:
                    refilled = True
                    cmd(client, f"item replace block {x - 1} {y} {z} container.26 with "
                                f"{SEAGRASS} {args.refill_seagrass}")
                    log("REFILL supply chest", args.refill_seagrass)
            last_seagrass = state["seagrass"]
            stable = stable + 1 if fed == len(names) and stage in IDLE_STAGES else 0
            # WAIT_REFRESH with unfed turtles lasts feedInterval ticks: dump why they were skipped and stop early.
            stuck = stuck + 1 if fed < len(names) and stage == "WAIT_REFRESH" else 0
            if stuck == 1:
                for row in diagnose(client, [n for n in names if n not in feed_times]):
                    log("DIAG", json.dumps(row, ensure_ascii=False))
            if stable >= 3 or stuck >= 5 or time.monotonic() >= deadline:
                break
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))

        completed = stable >= 3 and time.monotonic() <= deadline
        if not completed:
            log("TIMEOUT", f"completion condition not reached within {args.timeout}s")
        js(client, f"{MODULE_EXPR}.automationEnable.set(false); true")

        missing = [name for name in names if name not in feed_times]
        check("P1", not missing, f"fed={fed}/{len(names)}; missing={missing}")
        check("P2", WILD_NAME in seen and WILD_NAME not in feed_times,
              f"wild turtle observed={WILD_NAME in seen}; feed time={feed_times.get(WILD_NAME)}")
        check("P3", not violations, f"inside-pen positions={violations}")
        # GO_STORE and STORE can finish within one poll, so the seagrass increase is the proof.
        check("P4", restocked and "PATH" in stages,
              f"restocked={restocked}; stage sequence=" + " -> ".join(stages))
        try:
            chest = read_supply(client, origin)
            inventory = poll_state(client, [])["seagrass"]
        except RuntimeError as exc:
            check("P5", False, str(exc))
        else:
            taken = args.supply_seagrass + (args.refill_seagrass if refilled else 0) - chest
            consumed = args.initial_seagrass + taken - lost - inventory
            check("P5", consumed == len(names),
                  f"consumed={consumed}/{len(names)}; taken={taken}; chest={chest}; inventory={inventory}")
        distance = "unavailable" if anchor is None else f"{math.dist(pos, anchor):.2f} blocks"
        check("P6", stage in IDLE_STAGES, f"final stage={stage}; distance to anchor={distance}")
        # Remembered containers are not opened again; only an exhausted supply (--refill-seagrass) causes a new scan.
        raw = " ".join(cmd(client, f"scoreboard players get @s {BARREL_SCORE}", wait_ms=500))
        match = re.search(r"(\d+) \[", raw)
        scans = int(match.group(1)) if match else None
        expected_scans = 2 if args.refill_seagrass else 1
        check("P8", not early, f"fed again before the group rested={early}; feed-interval={args.feed_interval}")
        # the turtles left at that time need less than a stack, so one stack is the limit
        available = min(64, args.supply_seagrass)
        check("P9", first_restock is not None and available - 3 <= first_restock <= available,
              f"first restock={first_restock}; expected about {available} of {args.supply_seagrass}")
        check("P7", scans == expected_scans,
              f"container scans={scans}, expected={expected_scans}; store trips={stages.count('GO_STORE')}")

        time.sleep(args.breed_wait)
        try:
            log_eggs(client, origin, args.length, names)
        except Exception as exc:
            log("INFO egg observation unavailable", repr(exc))
        return completed
    finally:
        try:
            js(client, f"{MODULE_EXPR}.automationEnable.set(false); true")
        finally:
            try:
                restore_settings(client)
            finally:
                client.call("execute_js", action="close", session=SESSION)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AutoBreed turtle pen controller-MCP checks.")
    add_kit_path_arg(parser)
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL")
    parser.add_argument("--world", default=DEFAULT_WORLD, help="local save to join when not in a world")
    parser.add_argument("--out", default=str(LOG_DIR / (Path(__file__).stem + ".log")), help="output log file path")
    parser.add_argument("--site-x", type=int, default=0, help="X of the test site origin")
    parser.add_argument("--build-y", type=int, default=200, help="Y of the test site origin (open air)")
    parser.add_argument("--site-z", type=int, default=0, help="Z of the test site origin")
    parser.add_argument("--timeout", type=int, default=240, help="automation timeout in seconds")
    parser.add_argument("--length", type=int, default=16, help="offset of the far end wall in blocks")
    parser.add_argument("--turtles", type=int, default=6, help="number of adult turtles inside the pen")
    parser.add_argument("--initial-seagrass", type=int, default=3, help="seagrass in the player's starting inventory")
    parser.add_argument("--supply-seagrass", type=int, default=64, help="seagrass in the supply chest")
    parser.add_argument("--supply-stack", type=int, default=64, help="stack size used to fill the supply chest")
    parser.add_argument("--feed-interval", type=int, default=6000,
                        help="AutoBreed feed-interval; one shorter than a round checks that the group rests together")
    parser.add_argument("--lose-food", action="store_true",
                        help="empty the player's inventory after the first restock to force a second one")
    parser.add_argument("--refill-seagrass", type=int, default=0,
                        help="seagrass put into the chest after the first restock (use with an exhausted supply)")
    parser.add_argument("--breed-wait", type=float, default=20, help="seconds before the egg observation")
    args = parser.parse_args()
    if args.timeout <= 0 or not math.isfinite(args.breed_wait) or args.breed_wait < 0:
        parser.error("--timeout must be positive and --breed-wait must be finite and non-negative")
    if args.length < 5 or not 2 <= args.turtles <= 2 * (args.length - 4):
        parser.error("--length and --turtles must fit at least two adults on separate sand blocks")
    if not 0 < args.initial_seagrass < args.turtles:
        parser.error("--initial-seagrass must be positive and less than --turtles")
    if not 0 <= args.supply_seagrass <= 27 * 64:
        parser.error("--supply-seagrass must fit in one chest")

    client = McpClient(url=args.url)
    results: list[bool] = []
    exit_code = 2
    try:
        client.wait_ready(timeout=60)
        completed = run_test(client, args, results)
        exit_code = 0 if completed and len(results) == 9 and all(results) else 1
    except McpToolError as exc:
        log("TOOL ERROR", repr(exc), json.dumps(exc.result, ensure_ascii=False)[:800])
    except Exception as exc:
        log("SCRIPT ERROR", repr(exc))
    finally:
        log("SUMMARY", json.dumps({"passed": sum(results), "failed": len(results) - sum(results), "pass": exit_code == 0}))
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
