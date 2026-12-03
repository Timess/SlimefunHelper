# Test flow: BatchMine cycle flow and stored-sand rate on real desert terrain (2026-11-29: lanes / SCHEDULE removed,
#   only the former GREEDY flow is left: stages PICKUP (mine) / COLLECT (separate pickup, optional) / STORE).
#   Why: measure sand that reaches inventory or containers per minute on uneven desert terrain, and check protected
#        blocks while BatchMine cycles through PICKUP -> STORE (-> COLLECT with --separate-pickup).
#   Setup: local world "batchmine-test2" (cheats on). The script clears inventory, gives four efficiency-5 /
#          unbreaking-3 netherite shovels (one plus SPARE_SHOVELS), places four empty shulker boxes behind the player,
#          and enables storage with tile exploration. BatchMine settings: explore-radius = --radius, the rest at their
#          defaults (return-fill-ratio 0.9, collect-threshold 1024, ...), separate-pickup = --separate-pickup.
#          Baritone may break blocks. The player always gets Resistance V (infinite) when switched to survival.
#          --find-desert picks the start with find_desert.py: /locate on a 10000-block grid, flood-fill each desert
#          on a 100-block grid, start at the deepest desert sample not used by an earlier run
#          (test-mcp-scripts/logs/desert-cache.json).
#          After teleporting, every chunk within DESERT_AREA_CHUNKS (8) chunks of the start must be desert (biome at
#          the chunk centre, unloaded chunks count as not desert); otherwise the next candidate is tried.
#   Steps: 1. record start inventory sand and scan protected blocks in the square around the start.
#          2. every --interval seconds log sand in inventory + boxes, stored-sand rate, stage/fill, skippedDrops and
#             usableTools; merge debugState()'s last-16-stage path between samples.
#          3. stop when the boxes and inventory are full, an unexpected module disable occurs, progress stalls for
#             90 s, or --timeout is reached; then disable the module as cleanup and rescan protected blocks.
#          Every MINED_CHECK_SEC (15) s count mined sand (loose drops in the area + inventory gain + boxes); if the
#          first check sees fewer than MIN_FIRST_MINED (64), stop with outcome "slow-start" (an error, fail).
#   Pass:  reach timeout or full without unexpected disable; observe one full PICKUP -> STORE -> PICKUP cycle (also
#          through COLLECT), store at least --min-rate sand per minute (default 600), and leave protectedLost empty.
#          Loose drops may remain; they are logged as context and are not a pass condition.
#   Output: test-mcp-scripts/logs/test-batch-mine-speed.log by default (override with --out).
import argparse
from collections import Counter
import json
import re
import sys
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient, McpToolError  # noqa: E402
import find_desert  # noqa: E402

WORLD = "batchmine-test2"
MODULE = "BatchMine"
SHOVEL = 'netherite_shovel[enchantments={efficiency:5,unbreaking:3}]'
NO_CONTAINER_TEXT = "背包已满且找不到可存储的容器"
RADIUS = 48
MINED_CHECK_SEC = 15  # every 15 s count mined sand: loose drops + inventory + boxes
MIN_FIRST_MINED = 64  # the first check must already see a stack, or the run is aborted as "slow-start"
SPARE_SHOVELS = 3
BOX_CAPACITY = 27 * 64
DIRS = {"EAST": (1, 0), "WEST": (-1, 0), "SOUTH": (0, 1), "NORTH": (0, -1)}
PROTECTED = ["minecraft:sandstone", "minecraft:smooth_sandstone", "minecraft:cut_sandstone",
             "minecraft:chiseled_sandstone", "minecraft:sandstone_stairs", "minecraft:sandstone_slab",
             "minecraft:sandstone_wall", "minecraft:stone", "minecraft:terracotta", "minecraft:dirt",
             "minecraft:coarse_dirt", "minecraft:water", "minecraft:oak_planks", "minecraft:cobblestone"]
FRAGILE = ["minecraft:cactus", "minecraft:dead_bush", "minecraft:short_dry_grass", "minecraft:tall_dry_grass"]

c = McpClient()
log_lines = []


def log(*args):
    line = " ".join(str(a) for a in args)
    print(line, flush=True)
    log_lines.append(line)


def cmd(text, wait=150):
    r = c.call("chat", text=text, waitMillis=wait)
    return [f.get("text") or "" for f in r.get("feedback", [])]


def pose():
    return c.call("player", mode="pose").get("pose", {})


def inventory():
    return c.call("player", mode="inventory").get("inventory", {})


def block_id(x, y, z):
    return c.call("world", mode="block", x=x, y=y, z=z, includeNbt=False).get("block", {}).get("id")


def is_solid_ground(bid):
    return bid not in (None, "minecraft:air", "minecraft:water", "minecraft:lava", "minecraft:cactus",
                       "minecraft:dead_bush", "minecraft:short_dry_grass", "minecraft:tall_dry_grass")


def surface_y(x, z, around):
    for y in range(around + 4, around - 6, -1):
        if block_id(x, y, z) in ("minecraft:air", "minecraft:dead_bush", "minecraft:short_dry_grass") \
                and is_solid_ground(block_id(x, y - 1, z)):
            return y
    return around


def drop_sand(area):
    """Sand in loose item entities inside `area` (the entity tool reports no stack sizes: sum them on a scoreboard)."""
    sel = (f"@e[type=item,x={area['x1']},y={area['y1'] - 16},z={area['z1']},dx={area['x2'] - area['x1']},"
           f"dy={area['y2'] - area['y1'] + 32},dz={area['z2'] - area['z1']},nbt={{Item:{{id:\"minecraft:sand\"}}}}]")
    cmd("/scoreboard objectives add bm_drop dummy")
    cmd(f"/execute as {sel} store result score @s bm_drop run data get entity @s Item.count")
    cmd("/scoreboard players set #sum bm_drop 0")
    cmd(f"/scoreboard players operation #sum bm_drop += {sel} bm_drop")
    m = re.search(r"#sum has (\d+)", " ".join(cmd("/scoreboard players get #sum bm_drop", wait=400)))
    return int(m.group(1)) if m else 0


def container_sand(pos):
    fb = " ".join(cmd(f"/data get block {pos[0]} {pos[1]} {pos[2]} Items", wait=400))
    return sum(int(n) for n in re.findall(r'count: (\d+), Slot: \d+b, id: "minecraft:sand"', fb))


def module_info(module=MODULE):
    return c.call("slimefunhelper", action="get", module=module)


def set_settings(values, module=MODULE):
    info = module_info(module)
    settings = {s["key"]: s for s in info.get("settings", [])}
    payload = {}
    for key, value in values.items():
        s = settings.get(key) or next((v for k, v in settings.items() if k.endswith("." + key)), None)
        if s is None:
            raise RuntimeError(f"unknown setting {key} of {module}")
        payload[f"slimefunhelper:{info.get('group')}.{module}.settings.{s['path']}"] = value
    return c.call("config", request="MODIFY_CONFIG", payload=payload)


FLOORS_JS = """
var BM = Java.type('me.matl114.hacks.modules.survival.BatchMiner').INSTANCE;
function fld(o, n) { var f = o.getClass().getDeclaredField(n); f.setAccessible(true); return f.get(o); }
var out = {};
function field(n) { try { out[n] = String(fld(BM, n)); } catch (e) { out[n] = 'ERR ' + e; } }
['anchor', 'target', 'lastGoal', 'adjustCenter'].forEach(field);
try { out.debugState = String(BM.debugState()); } catch (e) { out.debugState = 'ERR ' + e; }
try {
  var ps = fld(BM, 'pathingSchedular');
  out.machineState = String(fld(fld(ps, 'machine'), 'state'));
} catch (e) { out.machineState = 'ERR ' + e; }
try {
  var ps = fld(BM, 'pathingSchedular');
  out.goal = String(ps.engine().getCurrentGoal());
} catch (e) { out.goal = 'ERR ' + e; }
JSON.stringify(out);
"""


STATE_JS = """
var BM = Java.type('me.matl114.hacks.modules.survival.BatchMiner').INSTANCE;
function fld(o, n) { var f = o.getClass().getDeclaredField(n); f.setAccessible(true); return f.get(o); }
function call(o, n) { var m = o.getClass().getDeclaredMethod(n); m.setAccessible(true); return m.invoke(o); }
var out = {};
function field(n) { try { out[n] = String(fld(BM, n)); } catch (e) { out[n] = 'ERR ' + e; } }
function method(n) { try { out[n] = String(call(BM, n)); } catch (e) { out[n] = 'ERR ' + e; } }
['anchor', 'target', 'lastGoal', 'adjustCenter', 'collectTarget'].forEach(field);
['computeGoal', 'shouldDischarge', 'shouldReplenish', 'isWaitingForContainer', 'isAwayFromStorage']
  .forEach(method);
try { out.debugState = String(BM.debugState()); } catch (e) { out.debugState = 'ERR ' + e; }
try {
  var ps = fld(BM, 'pathingSchedular');
  out.machineState = String(fld(fld(ps, 'machine'), 'state'));
} catch (e) { out.machineState = 'ERR ' + e; }
try {
  var ps = fld(BM, 'pathingSchedular');
  out.goal = String(ps.engine().getCurrentGoal());
} catch (e) { out.goal = 'ERR ' + e; }
JSON.stringify(out);
"""


def js(code):
    try:
        return c.call("execute_js", code=code).get("value")
    except McpToolError as e:
        return f"js failed: {e}"


def parse_debug_state(raw):
    state = dict(re.findall(r"([A-Za-z][A-Za-z0-9_]*)=([^\s]+)", str(raw or "")))
    for key, converter in (("fill", float), ("cycleMined", int), ("skippedDrops", int), ("usableTools", int)):
        try:
            state[key] = converter(state[key])
        except (KeyError, TypeError, ValueError):
            state[key] = None
    state["raw"] = str(raw or "")
    return state


def merge_stage_path(stages, state, timestamp=None, transitions=None):
    """Merge debugState's rolling path with sampled stages, preserving repeated cycles."""
    incoming = [part for part in str(state.get("path", "")).split(">") if part]
    stage = state.get("stage")
    if stage and (not incoming or incoming[-1] != stage):
        incoming.append(stage)
    overlap = 0
    for size in range(min(len(stages), len(incoming)), 0, -1):
        if stages[-size:] == incoming[:size]:
            overlap = size
            break
    old_size = len(stages)
    additions = incoming[overlap:]
    stages.extend(additions)
    if transitions is not None:
        for index in range(old_size, len(stages)):
            if index:
                transitions.append((timestamp, stages[index - 1], stages[index]))
    return additions


def batchmine_state():
    try:
        raw = c.call(
            "execute_js", code="Java.type('me.matl114.hacks.modules.survival.BatchMiner').INSTANCE.debugState()"
        ).get("value")
        return parse_debug_state(raw)
    except McpToolError as e:
        return {"stateError": str(e), "stage": None, "fill": None, "cycleMined": None,
                "skippedDrops": None, "usableTools": None, "raw": ""}


STAGE_CYCLES = [("PICKUP", "STORE", "PICKUP"), ("COLLECT", "STORE", "PICKUP")]


def contains_stage_cycle(stages):
    return any(stages[i:i + len(cycle)] == list(cycle)
               for cycle in STAGE_CYCLES for i in range(len(stages) - len(cycle) + 1))


def desert_run(x0, y0, z0, d, max_len=128):
    dx, dz = DIRS[d]
    n = 0
    for a in range(0, max_len + 1, 8):
        r = c.call("world", mode="biome", x=x0 + dx * a, y=y0, z=z0 + dz * a)
        if not r.get("chunkLoaded") or "desert" not in str(r.get("biome")):
            break
        n = a
    return n


DESERT_AREA_CHUNKS = 8  # every chunk within this many chunks of the start must be desert
NON_DESERT_NEAR = ("minecraft:river", "minecraft:warm_ocean", "minecraft:lukewarm_ocean", "minecraft:beach")


def non_desert_chunks(x0, y0, z0, radius=DESERT_AREA_CHUNKS, load_timeout=30.0):
    """Biome at the centre of every chunk within `radius` chunks (circle) of the start; returns the non-desert ones.

    Chunks still unloaded after load_timeout count as non-desert, so an unchecked area never passes."""
    cx0, cz0 = x0 >> 4, z0 >> 4
    pending = [(cx0 + i, cz0 + j) for i in range(-radius, radius + 1) for j in range(-radius, radius + 1)
               if i * i + j * j <= radius * radius]
    bad = {}
    deadline = time.time() + load_timeout
    while pending:
        unloaded = []
        for cx, cz in pending:
            r = c.call("world", mode="biome", x=cx * 16 + 8, y=y0, z=cz * 16 + 8)
            if not r.get("chunkLoaded"):
                unloaded.append((cx, cz))
            elif r.get("biome") != "minecraft:desert":
                bad[(cx, cz)] = r.get("biome")
        pending = unloaded
        if pending and time.time() > deadline:
            bad.update({p: "unloaded" for p in pending})
            break
        if pending:
            time.sleep(1)
    return bad


def scan_counts(ids, box):
    r = c.call("world", mode="scan", blocks=ids, pageSize=1, **box)
    return r.get("counts", {}), r.get("chunksUnloaded", 0)


def main():
    global RADIUS
    ap = argparse.ArgumentParser()
    add_kit_path_arg(ap)
    ap.add_argument("--timeout", type=float, default=3600)
    ap.add_argument("--interval", type=float, default=15)
    ap.add_argument("--start", type=int, nargs=2, help="x z to start from (placed on the surface); default: here")
    ap.add_argument("--separate-pickup", action="store_true",
                    help="turn on BatchMine separate-pickup (COLLECT stage); default off")
    ap.add_argument("--min-rate", type=float, default=600,
                    help="minimum net sand stored per minute for PASS (default: 600)")
    ap.add_argument("--find-desert", action="store_true",
                    help="start at a fresh spot deep inside a large desert found by find_desert.py")
    find_desert.add_search_args(ap)
    ap.add_argument("--radius", type=int, default=RADIUS,
                    help=f"BatchMine explore-radius; the checked square is this plus 16 (default {RADIUS})")
    ap.add_argument("--out",
                    default=str(LOG_DIR / (Path(__file__).stem + ".log")),
                    help="log file (default: test-mcp-scripts/logs/test-batch-mine-speed.log)")
    args = ap.parse_args()
    RADIUS = args.radius
    c.wait_ready(timeout=60)
    if not c.call("connection").get("inWorld"):
        c.call("local_world", action="join", name=WORLD, waitMillis=120000)
        time.sleep(5)
    result = {}
    try:
        result = run(args)
    finally:
        try:
            c.call("slimefunhelper", action="disable", module=MODULE)
        except Exception as e:  # noqa: BLE001
            log("cleanup error", e)
        log("FINAL", json.dumps(result, ensure_ascii=False))
        Path(args.out).write_text("\n".join(log_lines), encoding="utf-8")


def box_spots(x0, y0, z0):
    """Direction with the longest desert run, the runs, and the four box spots (x, surface y or None, z) behind
    the start, outside the strip (along < 0)."""
    runs = {d: desert_run(x0, y0, z0, d) for d in DIRS}
    d = max(runs, key=runs.get)
    dx, dz = DIRS[d]
    lx, lz = -dz, dx  # lateral (clockwise of forward)
    spots = []
    for along, side in ((-3, -2), (-3, 2), (-5, -2), (-5, 2)):
        bx, bz = x0 + dx * along + lx * side, z0 + dz * along + lz * side
        spots.append((bx, surface_y(bx, bz, y0), bz))
    return d, runs, spots


def run(args):
    c.call("slimefunhelper", action="disable", module=MODULE)
    # with --find-desert, a candidate whose surface is not desert (the biome search is coarse) is skipped
    for _attempt in range(12 if args.find_desert else 1):
        if args.find_desert:
            # rivers cut most deserts: skip candidates with one (or an ocean) closer than the checked area first
            args.start = list(find_desert.pick_start(
                c, cache_path=args.desert_cache, log=log,
                accept=lambda x, z: find_desert.far_from(c, x, z, NON_DESERT_NEAR, DESERT_AREA_CHUNKS * 16 + 24, log),
                **find_desert.search_args(args)))
        if args.start:
            cmd("/gamemode creative")
            # load the target chunks first: spreadplayers does nothing for an unloaded target
            cmd(f"/tp @s {args.start[0]} 200 {args.start[1]}", wait=3000)
            time.sleep(12 if args.find_desert else 6)  # a fresh desert far away has to be generated first
            cmd(f"/spreadplayers {args.start[0]} {args.start[1]} 0 1 false @s", wait=3000)
            time.sleep(4)
        p = pose()["position"]
        x0, y0, z0 = int(p["x"] // 1), int(p["y"] // 1), int(p["z"] // 1)
        biome = c.call("world", mode="biome", x=x0, y=y0, z=z0).get("biome")
        if not args.find_desert:
            break
        bad = non_desert_chunks(x0, y0, z0) if biome == "minecraft:desert" else {}
        if biome == "minecraft:desert" and not bad:
            log("desert area ok", {"radiusChunks": DESERT_AREA_CHUNKS})
            break
        log("skip start", {"pos": [x0, y0, z0], "biome": biome, "nonDesertChunks": len(bad),
                           "biomes": dict(Counter(bad.values()))})
    else:
        raise RuntimeError("no desert start whose whole area is desert; rerun find_desert with a larger grid")
    d, runs, spots = box_spots(x0, y0, z0)
    log("start", {"pos": [x0, y0, z0], "biome": biome, "desertRuns": runs, "direction": d})

    # four empty shulker boxes on the ground behind the start, outside the strip (along < 0)
    cmd("/gamemode creative")
    cmd("/kill @e[type=item,distance=..32]")
    # leftovers of an earlier run would be covered by the new boxes and could never be opened again
    cmd(f"/fill {x0 - 12} {y0 - 6} {z0 - 12} {x0 + 12} {y0 + 6} {z0 + 12} air replace minecraft:shulker_box")
    boxes = []
    for bx, by, bz in spots:
        cmd(f"/setblock {bx} {by} {bz} shulker_box")
        cmd(f"/fill {bx} {by + 1} {bz} {bx} {by + 2} {bz} air")  # a box needs room above to open
        boxes.append((bx, by, bz))
    log("boxes", boxes)
    cmd("/clear @s")
    cmd(f"/item replace entity @s hotbar.0 with {SHOVEL} 1")
    for slot in range(1, 1 + SPARE_SHOVELS):  # spares, so a 20 minute run is not cut short by tool wear
        cmd(f"/item replace entity @s hotbar.{slot} with {SHOVEL} 1")
    cmd("/gamemode survival")
    cmd("/effect give @s minecraft:resistance infinite 4 true")  # Resistance V: no deaths mid-test
    time.sleep(1)

    set_settings({"enable-auto-expand-shulker": True, "enable-auto-expand-chest": False, "replenish": True,
                  "discharge": True}, module="Schedular")
    set_settings({"storage-settings.enable-storage": True, "drops-and-collects.collect-drops": True,
                  "storage-settings.required-empty-slots": 1, "storage-settings.auto-replenish-shovel": True,
                  "storage-settings.min-shovels": 1, "explore-radius": args.radius,
                  "drops-and-collects.separate-pickup": args.separate_pickup})

    y_lo, y_hi = y0 - 8, y0 + 12
    r = args.radius + 16  # targets within explore-radius of the start, plus the reach / drop margin
    area = {"x1": x0 - r, "x2": x0 + r, "z1": z0 - r, "z2": z0 + r, "y1": y_lo, "y2": y_hi}
    prot0, unl = scan_counts(PROTECTED, area)
    frag0, _ = scan_counts(FRAGILE, area)
    log("recorded area", area, prot0, frag0, "unloaded", unl)

    inv_sand_start = sum(s["count"] for s in inventory().get("nonEmptySlots", [])
                         if s.get("id") == "minecraft:sand" and s.get("slot", 99) < 36)
    seq0 = c.call("chat_history", limit=1).get("nextSeq", 0)
    c.call("slimefunhelper", action="enable", module=MODULE)
    t0 = time.time()
    initial_state = batchmine_state()
    stages, stage_transitions = [], []
    merge_stage_path(stages, initial_state, 0, stage_transitions)
    last_total, last_t, last_progress_t = inv_sand_start, t0, t0
    outcome, samples = "timeout", []
    next_sample, next_check, checks = t0 + args.interval, t0 + MINED_CHECK_SEC, 0
    while time.time() - t0 < args.timeout:
        time.sleep(max(0.05, min(next_sample, next_check) - time.time()))
        now = time.time()
        if now >= next_check:
            next_check += MINED_CHECK_SEC
            checks += 1
            inv = inventory().get("nonEmptySlots", [])
            mined = {"drops": drop_sand(area),
                     "inventory": sum(s["count"] for s in inv
                                      if s.get("id") == "minecraft:sand" and s.get("slot", 99) < 36) - inv_sand_start,
                     "boxes": sum(container_sand(b) for b in boxes)}
            mined["total"] = sum(mined.values())
            log("MINED_CHECK", json.dumps({"t": round(now - t0), "check": checks, **mined}))
            if checks == 1 and mined["total"] < MIN_FIRST_MINED:
                outcome = "slow-start"
                log(f"ERROR slow start: {mined['total']} sand mined in the first {MINED_CHECK_SEC} s "
                    f"(< {MIN_FIRST_MINED})")
                log("STALL probe", js(FLOORS_JS))
                log("STALL state", js(STATE_JS))
                c.call("screenshot", maxWidth=854)
                break
        if now < next_sample:
            continue
        next_sample = now + args.interval
        pp = pose().get("position", {})
        dist = round(((pp.get("x", x0) - x0) ** 2 + (pp.get("z", z0) - z0) ** 2) ** 0.5, 1)
        inv = inventory().get("nonEmptySlots", [])
        inv_sand = sum(s["count"] for s in inv if s.get("id") == "minecraft:sand" and s.get("slot", 99) < 36)
        empty = 36 - len({s.get("slot") for s in inv if s.get("slot", 99) < 36})
        shovel = next((s for s in inv if s.get("id") == "minecraft:netherite_shovel"), None)
        box_sand = [container_sand(b) for b in boxes]
        total = inv_sand + sum(box_sand)
        window = (total - last_total) / max(1e-6, (now - last_t)) * 60
        overall = (total - inv_sand_start) / max(1e-6, (now - t0)) * 60
        warns = sum(1 for m in c.call("chat_history", sinceSeq=seq0, limit=500).get("messages", [])
                    if NO_CONTAINER_TEXT in m.get("text", ""))
        drops = c.call("entity", mode="range", radius=24, types=["minecraft:item"], limit=1).get("total", 0)
        enabled = module_info().get("enabled")
        state = batchmine_state()
        stage = state.get("stage")
        merge_stage_path(stages, state, round(now - t0, 1), stage_transitions)
        elapsed_sec = max(now - t0, 1e-6)
        sample = {"t": round(now - t0), "dist": dist, "pos": [round(pp.get("x", 0), 1), round(pp.get("y", 0), 1),
                                                               round(pp.get("z", 0), 1)],
                  "invSand": inv_sand, "emptySlots": empty, "boxSand": box_sand, "total": total,
                  "perMinWindow": round(window), "perMinOverall": round(overall), "dropsLeft": drops,
                  "shovelDamage": shovel and shovel.get("damage"), "warnings": warns, "enabled": enabled,
                  "stage": stage, "stagePath": list(stages), "fill": state.get("fill"),
                  "cycleMined": state.get("cycleMined"), "skippedDrops": state.get("skippedDrops"),
                  "usableTools": state.get("usableTools"), "debugState": state.get("raw"),
                  "planner": js(FLOORS_JS)}
        samples.append(sample)
        log("PROGRESS", json.dumps(sample, ensure_ascii=False))
        if total > last_total:
            last_progress_t = now
        last_total, last_t = total, now
        boxes_full = all(s >= BOX_CAPACITY for s in box_sand)
        if not enabled:
            outcome = "module-disabled"
            break
        if stage == "FINISHED":
            outcome = "finished"
            break
        if boxes_full and empty == 0:
            outcome = "full"
            break
        if warns > 0:
            outcome = "no-container-warning"
            break
        if now - last_progress_t > 90:
            outcome = "stall"
            log("STALL probe", js(FLOORS_JS))
            log("STALL state", js(STATE_JS))
            c.call("screenshot", maxWidth=854)
            break
    run_end = time.time()
    c.call("slimefunhelper", action="disable", module=MODULE)
    time.sleep(1)
    prot1, _ = scan_counts(PROTECTED, area)
    frag1, _ = scan_counts(FRAGILE, area)
    lost = {k: prot0.get(k, 0) - prot1.get(k, 0) for k in set(prot0) | set(prot1) if prot0.get(k, 0) != prot1.get(k, 0)}
    frag = {k: frag0.get(k, 0) - frag1.get(k, 0) for k in set(frag0) | set(frag1) if frag0.get(k, 0) != frag1.get(k, 0)}
    last = samples[-1] if samples else {}
    inventory_end = inventory().get("nonEmptySlots", [])
    inv_sand_end = sum(s["count"] for s in inventory_end
                       if s.get("id") == "minecraft:sand" and s.get("slot", 99) < 36)
    box_sand_end = [container_sand(b) for b in boxes]
    total_end = inv_sand_end + sum(box_sand_end)
    elapsed_sec = max(run_end - t0, 1e-6)
    elapsed_minutes = elapsed_sec / 60
    stored_per_minute = (sum(box_sand_end) + inv_sand_end - inv_sand_start) / elapsed_minutes
    mined_per_minute = total_end / elapsed_minutes
    full_cycle_seen = contains_stage_cycle(stages)
    transition_counts = dict(Counter(f"{a}->{b}" for _, a, b in stage_transitions))
    early_disable = outcome == "module-disabled"
    passed = (outcome in ("timeout", "full", "finished") and not early_disable and full_cycle_seen
              and stored_per_minute >= args.min_rate and not lost)
    c.call("screenshot", maxWidth=854)
    return {"outcome": outcome, "elapsedSec": round(elapsed_sec, 1), "direction": d, "distance": last.get("dist"),
            "inventorySandStart": inv_sand_start, "inventorySandEnd": inv_sand_end,
            "boxSand": box_sand_end, "totalSand": total_end,
            "storedPerMinute": round(stored_per_minute, 1), "minedPerMinute": round(mined_per_minute, 1),
            "minRate": args.min_rate, "separatePickup": args.separate_pickup,
            "stagePath": stages, "stageTransitions": stage_transitions, "transitionCounts": transition_counts,
            "fullCycleSeen": full_cycle_seen, "earlyDisable": early_disable,
            "dropsLeft": last.get("dropsLeft"), "shovelDamage": last.get("shovelDamage"),
            "protectedLost": lost, "fragileLost": frag,
            "pass": passed}


if __name__ == "__main__":
    main()
