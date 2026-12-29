#!/usr/bin/env python3
# Test flow: Drive a standalone AdjustmentSchedular through terrain cases (step, slab slope, stairs, pit edge,
#            wall detour, narrow gap, cage, ice, low ceiling, blocks lower than a full one sunk into the floor)
#            and check 0.1-block arrival / UNREACHABLE, and that the walk does not stall on the way.
#   Setup: Fabric dev client with controller-mcp + JsRunner in run/mods, enableExecuteJs=true in
#          run/config/controller-mcp.json, a local world with cheats (default save "adjust-test").
#          The script joins the world if needed, moves the player to the overworld test area
#          (x/z 1000, platform at y=150), sets peaceful + fixed daytime.
#   Steps: 1. Register one PreHandleInput handler from JS that ticks a standalone AdjustmentSchedular
#             (the same event AutoFarm/AutoTrade use) while a case is active.
#          2. Per case: clear the area, build the terrain with /fill, teleport, set the target, poll
#             status/position every 0.25 s until the expected status holds for 4 polls or time runs out.
#   Pass: Every case reaches its expected status; ARRIVED cases end within 0.1 block (xz) of the target.
#         Cases with a stall limit also fail when the player gets no closer to the target for more ticks than that
#         (stallTicks, counted every tick while still more than 0.5 block away).
#         maxPlanMicros reports the slowest LocalPathPlanner search seen in the case (0 = straight walk).
# Usage: python test-adjustment-schedular.py [--world NAME] [--freecam] [case ...]
#        --freecam runs the cases with the Freecam module on (module inputs must still move the player) and adds the
#        check that held movement keys move only the camera, not the player.
#        CONTROLLER_MCP_URL overrides the endpoint (default http://127.0.0.1:25596/mcp; read the real port
#        from "MCP server ready at ..." in the runClient log).

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request

URL = os.environ.get("CONTROLLER_MCP_URL", "http://127.0.0.1:25596/mcp")
SESSION = "sfh-test-adjustment-schedular-2"
OX, OZ = 1000, 1000  # world origin of the test area
Y0 = 150  # platform block layer; the player stands at y = 151


# ---------------------------------------------------------------- minimal controller-mcp client
class Mcp:
    def __init__(self, url: str):
        self.url = url
        self.session_id = None
        self.next_id = 0

    def _post(self, payload):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        request = urllib.request.Request(self.url, json.dumps(payload).encode(), headers)
        with urllib.request.urlopen(request, timeout=180) as response:
            self.session_id = response.headers.get("Mcp-Session-Id") or self.session_id
            body = response.read().decode()
        return json.loads(body) if body.strip() else None

    def _rpc(self, method, params=None):
        self.next_id += 1
        return self._post({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})

    def init(self):
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "sfh-test", "version": "1"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, tool, args):
        response = self._rpc("tools/call", {"name": tool, "arguments": args})
        if "error" in response:
            raise RuntimeError(f"{tool}: {response['error']}")
        texts = [c["text"] for c in response["result"].get("content", []) if c.get("type") == "text"]
        values = []
        for text in texts:
            try:
                values.append(json.loads(text))
            except ValueError:
                values.append(text)
        return values[0] if len(values) == 1 else values

    def cmd(self, command):
        return self.call("chat", {"text": "/" + command.lstrip("/"), "waitMillis": 100})

    def js(self, code, timeout=30000):
        result = self.call("execute_js", {"code": code, "session": SESSION, "timeoutMillis": timeout})
        if not isinstance(result, dict) or not result.get("ok"):
            raise RuntimeError(f"execute_js failed: {result}")
        return result.get("value")


def wait_for_player(client, seconds=120):
    """Block until the world is loaded and the client player exists."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if client.call("execute_js", {"code": "mc.player != null && mc.world != null"}).get("value"):
                # A player killed by an earlier run (e.g. a fall) sits on the death screen: respawn first.
                client.call("execute_js", {"code": "if (mc.player.isDead()) { mc.player.requestRespawn(); "
                                                   "mc.setScreen(null); } true"})
                time.sleep(1)
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError("player did not join the world in time")


# ---------------------------------------------------------------- JS snippets
SETUP_JS = r"""
if (typeof sfhAdj === 'undefined') {
  var AS = Java.type('me.matl114.hacks.utils.move.AdjustmentSchedular');
  sfhAdj = { sched: new AS(), target: null, active: false, maxNanos: 0, lastNanos: -1,
             best: Infinity, stall: 0, maxStall: 0 };
  sfhAdj.sched.adjustRange(6).availableRange(0.05).center(function () { return sfhAdj.target; });
  var field = sfhAdj.sched.getClass().getDeclaredField('planner');
  field.setAccessible(true);
  sfhAdj.planner = field.get(sfhAdj.sched);
}
if (!sfhAdj.registered) {
  var Listener = Java.type('me.matl114.events.Listener');
  // A Predicate handler stays registered while it returns true; keep it for the whole session.
  Listener.getPreHandleInputEvents()['registerHandler(java.util.function.Predicate)'](function (e) {
    if (!sfhAdj.active || mc.player == null) { return true; }
    sfhAdj.sched.tickAdjustment(mc.player);
    var n = sfhAdj.planner.lastPlanNanos();
    if (n != sfhAdj.lastNanos) {          // only count searches that ran during this case
      sfhAdj.lastNanos = n;
      if (n > sfhAdj.maxNanos) sfhAdj.maxNanos = n;
    }
    // Ticks in a row without getting closer. The best distance is compared, not the movement: a player hovering
    // around a waypoint moves all the time. The last 0.5 block is left out, fine alignment is slow by design.
    var dist = Math.hypot(mc.player.getX() - sfhAdj.target.x, mc.player.getZ() - sfhAdj.target.z);
    if (dist < sfhAdj.best - 0.05) {
      sfhAdj.best = dist;
      sfhAdj.stall = 0;
    } else if (dist > 0.5) {
      sfhAdj.stall++;
      if (sfhAdj.stall > sfhAdj.maxStall) sfhAdj.maxStall = sfhAdj.stall;
    }
    return true;
  });
  sfhAdj.registered = true;
}
true;
"""

START_JS = r"""
var Vec3d = Java.type('net.minecraft.util.math.Vec3d');
sfhAdj.sched.reset();
sfhAdj.maxNanos = 0;
sfhAdj.best = Infinity;
sfhAdj.stall = 0;
sfhAdj.maxStall = 0;
sfhAdj.lastNanos = sfhAdj.planner.lastPlanNanos();
sfhAdj.target = new Vec3d(%f, %f, %f);
sfhAdj.active = true;
true;
"""

STOP_JS = "if (typeof sfhAdj !== 'undefined') { sfhAdj.active = false; sfhAdj.target = null; } true;"

STATE_JS = r"""
var p = mc.player; var t = sfhAdj.target;
({x: p.getX(), y: p.getY(), z: p.getZ(), status: String(sfhAdj.sched.status()), maxNanos: sfhAdj.maxNanos,
  maxStall: sfhAdj.maxStall,
  dx: t == null ? null : p.getX() - t.x, dz: t == null ? null : p.getZ() - t.z,
  dy: t == null ? null : p.getY() - t.y});
"""


FREECAM_JS = "Java.type('me.matl114.hacks.RenderTasks').getFreecam().enable.set(%s); true;"

FREECAM_POS_JS = r"""
var c = mc.getCameraEntity(); var p = mc.player;
({detached: c != p, cx: c.getX(), cz: c.getZ(), px: p.getX(), py: p.getY(), pz: p.getZ()});
"""


# ---------------------------------------------------------------- terrain helpers
class World:
    def __init__(self, client: Mcp):
        self.client = client

    def fill(self, x1, y1, z1, x2, y2, z2, block):
        self.client.cmd(f"fill {OX + x1} {y1} {OZ + z1} {OX + x2} {y2} {OZ + z2} {block}")

    def base(self, floor="stone"):
        self.fill(-8, Y0 - 4, -8, 8, Y0 + 8, 8, "air")
        self.fill(-8, Y0, -8, 8, Y0, 8, floor)

    def solid_ground_with_pit(self):
        self.fill(-8, Y0 - 3, -8, 8, Y0, 8, "stone")  # pit dug into solid ground (no overhang)
        self.fill(1, Y0 - 1, -1, 2, Y0, 1, "air")

    def tp(self, x, y, z):
        self.client.cmd(f"tp @s {OX + x} {y} {OZ + z} 0 0")


# Each case: name -> (builder(world), start (x, y, z), target (x, y, z), expected status, seconds, floor, check, max_stall)
# check(state) -> bool replaces the default pass rule (expected status, ARRIVED within 0.1 xz) when given; state has
# x, y, z relative to the test origin. max_stall: most ticks in a row without getting closer, None = not checked.
CASES = {}


def case(name, start, target, expect="ARRIVED", seconds=10, floor="stone", check=None, max_stall=None):
    def decorator(builder):
        CASES[name] = (builder, start, target, expect, seconds, floor, check, max_stall)
        return builder

    return decorator


@case("flat", (0.5, 151, 0.5), (2.3, 151, 1.7))
def _flat(w):
    pass


@case("step_up", (0.5, 151, 0.5), (2.4, 152, 0.6))
def _step_up(w):
    w.fill(2, 151, -8, 8, 151, 8, "stone")


@case("slab_slope", (0.5, 151, 0.5), (3.5, 152.5, 0.5))
def _slab_slope(w):
    w.fill(1, 151, -8, 1, 151, 8, "stone_slab[type=bottom]")
    w.fill(2, 151, -8, 8, 151, 8, "stone")
    w.fill(3, 152, -8, 8, 152, 8, "stone_slab[type=bottom]")


@case("two_steps", (0.5, 151, 0.5), (2.5, 153, 0.5))
def _two_steps(w):
    w.fill(1, 151, -8, 8, 151, 8, "stone")
    w.fill(2, 152, -8, 8, 152, 8, "stone")


@case("pit_edge", (1.05, 151, 0.5), (1.38, 149, 0.5))
def _pit_edge(w):
    # Player hangs over the pit edge, target only ~0.3 block away horizontally but 2 blocks down.
    w.solid_ground_with_pit()


@case("pit_edge_tight", (1.02, 151, 0.5), (1.31, 149, 0.5))
def _pit_edge_tight(w):
    # Target 0.01 block from the pit wall: the body must end flush against it.
    w.solid_ground_with_pit()


@case("pit_far", (-1.5, 151, 0.5), (1.6, 149, 0.4))
def _pit_far(w):
    w.solid_ground_with_pit()


@case("wall_detour", (0.5, 151, 0.5), (2.5, 151, 0.5))
def _wall_detour(w):
    w.fill(1, 151, -1, 1, 152, 1, "stone")


@case("narrow_gap", (0.5, 151, -1.5), (2.5, 151, 2.5))
def _narrow_gap(w):
    w.fill(1, 151, -8, 1, 152, 8, "stone")
    w.fill(1, 151, 0, 1, 152, 0, "air")


@case("wall_hug", (0.5, 151, 0.5), (4.5, 151, 0.27))
def _wall_hug(w):
    # Target 0.27 from a wall face: the box can only reach 0.30, the walk slides along the wall (direct, no A*).
    w.fill(-8, 151, -1, 8, 152, -1, "stone")


@case("target_by_wall", (0.5, 151, 0.5), (2.72, 151, 0.5))
def _target_by_wall(w):
    # Target 0.28 from the wall: closer than the half box width; the player stops flush against the wall.
    w.fill(3, 151, -8, 3, 152, 8, "stone")


@case("caged", (0.5, 151, 0.5), (4.5, 151, 0.5), expect="UNREACHABLE", seconds=4)
def _caged(w):
    w.fill(3, 151, -1, 5, 153, 1, "glass")
    w.fill(4, 151, 0, 4, 152, 0, "air")


@case("ice_brake", (-2.5, 151, 0.5), (1.3, 151, 0.7), floor="packed_ice")
def _ice_brake(w):
    pass


@case("jump_with_ceiling_block", (0.5, 151, 0.5), (2.5, 152, 0.5))
def _jump_with_ceiling_block(w):
    w.fill(2, 151, -8, 8, 151, 8, "stone")
    w.fill(0, 153, -8, 0, 153, 8, "stone")  # no headroom to jump from x=0: must step forward first


STEP_BLOCK_FACE_X = 1.0  # side face of the 1-high block row (x = 0) the player starts on


def _down_and_flush(state):
    # Down on the lower floor (feet at y = 151) and flush against the block side: box minX = x - 0.3 at the face.
    return abs(state["y"] - 151) < 0.05 and abs((state["x"] - 0.3) - STEP_BLOCK_FACE_X) < 0.02


def _step_block(w):
    w.fill(0, 151, -8, 0, 151, 8, "stone")  # 1-high block row the player stands on (top at y = 152)


@case("step_down_side", (0.5, 152, 0.5), (1.2, 151, 0.5), seconds=8, check=_down_and_flush)
def _step_down_side(w):
    # Drop lying on the lower floor 0.2 from the block's side (< 0.3, the half box width): the player must step down
    # from the block and end flush against its side; steering at the drop's x/z alone keeps the body on the block.
    _step_block(w)


@case("drop_behind_chest", (2.3, 152, 0.5), (0.6, 151, 0.02), seconds=10)
def _drop_behind_chest(w):
    # InfMiner food supply hang (2026-11-30): the player stands on a 1-high ledge (x >= 2), a placed ender chest
    # (0.875 high) sits on the lower floor at x = 1 between the ledge and the shulker-box drop lying at x 0.6 on the
    # lower floor. The player has to go over or around the chest and down to the drop.
    w.fill(2, 151, -8, 8, 151, 8, "stone")
    w.fill(1, 151, 0, 1, 151, 0, "ender_chest")


@case("step_down_edge_start",(1.25, 152, 0.5), (1.2, 151, 0.5), seconds=8, check=_down_and_flush)
def _step_down_edge_start(w):
    # Same, but the player already stands on the edge with its centre over the drop's column (body still on the block).
    _step_block(w)


# Blocks lower than a full one sunk into the floor (layer Y0): the player stands on them at y = 150.875 (ender chest),
# so its block position is the block itself (y = 150), while LocalPathPlanner puts the standing node of any floor
# higher than half a block on top of it (y = 151). AdjustmentSchedular has to use the planner's cell; with the block
# position a step onto such a block only ended by its 30 tick timeout, and a target on it never counted as reached.
# Normal walking gets 0.05 block closer every 1-2 ticks; the limit leaves room for starting and for the small step.
STALL_LIMIT = 12


@case("floor_cross_control", (0.5, 151, 0.5), (4.5, 151, 0.5), max_stall=STALL_LIMIT)
def _floor_cross_control(w):
    # Same walk on plain stone: must pass, otherwise the stall limit is wrong and not the scheduler.
    pass


@case("sunken_chest_cross", (0.5, 151, 0.5), (4.5, 151, 0.5), max_stall=STALL_LIMIT)
def _sunken_chest_cross(w):
    # A whole row, so that there is no way around it.
    w.fill(2, Y0, -8, 2, Y0, 8, "ender_chest")


@case("sunken_chest_single", (0.5, 151, 0.5), (4.5, 151, 0.5), max_stall=STALL_LIMIT)
def _sunken_chest_single(w):
    # The reported situation: one ender chest in the floor, on the straight line to the target.
    w.fill(2, Y0, 0, 2, Y0, 0, "ender_chest")


@case("sunken_chest_row", (0.5, 151, 0.5), (5.5, 151, 0.5), max_stall=STALL_LIMIT)
def _sunken_chest_row(w):
    # Three in a row: walking from one to the next, with the 1/8 block gap between them.
    w.fill(2, Y0, -8, 4, Y0, 8, "ender_chest")


@case("sunken_chest_leave", (2.5, 150.875, 0.5), (4.5, 151, 0.5), max_stall=STALL_LIMIT)
def _sunken_chest_leave(w):
    # Starts on the chest: only the step up out of it.
    w.fill(2, Y0, -8, 2, Y0, 8, "ender_chest")


@case("sunken_chest_stop", (0.5, 151, 0.5), (2.5, 150.875, 0.5), seconds=6)
def _sunken_chest_stop(w):
    # Target on the chest, given as its real surface: has to end as ARRIVED instead of staying MOVING.
    w.fill(2, Y0, -8, 2, Y0, 8, "ender_chest")


@case("sunken_chest_stop_block_pos", (0.5, 151, 0.5), (2.5, 151, 0.5), seconds=6)
def _sunken_chest_stop_block_pos(w):
    # Same, given as the bottom centre of the block above, like most callers do.
    w.fill(2, Y0, -8, 2, Y0, 8, "ender_chest")


@case("sunken_dirt_path_cross", (0.5, 151, 0.5), (4.5, 151, 0.5), max_stall=STALL_LIMIT)
def _sunken_dirt_path_cross(w):
    # 0.9375 high and full width: shows whether the height alone is enough, without the chest's narrower shape.
    w.fill(2, Y0, -8, 2, Y0, 8, "dirt_path")


@case("sunken_enchanting_table_cross", (0.5, 151, 0.5), (4.5, 151, 0.5), max_stall=STALL_LIMIT)
def _sunken_enchanting_table_cross(w):
    # 0.75 high and full width.
    w.fill(2, Y0, -8, 2, Y0, 8, "enchanting_table")


@case("raised_slab_stop", (0.5, 151, 0.5), (2.5, 151.5, 0.5), seconds=6)
def _raised_slab_stop(w):
    # Exactly half a block high: here the standing node is the slab's own cell (y = 151), not the one above.
    w.fill(2, 151, -8, 2, 151, 8, "stone_slab[type=bottom]")


# ---------------------------------------------------------------- runner
def prepare(client: Mcp, world_name: str):
    connection = client.call("connection", {})
    if not connection.get("inWorld"):
        client.call("local_world", {"action": "join", "name": world_name, "waitMillis": 90000})
    wait_for_player(client)
    client.cmd("effect give @s resistance infinite 4 true")  # no fall deaths
    for command in ("difficulty peaceful", "gamemode survival", "gamerule doDaylightCycle false", "time set day",
                    f"execute in minecraft:overworld run tp @s {OX + 0.5} {Y0 + 1} {OZ + 0.5}"):
        client.cmd(command)
    time.sleep(3)
    client.js(SETUP_JS)


def run_freecam_keys(client: Mcp, world: World):
    """Hold W (and jump) in freecam without a scheduler target: the camera moves, the player stays."""
    client.js(STOP_JS)
    world.base()
    world.tp(0.5, 151, 0.5)
    time.sleep(1.0)
    client.js(FREECAM_JS % "true")
    time.sleep(0.5)
    before = client.js(FREECAM_POS_JS)
    client.call("input", {"forward": True, "jump": True, "durationMillis": 1000})
    time.sleep(1.5)
    after = client.js(FREECAM_POS_JS)
    client.js(FREECAM_JS % "false")
    body = max(abs(after[k] - before[k]) for k in ("px", "py", "pz"))
    camera = max(abs(after[k] - before[k]) for k in ("cx", "cz"))
    return {"case": "freecam_keys", "ok": before["detached"] and body < 0.01 and camera > 1,
            "playerMoved": round(body, 3), "cameraMoved": round(camera, 3)}


def run_case(client: Mcp, world: World, name: str, freecam: bool = False):
    builder, start, target, expect, seconds, floor, check, max_stall = CASES[name]
    client.js(STOP_JS)
    world.base(floor)
    builder(world)
    world.tp(*start)
    time.sleep(1.0)
    if freecam:
        client.js(FREECAM_JS % "true")
        time.sleep(0.3)
        if not client.js(FREECAM_POS_JS)["detached"]:
            raise RuntimeError("Freecam did not take over the camera")
    client.js(START_JS % (OX + target[0], target[1], OZ + target[2]))
    began = time.time()
    state = None
    trace = []
    settled = 0
    while time.time() - began < seconds:
        time.sleep(0.25)
        state = client.js(STATE_JS)
        trace.append((round(state["x"] - OX, 2), round(state["y"], 2), round(state["z"] - OZ, 2), state["status"]))
        if check is not None:
            relative = {"x": state["x"] - OX, "y": state["y"], "z": state["z"] - OZ}
            settled = settled + 1 if check(relative) else 0
        else:
            settled = settled + 1 if state["status"] == expect else 0
        if settled >= 4:
            break
    client.js(STOP_JS)
    if freecam:
        client.js(FREECAM_JS % "false")
    error = max(abs(state["dx"]), abs(state["dz"])) if state and state.get("dx") is not None else None
    if check is not None:
        ok = bool(state and check({"x": state["x"] - OX, "y": state["y"], "z": state["z"] - OZ}))
    else:
        ok = bool(state and state["status"] == expect and (expect != "ARRIVED" or (error is not None and error < 0.1)))
    stall = state and state["maxStall"]
    if max_stall is not None:
        ok = ok and stall <= max_stall
    return {"case": name, "ok": ok, "stallTicks": stall, "maxStall": max_stall, "status": state and state["status"],
            "xzErr": None if error is None else round(error, 3), "dy": state and round(state["dy"], 3),
            "maxPlanMicros": state and round(state["maxNanos"] / 1000, 1),
            "secs": round(time.time() - began, 1), "trace": trace[::4]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--world", default="adjust-test", help="local save to join when not in a world")
    parser.add_argument("--available-range", type=float, default=0.05,
                        help="AdjustmentSchedular availableRange setter value (default: 0.05)")
    parser.add_argument("--freecam", action="store_true", help="run the cases with Freecam on")
    parser.add_argument("cases", nargs="*", help=f"cases to run (default all): {', '.join(CASES)}")
    args = parser.parse_args()
    unknown = [n for n in args.cases if n not in CASES]
    if unknown:
        parser.error(f"unknown case(s): {', '.join(unknown)}")

    client = Mcp(URL)
    client.init()
    prepare(client, args.world)
    client.js(f"sfhAdj.sched.availableRange({args.available_range}); true;")
    world = World(client)
    results = [run_case(client, world, name, args.freecam) for name in (args.cases or list(CASES))]
    if args.freecam:
        results.append(run_freecam_keys(client, world))
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    passed = sum(r["ok"] for r in results)
    print("PASS" if passed == len(results) else "FAIL", passed, "/", len(results))
    raise SystemExit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
