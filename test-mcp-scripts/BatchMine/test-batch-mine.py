# Test flow: BatchMine cycle stages, sand storage, shovel selection, and arena safety.
#   Setup: local world "batchmine-test2" (cheats on). The existing command-built arena stays 40 blocks above the
#          player (origin O = player x/z, y + 40; override with --origin x y z): stone floor at O.y-1, sand
#          O.y..O.y+4 over along 2..30 (east), side -4..4, and three cobblestone obstacles. Inventory and containers
#          vary by phase. Arena phases use collect-ratio 0.3 by default (override with --collect-ratio) so each
#          compact run reaches COLLECT and STORE promptly. Drops may remain; the script logs dropsLeft and stage data.
#          The player always gets Resistance V (infinite) when switched to survival, so it does not die mid-test.
#   Steps (phases, --phase all runs them in this order):
#          nostorage    no containers, storage off: finish the sand slab after seeing MINE and COLLECT.
#          pause        no containers and one free slot: when full, stay in STORE without mining or moving and warn.
#          store        empty chest behind the start and one free slot: fill the chest, leave STORE, and finish the slab
#                       or reach FINISHED.
#          expand-inv   two inventory shulkers: place a container, store sand in it, and reach STORE.
#          expand-chest supply chest with shulkers / chests: place containers one at a time and store sand in one.
#          replenish    almost-broken iron shovel and a netherite shovel in a chest: obtain a usable shovel and see
#                       REPLENISH in the recorded path.
#          tool-wear    held shovel has 9 durability left and stays undamaged; a usable backpack shovel mines,
#                       then COLLECT -> STORE -> REPLENISH is reached with no replacement shovel supplied.
#          floating     replace the floor under rows 8..20 and the start with sand over a 3-deep pit. Finish the
#                       run without falling below the pit; the floor check ignores cells intentionally replaced.
#   Contract: BatchMine remains enabled in FINISHED until this script disables it for cleanup. debugState() includes
#             the last 16 stages; the script merges that path with sampled stages to retain brief transitions.
#             STORE fills containers in range before leaving, and expansion places containers one at a time.
#   Pass: each phase reports stages, fill ratio, cycleMined, skippedDrops, usableTools and dropsLeft. Stored-sand /
#         stage checks follow each phase's contract; arena safety checks apply where relevant. Drops may remain.
#   Output: test-mcp-scripts/logs/test-batch-mine.log by default (override with --out).
import argparse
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

WORLD = "batchmine-test2"
MODULE = "BatchMine"
GOOD_SHOVEL = 'netherite_shovel[enchantments={efficiency:5}]'
NO_CONTAINER_TEXT = "背包已满且找不到可存储的容器"

c = McpClient()
log_lines = []
O = [0, 150, 0]  # arena origin, set in main()


def log(*args):
    line = " ".join(str(a) for a in args)
    print(line, flush=True)
    log_lines.append(line)


# ---------------------------------------------------------------- arena geometry (relative to O)
def floor_y():
    return O[1] - 1


def sand_box(top_offset=4):
    return {"x1": O[0] + 2, "y1": O[1], "z1": O[2] - 4, "x2": O[0] + 30, "y2": O[1] + top_offset, "z2": O[2] + 4}


def slab_box():
    return sand_box(3)


def above_box():
    return {"x1": O[0] + 2, "y1": O[1] + 4, "z1": O[2] - 4, "x2": O[0] + 30, "y2": O[1] + 10, "z2": O[2] + 4}


def floor_box():
    return {"x1": O[0] - 6, "y1": floor_y(), "z1": O[2] - 8, "x2": O[0] + 36, "y2": floor_y(), "z2": O[2] + 8}


def arena_box():
    return {"x1": O[0] - 8, "y1": floor_y(), "z1": O[2] - 10, "x2": O[0] + 38, "y2": O[1] + 10, "z2": O[2] + 10}


def obstacles():
    return [(O[0] + 12, O[1], O[2]), (O[0] + 20, O[1] + 1, O[2] + 2), (O[0] + 26, O[1], O[2] - 3)]


def chest_a():
    return (O[0] - 3, O[1], O[2] + 3)


def chest_b():
    return (O[0] - 3, O[1], O[2] - 3)


# ---------------------------------------------------------------- MCP helpers
def cmd(text, wait=150):
    r = c.call("chat", text=text, waitMillis=wait)
    return [f.get("text") or "" for f in r.get("feedback", [])]


def count(block, box):
    return c.call("world", mode="scan", blocks=[block], pageSize=1, **box).get("total", 0)


def find_blocks(ids, box):
    r = c.call("world", mode="scan", blocks=ids, pageSize=500, **box)
    return [(m["x"], m["y"], m["z"], m["id"]) for m in r.get("matches", [])]


def pose():
    return c.call("player", mode="pose").get("pose", {})


def inventory():
    return c.call("player", mode="inventory").get("inventory", {})


def inv_count(item_id):
    return sum(s.get("count", 0) for s in inventory().get("nonEmptySlots", [])
               if s.get("id") == item_id and s.get("slot", 99) < 36)


def empty_slots():
    used = {s.get("slot") for s in inventory().get("nonEmptySlots", []) if s.get("slot", 99) < 36}
    return 36 - len(used)


def drops_near(radius=48):
    return c.call("entity", mode="range", radius=radius, types=["minecraft:item"], limit=1).get("total", 0)


def container_sand(pos):
    fb = " ".join(cmd(f"/data get block {pos[0]} {pos[1]} {pos[2]} Items", wait=500))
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
            raise RuntimeError(f"unknown setting {key} of {module}; have {sorted(settings)}")
        payload[f"slimefunhelper:{info.get('group')}.{module}.settings.{s['path']}"] = value
    return c.call("config", request="MODIFY_CONFIG", payload=payload)


def chat_seq():
    return c.call("chat_history", limit=1).get("nextSeq", 0)


def chat_since(seq):
    return [m.get("text", "") for m in c.call("chat_history", sinceSeq=seq, limit=500).get("messages", [])]


PROBE_JS = r"""
var BM = Java.type('me.matl114.hacks.modules.survival.BatchMine').INSTANCE;
function fld(o, n) { var f = o.getClass().getDeclaredField(n); f.setAccessible(true); return f.get(o); }
function call(o, n) { var m = o.getClass().getDeclaredMethod(n); m.setAccessible(true); return m.invoke(o); }
var out = {};
function field(n) { try { out[n] = String(fld(BM, n)); } catch (e) { out[n] = 'ERR ' + e; } }
function method(n) { try { out[n] = String(call(BM, n)); } catch (e) { out[n] = 'ERR ' + e; } }
['strip', 'front', 'currentTile', 'anchor'].forEach(field);
['standPos', 'standCenter', 'processGoal', 'shouldDischarge', 'shouldReplenish', 'isWaitingForContainer']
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
            "execute_js", code="Java.type('me.matl114.hacks.modules.survival.BatchMine').INSTANCE.debugState()"
        ).get("value")
        return parse_debug_state(raw)
    except McpToolError as e:
        return {"stateError": str(e), "stage": None, "fill": None, "cycleMined": None,
                "skippedDrops": None, "usableTools": None, "raw": ""}


def probe():
    try:
        log("PROBE", c.call("execute_js", code=PROBE_JS).get("value"))
    except McpToolError as e:
        log("PROBE failed", e)


# ---------------------------------------------------------------- setup
def ensure_world():
    if c.call("connection").get("inWorld"):
        return
    log("join", json.dumps(c.call("local_world", action="join", name=WORLD, waitMillis=120000))[:200])
    for _ in range(60):
        if c.call("connection").get("inWorld"):
            break
        time.sleep(1)
    time.sleep(3)


def build_arena(containers=()):
    """containers: iterable of (pos, block, [item specs placed into container.N])."""
    c.call("slimefunhelper", action="disable", module=MODULE)
    try:  # a phase that stopped mid-way may leave a container screen open
        c.call("gui", action="close")
    except McpToolError:
        pass
    cmd("/gamemode creative")
    cmd("/difficulty peaceful")
    cmd("/time set day")
    cmd(f"/tp @s {O[0] + 0.5} {O[1] + 2} {O[2] + 0.5} -90 0")
    time.sleep(1)
    cmd("/kill @e[type=item,distance=..80]")
    b = arena_box()
    cmd(f"/fill {b['x1']} {b['y1']} {b['z1']} {b['x2']} {b['y2']} {b['z2']} air")
    # sand that fell through the floating floor of an earlier run piles up below the arena and turns the deep drop
    # into a shallow pit Baritone walks into; keep the space below empty (in slices: /fill is limited in volume)
    for y0 in range(floor_y() - 45, floor_y() - 1, 10):
        cmd(f"/fill {b['x1']} {y0} {b['z1']} {b['x2']} {min(y0 + 9, floor_y() - 1)} {b['z2']} air")
    f = floor_box()
    cmd(f"/fill {f['x1']} {f['y1']} {f['z1']} {f['x2']} {f['y2']} {f['z2']} stone")
    s = sand_box()
    cmd(f"/fill {s['x1']} {s['y1']} {s['z1']} {s['x2']} {s['y2']} {s['z2']} sand")
    for (x, y, z) in obstacles():
        cmd(f"/setblock {x} {y} {z} cobblestone")
    for pos, block, items in containers:
        cmd(f"/setblock {pos[0]} {pos[1]} {pos[2]} {block}")
        for i, spec in enumerate(items):
            cmd(f"/item replace block {pos[0]} {pos[1]} {pos[2]} container.{i} with {spec}")


def give_inventory(hotbar, main):
    """hotbar / main: lists of item specs ('' = empty) for hotbar.0.. and inventory.0.. (slots 9..35)."""
    cmd("/clear @s")
    for i, spec in enumerate(hotbar):
        if spec:
            cmd(f"/item replace entity @s hotbar.{i} with {spec}", wait=40)
    for i, spec in enumerate(main):
        if spec:
            cmd(f"/item replace entity @s inventory.{i} with {spec}", wait=40)


def start_player():
    cmd(f"/tp @s {O[0] + 0.5} {O[1]} {O[2] + 0.5} -90 0")
    cmd("/gamemode survival")
    cmd("/effect give @s minecraft:resistance infinite 4 true")  # Resistance V: no deaths mid-test
    time.sleep(1.5)


BASE_SETTINGS = {
    "direction": "EAST", "half-width": 4, "mine-height": 4, "max-length": 31,
    "max-dig-down": 2, "drops-and-collects.collect-drops": True, "storage-settings.required-empty-slots": 1,
    "storage-settings.auto-replenish-shovel": True, "storage-settings.min-shovels": 1, "auto-select-tool": True,
    # tile exploration around the start (tiles of 16 rows x 9 sides): the arena is tiles (0,0) and (1,0); the small
    # radius keeps the probing of the empty air around it short
    "explore": True, "explore-radius": 32,
}


def scheduler(expand_shulker=True, expand_chest=False):
    set_settings({"enable-auto-expand-shulker": expand_shulker, "enable-auto-expand-chest": expand_chest,
                  "replenish": True, "discharge": True}, module="Schedular")


# ---------------------------------------------------------------- run loop
def snapshot(t0):
    p = pose().get("position", {})
    state = batchmine_state()
    snap = {"t": round(time.time() - t0, 1), "pos": [round(p.get("x", 0), 2), round(p.get("y", 0), 2),
                                                    round(p.get("z", 0), 2)],
            "slab": count("minecraft:sand", slab_box()), "above": count("minecraft:sand", above_box()),
            "drops": drops_near(), "sandInv": inv_count("minecraft:sand"), "empty": empty_slots(),
            "enabled": module_info().get("enabled"), "stage": state.get("stage"), "path": state.get("path"),
            "fill": state.get("fill"),
            "cycleMined": state.get("cycleMined"), "skippedDrops": state.get("skippedDrops"),
            "usableTools": state.get("usableTools"), "debugState": state.get("raw")}
    log("PROGRESS", json.dumps(snap, ensure_ascii=False))
    return snap


def run_until_done(timeout, stop_when=None, stall_limit=10, sample_observer=None):
    """Enable the module and poll every 2 s until it finishes, stop_when(snap) is true, it stalls or times out."""
    floor0, cobble0 = count("minecraft:stone", floor_box()), count("minecraft:cobblestone", sand_box())
    c.call("slimefunhelper", action="enable", module=MODULE)
    t0 = time.time()
    initial_state = batchmine_state()
    transitions, hist, last, stall, outcome = [], [], None, 0, "timeout"
    stages = []
    merge_stage_path(stages, initial_state, 0, transitions)
    while time.time() - t0 < timeout:
        time.sleep(2)
        s = snapshot(t0)
        hist.append(s)
        merge_stage_path(stages, s, s["t"], transitions)
        s["stagePath"] = list(stages)
        if sample_observer:
            sample_observer(s)
        if not s["enabled"]:
            outcome = "module-disabled"
            break
        if s.get("stage") == "FINISHED":
            outcome = "finished"
            break
        if stop_when and stop_when(s):
            outcome = "stop_when"
            break
        key = (s["slab"], s["above"], tuple(s["pos"]))
        stall = stall + 1 if key == last else 0
        last = key
        if stall == 5:
            probe()
        if stall >= stall_limit:
            outcome = "stall"
            probe()
            break
    c.call("slimefunhelper", action="disable", module=MODULE)
    final = snapshot(t0)
    if sample_observer:
        sample_observer(final)
    return {"outcome": outcome, "elapsed": final["t"], "final": final, "history": hist,
            "stages": stages, "transitions": transitions,
            "floorIntact": count("minecraft:stone", floor_box()) == floor0,
            "obstaclesKept": count("minecraft:cobblestone", sand_box()) == cobble0 == 3,
            "minY": min([h["pos"][1] for h in hist] or [final["pos"][1]])}


def report(name, run, extra, passed):
    res = {"phase": name, "pass": passed, "outcome": run["outcome"], "elapsed": run["elapsed"],
           "slabLeft": run["final"]["slab"], "aboveLeft": run["final"]["above"], "dropsLeft": run["final"]["drops"],
           "stages": run["stages"], "stageTransitions": run["transitions"],
           "fill": run["final"]["fill"], "cycleMined": run["final"]["cycleMined"],
           "skippedDrops": run["final"]["skippedDrops"], "usableTools": run["final"]["usableTools"],
           "floorIntact": run["floorIntact"], "obstaclesKept": run["obstaclesKept"], "minY": run["minY"]}
    res.update(extra)
    log("RESULT", json.dumps(res, ensure_ascii=False))
    return res


def base_ok(run):
    return run["floorIntact"] and run["obstaclesKept"] and run["minY"] >= O[1] - 0.01


# ---------------------------------------------------------------- phases
def phase_nostorage(timeout, collect_ratio):
    scheduler()
    build_arena()
    give_inventory([], ["", "", GOOD_SHOVEL])  # shovel in the backpack: auto-select-tool must put it in hand
    start_player()
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": False, "collect-ratio": collect_ratio}))
    run = run_until_done(timeout)
    passed = (run["outcome"] == "finished" and run["final"]["slab"] == 0 and run["floorIntact"]
              and run["obstaclesKept"] and "MINE" in run["stages"] and "COLLECT" in run["stages"])
    return report("nostorage", run, {"sandInv": run["final"]["sandInv"]}, passed)


def phase_pause(timeout, collect_ratio):
    scheduler(expand_shulker=True, expand_chest=True)
    build_arena()
    give_inventory([GOOD_SHOVEL] + ["sand 64"] * 8, ["sand 64"] * 26)  # 35 used, 1 free
    start_player()
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": True, "collect-ratio": collect_ratio}))
    seq = chat_seq()
    state = {"fullAt": None}

    def stop_when(s):
        # "full" = waiting in STORE with no free slot. An earlier STORE that could not store anything and went back
        # to MINE (fill ratio above the threshold, inventory not yet full) is correct and does not count.
        if s.get("stage") != "STORE":
            state["fullAt"] = None
        elif s.get("empty") == 0 and state["fullAt"] is None:
            state["fullAt"] = s
        return state["fullAt"] is not None and s["t"] - state["fullAt"]["t"] >= 25

    run = run_until_done(timeout, stop_when=stop_when, stall_limit=999)
    full = state["fullAt"]
    warns = sum(1 for t in chat_since(seq) if NO_CONTAINER_TEXT in t)
    after = [h for h in run["history"] if full and h["t"] >= full["t"]]
    moved = max((((h["pos"][0] - full["pos"][0]) ** 2 + (h["pos"][2] - full["pos"][2]) ** 2) ** 0.5
                 for h in after), default=None)
    mined_after = ((full["slab"] + full["above"]) - (after[-1]["slab"] + after[-1]["above"])) if after else None
    extra = {"fullAt": full and full["t"], "fullPos": full and full["pos"], "movedAfterFull": moved,
             "minedAfterFull": mined_after, "warnings": warns}
    passed = ("STORE" in run["stages"] and full is not None and moved is not None and moved <= 1.5
              and mined_after == 0 and warns >= 2 and run["outcome"] != "module-disabled" and base_ok(run))
    return report("pause", run, extra, passed)


def phase_store(timeout, collect_ratio):
    scheduler()
    build_arena([(chest_a(), "chest", [])])
    give_inventory([GOOD_SHOVEL] + ["sand 64"] * 8, ["sand 64"] * 26)
    inv0 = inv_count("minecraft:sand")
    start_player()
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": True, "collect-ratio": collect_ratio}))
    slab0 = count("minecraft:sand", slab_box()) + count("minecraft:sand", above_box())
    run = run_until_done(timeout)
    stored = container_sand(chest_a())
    extra = {"chestSand": stored, "sandInv": run["final"]["sandInv"], "sandStart": inv0, "arenaSand": slab0,
             "accounted": stored + run["final"]["sandInv"] - inv0, "dropsLeft": run["final"]["drops"]}
    store_left = (stage_sequence_seen(run["stages"], ["STORE", "MINE"])
                  or stage_sequence_seen(run["stages"], ["STORE", "FINISHED"]))
    chest_full = stored >= 27 * 64
    slab_done = run["final"]["slab"] == 0 or run["outcome"] == "finished"
    extra.update({"chestFull": chest_full, "storeLeftAfterFull": store_left, "slabDoneOrFinished": slab_done})
    passed = (run["outcome"] != "module-disabled" and base_ok(run) and stored > 0 and chest_full
              and store_left and slab_done)
    return report("store", run, extra, passed)


def placed_containers():
    found = find_blocks(["minecraft:shulker_box", "minecraft:chest"], arena_box())
    return [(x, y, z, i, container_sand((x, y, z))) for x, y, z, i in found]


def shovel_remaining(item):
    return item.get("maxDamage", 2031) - item.get("damage", 0)


def usable_shovel(item):
    return item.get("id") == "minecraft:netherite_shovel" and shovel_remaining(item) >= 10


def shovel_at_slot(items, slot, item_id="minecraft:netherite_shovel"):
    return next((item for item in items if item.get("slot") == slot
                 and item.get("id") == item_id), None)


def stage_sequence_seen(stages, wanted):
    return any(stages[i:i + len(wanted)] == wanted for i in range(len(stages) - len(wanted) + 1))


def phase_expand_inv(timeout, collect_ratio):
    scheduler(expand_shulker=True, expand_chest=False)
    build_arena()
    give_inventory([GOOD_SHOVEL, "shulker_box 1", "shulker_box 1"] + ["sand 64"] * 6, ["sand 64"] * 26)
    start_player()
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": True, "collect-ratio": collect_ratio}))
    seq = chat_seq()
    run = run_until_done(timeout)
    boxes = placed_containers()
    warns = sum(1 for t in chat_since(seq) if NO_CONTAINER_TEXT in t)
    extra = {"placed": boxes, "warnings": warns, "shulkersLeftInInv": inv_count("minecraft:shulker_box")}
    stored = sum(b[4] for b in boxes if b[3] == "minecraft:shulker_box")
    extra["storedSand"] = stored
    passed = run["outcome"] != "module-disabled" and base_ok(run) and stored > 0 and "STORE" in run["stages"]
    return report("expand-inv", run, extra, passed)


def phase_expand_chest(timeout, collect_ratio):
    scheduler(expand_shulker=True, expand_chest=True)
    supply = ["shulker_box 1", "shulker_box 1", "chest 1", "chest 1"]
    build_arena([(chest_b(), "chest", supply)])
    give_inventory([GOOD_SHOVEL] + ["sand 64"] * 8, ["sand 64"] * 26)
    start_player()
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": True, "collect-ratio": collect_ratio}))
    seq = chat_seq()
    placement = {"seen": set(), "events": [], "firstPos": None, "sameSampleEmpty": False}

    def record_placements(s):
        found = [b for b in placed_containers() if (b[0], b[1], b[2]) != chest_b()]
        by_pos = {(b[0], b[1], b[2]): b for b in found}
        new = [by_pos[pos] for pos in sorted(by_pos) if pos not in placement["seen"]]
        for box in new:
            pos = (box[0], box[1], box[2])
            placement["seen"].add(pos)
            if placement["firstPos"] is None:
                placement["firstPos"] = pos
            event = {"t": s["t"], "pos": pos, "id": box[3], "sand": box[4]}
            placement["events"].append(event)
            log("CONTAINER PLACED", json.dumps(event))
        if len(new) > 1:
            first = by_pos.get(placement["firstPos"])
            if first and first[4] == 0:
                placement["sameSampleEmpty"] = True
                log("CONTAINER PLACEMENT VIOLATION", s["t"], "multiple placed in one sample while first is empty")
        s["placedContainers"] = found

    run = run_until_done(timeout, sample_observer=record_placements)
    boxes = [b for b in placed_containers() if (b[0], b[1], b[2]) != chest_b()]
    fb = " ".join(cmd(f"/data get block {chest_b()[0]} {chest_b()[1]} {chest_b()[2]} Items", wait=500))
    warns = sum(1 for t in chat_since(seq) if NO_CONTAINER_TEXT in t)
    extra = {"placed": boxes, "placementTimes": placement["events"], "supplyLeft": fb[-300:], "warnings": warns,
             "oneAtATime": not placement["sameSampleEmpty"]}
    stored = sum(b[4] for b in boxes)
    extra["storedSand"] = stored
    passed = (run["outcome"] != "module-disabled" and base_ok(run) and stored > 0 and "STORE" in run["stages"]
              and not placement["sameSampleEmpty"])
    return report("expand-chest", run, extra, passed)


def phase_replenish(timeout, collect_ratio):
    scheduler()
    build_arena([(chest_b(), "chest", [f"{GOOD_SHOVEL} 1"])])
    give_inventory(["iron_shovel[damage=249] 1"], [])
    start_player()
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": True, "max-length": 8, "collect-ratio": collect_ratio}))
    c.call("slimefunhelper", action="enable", module=MODULE)
    t0, got = time.time(), False
    initial_state = batchmine_state()
    stages, transitions, history = [], [], []
    merge_stage_path(stages, initial_state, 0, transitions)
    outcome = "timeout"
    while time.time() - t0 < timeout:
        time.sleep(1)
        snap = snapshot(t0)
        history.append(snap)
        merge_stage_path(stages, snap, snap["t"], transitions)
        snap["stagePath"] = list(stages)
        if any(usable_shovel(item) for item in inventory().get("nonEmptySlots", [])):
            got = True
        if not snap["enabled"]:
            outcome = "module-disabled"
            break
        if snap.get("stage") == "FINISHED":
            outcome = "finished"
            break
        if got and "REPLENISH" in stages:
            outcome = "usable-shovel"
            break
    c.call("slimefunhelper", action="disable", module=MODULE)
    final = snapshot(t0)
    res = {"phase": "replenish", "pass": got and "REPLENISH" in stages and outcome != "module-disabled",
           "outcome": outcome, "elapsed": final["t"], "stages": stages,
           "stageTransitions": transitions, "usableShovel": got, "fill": final["fill"],
           "cycleMined": final["cycleMined"], "skippedDrops": final["skippedDrops"],
           "usableTools": final["usableTools"], "dropsLeft": final["drops"]}
    log("RESULT", json.dumps(res))
    return res


def phase_tool_wear(timeout, collect_ratio):
    scheduler()
    build_arena([(chest_a(), "chest", [])])  # storage is available, but no shovel supply exists
    held_spec = "iron_shovel[damage=241] 1"  # 9 durability remains; this tool is below the usable threshold
    usable_spec = "netherite_shovel[damage=2011] 1"  # 20 durability remains, enough to reach the threshold in-arena
    give_inventory([held_spec], [usable_spec])
    start_player()
    initial_items = inventory().get("nonEmptySlots", [])
    held_before = shovel_at_slot(initial_items, 0, "minecraft:iron_shovel")
    usable_before = next((item for item in initial_items if item.get("id") == "minecraft:netherite_shovel"
                          and item.get("slot") != 0), None)
    held_damage = held_before.get("damage") if held_before else None
    usable_damage = usable_before.get("damage") if usable_before else None
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": True, "collect-ratio": collect_ratio}))
    slab_before = count("minecraft:sand", slab_box())

    def saw_replenish_path(snap):
        return "REPLENISH" in snap.get("stagePath", []) and snap.get("usableTools") == 0

    run = run_until_done(timeout, stop_when=saw_replenish_path, stall_limit=999)
    final_items = inventory().get("nonEmptySlots", [])
    held_after = next((item for item in final_items if item.get("id") == "minecraft:iron_shovel"), None)
    held_after_damage = held_after.get("damage") if held_after else None
    end_damage_values = [item.get("damage") for item in final_items if item.get("id") == "minecraft:netherite_shovel"]
    healthy_used = (usable_damage is not None and any(damage is not None and damage > usable_damage
                                                       and damage != held_damage for damage in end_damage_values))
    sequence = ["COLLECT", "STORE", "REPLENISH"]
    path_seen = stage_sequence_seen(run["stages"], sequence)
    no_usable_at_replenish = any("REPLENISH" in s.get("stagePath", []) and s.get("usableTools") == 0
                                 for s in run["history"])
    extra = {"heldDamageStart": held_damage, "heldDamageEnd": held_after_damage,
             "usableDamageStart": usable_damage, "shovelDamageEnd": end_damage_values,
             "slabBefore": slab_before, "slabAfter": run["final"]["slab"], "toolStagePath": sequence,
             "toolStagePathSeen": path_seen, "noUsableToolsAtReplenish": no_usable_at_replenish,
             "usableToolsAtEnd": run["final"]["usableTools"]}
    passed = (run["outcome"] != "module-disabled" and base_ok(run)
              and held_damage is not None and held_after_damage == held_damage
              and healthy_used and run["final"]["slab"] < slab_before and path_seen and no_usable_at_replenish)
    return report("tool-wear", run, extra, passed)


def phase_floating(timeout, collect_ratio):
    scheduler()
    build_arena()
    fy = floor_y()
    # stone bottoms 4 below the floor: falling sand (and the player) end in a 3-deep pit, not 40 blocks down
    cmd(f"/fill {O[0] + 8} {fy - 4} {O[2] + 1} {O[0] + 20} {fy - 4} {O[2] + 4} stone")
    cmd(f"/fill {O[0] - 1} {fy - 4} {O[2] - 1} {O[0] + 1} {fy - 4} {O[2] + 1} stone")
    # sand replacing stone without block updates: it stays in place over the air below the arena until updated
    cmd(f"/fill {O[0] + 8} {fy} {O[2] + 1} {O[0] + 20} {fy} {O[2] + 4} sand strict")
    # start pad: a floating sand column three high (floor level - 1 .. O.y + 1); the player stands on top of it, so
    # the planner picks a floor below the feet and mining the pad would drop the whole column with the player
    cmd(f"/fill {O[0] - 1} {fy} {O[2] - 1} {O[0] + 1} {O[1] + 1} {O[2] + 1} sand strict")
    floating0 = count("minecraft:sand", {"x1": O[0] - 6, "y1": fy, "z1": O[2] - 8, "x2": O[0] + 36, "y2": fy,
                                         "z2": O[2] + 8})
    give_inventory([GOOD_SHOVEL], [])
    start_player()
    cmd(f"/tp @s {O[0] + 0.5} {O[1] + 2} {O[2] + 0.5} -90 0")
    time.sleep(1)
    set_settings(dict(BASE_SETTINGS, **{"storage-settings.enable-storage": False, "collect-ratio": collect_ratio}))
    run = run_until_done(timeout)
    floating1 = count("minecraft:sand", {"x1": O[0] - 6, "y1": fy, "z1": O[2] - 8, "x2": O[0] + 36, "y2": fy,
                                         "z2": O[2] + 8})
    stone1 = count("minecraft:stone", floor_box())
    extra = {"floatingSandBefore": floating0, "floatingSandAfter": floating1, "floorStone": stone1}
    # floorIntact compares stone only; the stone around the pit must be untouched
    passed = run["minY"] >= fy - 3 - 0.01 and run["outcome"] == "finished" and run["floorIntact"] \
        and run["obstaclesKept"]
    return report("floating", run, extra, passed)


PHASES = {"nostorage": phase_nostorage, "pause": phase_pause, "store": phase_store,
          "expand-inv": phase_expand_inv, "expand-chest": phase_expand_chest, "replenish": phase_replenish,
          "tool-wear": phase_tool_wear, "floating": phase_floating}


def main():
    ap = argparse.ArgumentParser()
    add_kit_path_arg(ap)
    ap.add_argument("--phase", choices=list(PHASES) + ["all"], default="all")
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--collect-ratio", type=float, default=0.3,
                    help="inventory fill ratio that starts COLLECT in the compact arena (default: 0.3)")
    ap.add_argument("--origin", type=int, nargs=3, help="arena origin x y z (default: player x/z, y + 40)")
    ap.add_argument("--out",
                    default=str(LOG_DIR / (Path(__file__).stem + ".log")),
                    help="log file (default: test-mcp-scripts/logs/test-batch-mine.log)")
    args = ap.parse_args()
    c.wait_ready(timeout=60)
    ensure_world()
    if args.origin:
        O[:] = args.origin
    else:
        p = pose()["position"]
        O[:] = [int(p["x"] // 1), int(p["y"] // 1) + 40, int(p["z"] // 1)]
    log("arena origin", O)
    results = []
    try:
        for name, fn in PHASES.items():
            if args.phase in (name, "all"):
                try:
                    results.append(fn(args.timeout, args.collect_ratio))
                except Exception as e:  # noqa: BLE001 - keep running the other phases
                    log("PHASE ERROR", name, repr(e))
                    results.append({"phase": name, "pass": False, "error": repr(e)})
    finally:
        try:
            c.call("slimefunhelper", action="disable", module=MODULE)
            c.call("input")
        except Exception as e:  # noqa: BLE001
            log("cleanup error", e)
        log("SUMMARY", json.dumps([{k: r.get(k) for k in ("phase", "pass", "outcome", "elapsed")} for r in results]))
        Path(args.out).write_text("\n".join(log_lines), encoding="utf-8")


if __name__ == "__main__":
    main()
