#!/usr/bin/env python3
# Test flow: AutoBreed manual mode (enable on, automation off) feeds mixed animals around a standing player.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats.
#          Build a walled 5x5 room in the air, put adult turtles, a baby turtle, a cow, a calf, a sheep, a pig and
#          a chicken in it, plus a goat that is not whitelisted. The player stands in the middle with every food.
#          AutoBreed settings are snapshotted and restored in finally.
#   Steps: 1. Start a packet capture (interact, use_item, block_changed_ack) and turn on enable.
#          2. Wait until the food counts have not changed for --settle seconds, or the timeout expires.
#          3. Lower feed-interval for 4 seconds, turn enable off, read each animal's server data and evaluate the capture.
#   Pass:  M1 every whitelisted adult is in love or has bred, on the server.
#          M2 every baby has grown by several feedings.
#          M3 the goat was not fed although it eats wheat too.
#          M4 each food was used exactly as often as its animals need (adult 1, baby baby-feed-limit).
#          M5 EntityInteractionTracker follows every feeding: an interaction is followed by its off-hand use_item
#             probe, and the next interaction is sent only after the server acknowledged that probe.
#          M6 the interactions in the capture hit each animal the expected number of times.
#          M7 every fed adult has a feed time and is left alone during feed-interval; each baby stops at its own
#             baby-feed-limit while enable stays on and food is left.
#          M8 with feed-interval lowered to 20 ticks the adults are tried again; the server refuses (in love or on
#             cooldown), so no feed time and no food changes. The babies are still not fed.
#   Fail:  A check fails or a controller operation errors.
# Usage: python test-mcp-scripts/AutoBreed/test-auto-breed-manual.py --kit-path <kit-path> [--url URL]
#        [--world NAME] [--site-x X] [--site-y Y] [--site-z Z] [--timeout SECONDS] [--settle SECONDS] [--out FILE]

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("turtle_pen", HERE / "test-auto-breed-turtle-pen.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)  # also puts the kit tools on sys.path
log, js, cmd, McpClient = base.log, base.js, base.cmd, base.McpClient

TAG = "sfh_manual_test"
BABY_LIMIT = 3
WHITELIST = "^(turtle|cow|sheep|pig|chicken)$"
# name, type, baby, food, dx, dz (from the player in the middle of the room)
ANIMALS = [
    ("sfh-m-turtle-a", "turtle", False, "seagrass", -1.4, -1.4),
    ("sfh-m-turtle-b", "turtle", False, "seagrass", 1.4, 1.4),
    ("sfh-m-turtle-baby", "turtle", True, "seagrass", 0, 1.5),
    ("sfh-m-cow", "cow", False, "wheat", 1.5, -1.5),
    ("sfh-m-calf", "cow", True, "wheat", 0, -1.5),
    ("sfh-m-sheep", "sheep", False, "wheat", -1.5, 1.5),
    ("sfh-m-pig", "pig", False, "carrot", 1.5, 0),
    ("sfh-m-chicken", "chicken", False, "wheat_seeds", -1.5, 0),
]
GOAT = "sfh-m-goat"
# wheat in the hotbar, the others in the main inventory, so both hand-swap paths are used
FOOD_SLOTS = {"wheat": "hotbar.3", "seagrass": "inventory.4", "carrot": "inventory.12", "wheat_seeds": "inventory.20"}
FOOD_COUNT = 16


def expected_feeds(baby: bool) -> int:
    return BABY_LIMIT if baby else 1


def build(client: McpClient, x: int, y: int, z: int) -> None:
    cmd(client, f"kill @e[tag={TAG}]")
    cmd(client, f"fill {x - 4} {y - 1} {z - 4} {x + 4} {y + 4} {z + 4} minecraft:air")
    cmd(client, f"fill {x - 3} {y - 1} {z - 3} {x + 3} {y + 1} {z + 3} minecraft:glass")
    cmd(client, f"fill {x - 2} {y} {z - 2} {x + 2} {y + 1} {z + 2} minecraft:air")
    cmd(client, f"kill @e[type=minecraft:item,x={x},y={y},z={z},distance=..8]")
    for name, kind, baby, _, dx, dz in [*ANIMALS, (GOAT, "goat", False, "", 0.8, 0.8)]:
        cmd(client, f"summon minecraft:{kind} {x + 0.5 + dx} {y} {z + 0.5 + dz} "
                    f'{{Age:{-24000 if baby else 0},PersistenceRequired:1b,CustomName:"{name}",Tags:["{TAG}"]}}')


def entity_ids(client: McpClient) -> dict[int, str]:
    pairs = json.loads(str(js(
        client,
        "var out = []; for (var e of mc.world.getEntities()) { if (e.hasCustomName()) {"
        " var n = String(e.getCustomName().getString()); if (n.startsWith('sfh-m-')) out.push([e.getId(), n]); } }"
        "JSON.stringify(out)",
    )))
    return {int(entity_id): name for entity_id, name in pairs}


def food_counts(client: McpClient) -> dict[str, int]:
    return json.loads(str(js(
        client,
        "var inv = mc.player.getInventory(); var out = {};"
        f"for (var id of {json.dumps(list(FOOD_SLOTS))}) out[id] = 0;"
        "for (var i = 0; i < inv.size(); i++) { var s = inv.getStack(i); if (!s.isEmpty()) {"
        " var id = String(Java.type('net.minecraft.registry.Registries').ITEM.getId(s.getItem()).getPath());"
        " if (id in out) out[id] += s.getCount(); } } JSON.stringify(out)",
    )))


def limits(client: McpClient) -> dict[str, dict]:
    """AutoBreed's own record per animal: last feed time of adults and feed count of babies."""
    return json.loads(str(js(
        client,
        f"var m = {base.MODULE_EXPR}; var counter = null, pending = null;"
        "for (var mm of m.getClass().getDeclaredMethods()) { if (mm.getName() == 'getBabyBreedCount') counter = mm;"
        " if (mm.getName() == 'unconfirmedAttempt') pending = mm; }"
        "counter.setAccessible(true); pending.setAccessible(true); var out = {};"
        "for (var e of mc.world.getEntities()) { if (e.hasCustomName()) {"
        " var n = String(e.getCustomName().getString()); if (n.startsWith('sfh-m-')) {"
        "  var t = m.getFeedTime(e); out[n] = {time: t == null ? null : String(t), count: Number(counter.invoke(m, e)),"
        "   refused: pending.invoke(m, e) != null};"
        " } } } JSON.stringify(out)",
    )))


def server_int(client: McpClient, name: str, key: str) -> int | None:
    raw = " ".join(cmd(client, f"data get entity @e[name={name},limit=1] {key}", wait_ms=250))
    match = re.search(r"(-?\d+)\s*$", raw)
    return int(match.group(1)) if match else None


def field(entry: dict, pattern: str) -> int | None:
    match = re.search(pattern, json.dumps(entry.get("fields"), ensure_ascii=False), re.I)
    return int(match.group(1)) if match else None


def analyse(entries: list[dict], ids: dict[int, str]) -> tuple[list[str], list[str]]:
    """Walks the capture in order; returns the fed animals and the violations of the tracker's gate."""
    feeds, problems = [], []
    waiting = None  # sequence of the probe that has no acknowledgement yet
    open_feed = None  # interaction that has no probe yet
    for entry in entries:
        name = entry.get("nativeResource") or ""
        if name.endswith("block_changed_ack"):
            sequence = field(entry, r'"?sequence"?\s*[:=]\s*"?(\d+)')
            if waiting is not None and sequence is not None and sequence >= waiting:
                waiting = None
        elif name.endswith("use_item"):
            text = json.dumps(entry.get("fields"), ensure_ascii=False)
            if "OFF_HAND" in text and open_feed is not None:
                waiting = field(entry, r'"?sequence"?\s*[:=]\s*"?(\d+)')
                if waiting is None:
                    problems.append(f"probe without sequence: {text[:200]}")
                open_feed = None
        elif name.endswith("interact"):
            entity_id = field(entry, r'"?entityId"?\s*[:=]\s*"?(\d+)')
            target = ids.get(entity_id, f"unknown:{entity_id}")
            if target == open_feed:
                continue  # interact-at and interact of the same feeding
            if open_feed is not None:
                problems.append(f"{open_feed} has no probe before {target}")
            if waiting is not None:
                problems.append(f"{target} fed while probe {waiting} was unacknowledged")
            feeds.append(target)
            open_feed = target
    if open_feed is not None:
        problems.append(f"{open_feed} has no probe")
    return feeds, problems


def run(client: McpClient, args: argparse.Namespace, results: list[bool]) -> None:
    def check(check_id: str, passed: bool, detail: str) -> None:
        results.append(passed)
        log("PASS" if passed else "FAIL", check_id, "-", detail)

    base.ensure_world(client, args.world)
    x, y, z = args.site_x, args.site_y, args.site_z
    module = base.MODULE_EXPR
    capturing = False
    try:
        base.snapshot_and_configure(
            client,
            f"{{enableBreed:true,enableFeedBaby:true,babyFeedLimit:{BABY_LIMIT},"
            "entityWhitelist:new (Java.type('me.matl114.hacks.utils.config.EntityTypeEntrySet'))("
            f"new (Java.type('me.matl114.hacks.utils.config.Regex'))('{WHITELIST}'))}}",
        )
        js(client, "if (mc.currentScreen != null) mc.player.closeHandledScreen(); true")
        cmd(client, "gamemode creative")
        cmd(client, f"tp @s {x + 0.5} {y} {z + 0.5}")
        time.sleep(1.0)
        build(client, x, y, z)
        cmd(client, "clear @s")
        for food, slot in FOOD_SLOTS.items():
            cmd(client, f"item replace entity @s {slot} with minecraft:{food} {FOOD_COUNT}")
        cmd(client, "gamemode survival")
        cmd(client, f"tp @s {x + 0.5} {y} {z + 0.5}")
        time.sleep(1.0)
        ids = entity_ids(client)
        log("animals", ids)
        before = food_counts(client)
        client.call("packetdebug", action="start", types=["in", "out"], regex="^(interact|use_item|block_changed_ack)$")
        capturing = True
        js(client, f"{module}.enable.set(true); true")

        deadline = time.monotonic() + args.timeout
        last, changed = before, time.monotonic()
        while time.monotonic() < deadline and time.monotonic() - changed < args.settle:
            time.sleep(0.5)
            now = food_counts(client)
            if now != last:
                last, changed = now, time.monotonic()
                log("POLL", now)
        capture = client.call("packetdebug", action="stop")
        capturing = False
        # still on: with a one-second interval the adults are due again, the babies stay at their limit
        first = limits(client)
        food_first = food_counts(client)
        js(client, f"{module}.feedInterval.set(20); true")
        time.sleep(4)
        second = limits(client)
        food_second = food_counts(client)
        js(client, f"{module}.enable.set(false); true")
        entries = [e for e in capture.get("packets", []) if e.get("kind") == "packet"]
        log("capture", capture.get("countsByResource"), "dropped", capture.get("dropped"))

        fed, babies = {}, {}
        for name, _, baby, *_ in ANIMALS:
            age = server_int(client, name, "Age")
            if baby:
                babies[name] = age
            else:
                fed[name] = {"InLove": server_int(client, name, "InLove"), "Age": age}
        check("M1", all((v["InLove"] or 0) > 0 or (v["Age"] or 0) > 0 for v in fed.values()), f"adults={fed}")
        # one feeding of a newborn removes about 10% (2400 ticks) of its remaining time
        check("M2", all(age is not None and age > -18500 for age in babies.values()), f"baby ages={babies}")
        goat = server_int(client, GOAT, "InLove")
        check("M3", goat == 0, f"goat InLove={goat}")

        used = {food: before[food] - count for food, count in food_first.items()}
        wanted = {food: sum(expected_feeds(a[2]) for a in ANIMALS if a[3] == food) for food in FOOD_SLOTS}
        check("M4", used == wanted, f"used={used}; expected={wanted}")

        feeds, problems = analyse(entries, ids)
        log("feed order", " -> ".join(feeds))
        check("M5", bool(feeds) and not problems, f"feedings={len(feeds)}; problems={problems}")
        counts = {name: feeds.count(name) for name in feeds}
        expected = {a[0]: expected_feeds(a[2]) for a in ANIMALS}
        check("M6", counts == expected, f"interactions={counts}; expected={expected}")
        adults = [a[0] for a in ANIMALS if not a[2]]
        young = [a[0] for a in ANIMALS if a[2]]
        check("M7", all(first[n]["time"] for n in adults) and first[GOAT]["time"] is None
              and all(first[n]["count"] == BABY_LIMIT for n in young),
              f"after {args.settle:g}s without feeding: {first}")
        refused = [n for n in adults if second[n]["refused"] and second[n]["time"] == first[n]["time"]]
        check("M8", refused == adults and food_second == food_first and all(second[n]["count"] == BABY_LIMIT for n in young),
              f"interval 20 ticks: refused={refused}; baby counts={ {n: second[n]['count'] for n in young} }; "
              f"food {food_first} -> {food_second}")
        if problems or not feeds:
            log("SAMPLE", json.dumps(entries[:6], ensure_ascii=False)[:3000])
    finally:
        try:
            js(client, f"{module}.enable.set(false); true")
            if capturing:
                client.call("packetdebug", action="stop")
            cmd(client, f"kill @e[tag={TAG}]")
        finally:
            try:
                base.restore_settings(client)
            finally:
                client.call("execute_js", action="close", session=base.SESSION)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AutoBreed manual feeding controller-MCP checks.")
    base.add_kit_path_arg(parser)
    parser.add_argument("--url", default=base.DEFAULT_URL)
    parser.add_argument("--world", default=base.DEFAULT_WORLD)
    parser.add_argument("--site-x", type=int, default=0)
    parser.add_argument("--site-y", type=int, default=200)
    parser.add_argument("--site-z", type=int, default=60)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--settle", type=float, default=5)
    parser.add_argument("--out", default=str(base.LOG_DIR / (Path(__file__).stem + ".log")))
    args = parser.parse_args()
    results: list[bool] = []
    passed = False
    try:
        client = McpClient(url=args.url)
        client.wait_ready(timeout=60)
        run(client, args, results)
        passed = len(results) == 8 and all(results)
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
