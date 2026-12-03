#!/usr/bin/env python3
# Test flow: Run AutoLibrarian (baritone-control + adjustment-control) on an unemployed villager for 3 minutes at
#            5x tick rate and check that every broken lectern - flung in a random direction - is found, picked up,
#            and that the player returns flush against the wall corner to continue refreshing.
#   Setup: Fabric dev client with controller-mcp + JsRunner + baritone-meteor in run/mods, enableExecuteJs=true,
#          a local world with cheats (default save "adjust-test"). The script builds the cell itself at
#          x/z 1100 in the overworld:
#            villager on stone, 2-high stone blocks behind and left/right of it, a stone block above its head;
#            in front of it the lectern spot (magma below) - empty, or with a lectern (--lectern);
#            in front of the lectern a flat stone floor, or (--floor slab) bottom slabs replacing the floor
#            blocks of the two rows in front of the lectern.
#          Player: survival, 2 lecterns in the inventory, starts 2-3 blocks away. AutoLibrarian target
#          enchantment = soul_speed (never sold by librarians) so the module keeps refreshing the whole time.
#   Steps: 1. /tick rate 100 (server and client tick 5x in singleplayer), enable the module.
#          2. Every 0.25 s: give every new dropped lectern a random horizontal Motion (0.15-0.35 b/t), and sample
#             inventory lecterns, the lectern spot, dropped lectern items, villager profession, player position,
#             baritone / adjustment status.
#          3. After the run time restore /tick rate 20 and disable the module.
#   Pass: no lectern is lost; at least one pickup and --min-cycles lectern placements; after each pickup trip
#         the player gets back within 0.1 block (xz) of a wall corner target before the next trip (the module
#         itself does not wait for the alignment before breaking); progress never stalls > 40 s.
# Usage: python test-auto-librarian-refresh.py [--seconds 180] [--floor flat|slab] [--lectern] [--no-fling]
#        CONTROLLER_MCP_URL overrides the endpoint (default http://127.0.0.1:25596/mcp).

from __future__ import annotations

import argparse
import json
import math
import os
import random
import time
import urllib.request

URL = os.environ.get("CONTROLLER_MCP_URL", "http://127.0.0.1:25596/mcp")
SESSION = "sfh-test-auto-librarian"
OX, OZ = 1100, 1100  # villager block column
Y = 151  # villager feet layer (stands on stone at y=150)
SETTING = "slimefunhelper:Survival.AutoLibrarian.settings.survival-mine-utils.auto-librarian."
# Corner targets used by AutoLibrarian.adjustmentGoal for a villager facing +x (east), lectern at (1, Y, 0):
# left = south (+z) side, right = north (-z) side of the lectern, pressed 0.2/0.23 toward the villager wall.
CORNERS = ((1.3, 1.35), (1.27, -0.35))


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

    def set_config(self, values: dict):
        return self.call("config", {"request": "MODIFY_CONFIG", "payload": {SETTING + k: v for k, v in values.items()}})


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
var SurvivalTasks = Java.type('me.matl114.hacks.SurvivalTasks');
var WeakMap = Java.type('me.matl114.hacks.utils.config.WeakEntryPrimitiveMap');
var NBTTypes = Java.type('me.matl114.hacks.utils.config.NBTTypes');
var RegistryKeys = Java.type('net.minecraft.registry.RegistryKeys');
var Identifier = Java.type('net.minecraft.util.Identifier');
var JMap = Java.type('java.util.Map');
var Integer = Java.type('java.lang.Integer');
sfhLib = SurvivalTasks.getAutoLibrarian();
sfhLib.enchantments.set(new WeakMap(RegistryKeys.ENCHANTMENT, NBTTypes.INT_TYPE,
    JMap.of(Identifier.of('minecraft', 'soul_speed'), Integer.valueOf(3))));
var adjField = sfhLib.getClass().getDeclaredField('adjustmentSchedular');
adjField.setAccessible(true);
sfhAdj = adjField.get(sfhLib);
String(sfhLib.enchantments.get().idMap());
"""

STATE_JS = r"""
var BlockPos = Java.type('net.minecraft.util.math.BlockPos');
var Box = Java.type('net.minecraft.util.math.Box');
var Items = Java.type('net.minecraft.item.Items');
var EntityType = Java.type('net.minecraft.entity.EntityType');
var Registries = Java.type('net.minecraft.registry.Registries');
var PathingSchedular = Java.type('me.matl114.hacks.utils.move.PathingSchedular');
var p = mc.player, w = mc.world, inv = p.getInventory();
var lecterns = 0;
for (var i = 0; i < inv.size(); i++) { var s = inv.getStack(i); if (s.isOf(Items.LECTERN)) lecterns += s.getCount(); }
var spot = String(Registries.BLOCK.getId(w.getBlockState(new BlockPos(%d, %d, %d)).getBlock()));
var area = new Box(%d - 10, %d - 6, %d - 10, %d + 10, %d + 6, %d + 10);
var items = [];
var it = w.getEntitiesByType(EntityType.ITEM, area, function (e) { return e.getStack().isOf(Items.LECTERN); }).iterator();
while (it.hasNext()) { var e = it.next(); items.push({uuid: String(e.getUuidAsString()), x: e.getX(), y: e.getY(), z: e.getZ(),
    count: e.getStack().getCount(), ground: e.isOnGround()}); }
var vill = null;
var vt = w.getEntitiesByType(EntityType.VILLAGER, area, function (e) { return true; }).iterator();
if (vt.hasNext()) { var v = vt.next(); var d = v.getVillagerData();
  vill = {x: v.getX(), y: v.getY(), z: v.getZ(), prof: String(d.profession().getKey().get().getValue()), level: d.level()}; }
({x: p.getX(), y: p.getY(), z: p.getZ(), onGround: p.isOnGround(), lecterns: lecterns, spot: spot, items: items,
  villager: vill, pathing: PathingSchedular.isCurrentPathing(), adjust: sfhAdj.status ? String(sfhAdj.status()) : 'n/a',
  screen: mc.currentScreen == null ? null : String(mc.currentScreen.getClass().getSimpleName())});
"""


def build(client: Mcp, floor: str, lectern: bool, base: str):
    c = client.cmd
    c(f"tick rate 20")
    c(f"kill @e[type=villager,x={OX},y={Y},z={OZ},distance=..20]")
    c(f"kill @e[type=item,x={OX},y={Y},z={OZ},distance=..20]")
    c(f"fill {OX - 8} {Y - 4} {OZ - 8} {OX + 9} {Y - 1} {OZ + 8} stone")  # solid ground
    c(f"fill {OX - 8} {Y} {OZ - 8} {OX + 9} {Y + 6} {OZ + 8} air")
    c(f"fill {OX - 1} {Y} {OZ - 1} {OX - 1} {Y + 1} {OZ + 1} stone")  # behind the villager
    c(f"fill {OX} {Y} {OZ - 1} {OX} {Y + 1} {OZ - 1} stone")  # right side (north)
    c(f"fill {OX} {Y} {OZ + 1} {OX} {Y + 1} {OZ + 1} stone")  # left side (south)
    c(f"setblock {OX} {Y + 2} {OZ} stone")  # above the villager's head
    c(f"setblock {OX + 1} {Y - 1} {OZ} {base}")  # work-station-down-block (magma_block / oak_fence)
    if floor == "slab":
        # The floor rows in front of the lectern (x+2) and in front of that (x+3) are bottom slabs: the player
        # standing there is 0.5 block lower than at the lectern sides.
        c(f"fill {OX + 2} {Y - 1} {OZ - 8} {OX + 3} {Y - 1} {OZ + 8} stone_slab[type=bottom]")
    if lectern:
        c(f"setblock {OX + 1} {Y} {OZ} lectern[facing=west]")
    c(f"summon villager {OX + 0.5} {Y} {OZ + 0.5} "
      "{VillagerData:{profession:\"minecraft:none\",level:1,type:\"minecraft:plains\"},PersistenceRequired:1b}")
    c("clear @s")
    c("give @s lectern 2")
    start_y = Y - 0.5 if floor == "slab" else Y
    c(f"tp @s {OX + 3.5} {start_y} {OZ + 2.5} 90 20")


def corner_distance(state):
    return min(math.hypot(state["x"] - (OX + cx), state["z"] - (OZ + cz)) for cx, cz in CORNERS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--world", default="adjust-test")
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--floor", choices=("flat", "slab"), default="flat")
    parser.add_argument("--lectern", action="store_true", help="start with a lectern already in front of the villager")
    parser.add_argument("--no-fling", action="store_true", help="leave dropped lecterns with their vanilla motion")
    parser.add_argument("--base", choices=("magma", "fence"), default="magma",
                        help="block under the lectern; a dropped lectern landing on magma burns (vanilla)")
    parser.add_argument("--min-cycles", type=int, default=3)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    rng = random.Random(args.seed)

    client = Mcp(URL)
    client.init()
    if not client.call("connection", {}).get("inWorld"):
        client.call("local_world", {"action": "join", "name": args.world, "waitMillis": 90000})
    wait_for_player(client)
    client.cmd("effect give @s resistance infinite 4 true")  # no fall deaths while the cell is being built
    for command in ("difficulty peaceful", "gamemode survival", "gamerule doDaylightCycle false", "time set day",
                    f"execute in minecraft:overworld run tp @s {OX + 3.5} {Y + 10} {OZ + 2.5}"):
        client.cmd(command)
    time.sleep(3)
    build(client, args.floor, args.lectern, "magma_block" if args.base == "magma" else "oak_fence")
    time.sleep(2)
    print("target enchantments:", client.js(SETUP_JS))
    client.set_config({"enable": True, "baritone-control": True, "adjustment-control": True, "log": True,
                       "render": True, "auto-lock-trade": False, "auto-removal": False})
    client.cmd("tick rate 100")

    expected_total = 2 + (1 if args.lectern else 0)
    state_js = STATE_JS % (OX + 1, Y, OZ, OX, Y, OZ, OX, Y, OZ)
    flung = set()
    events = []
    placements = 0
    pickups = 0
    flings = 0
    corner_after_return = []  # closest approach to a wall corner between two pickup trips
    window_min = None
    window_trace = []
    window_traces = []
    short_windows = 0

    def close_window(minimum, trace):
        # Windows shorter than 2 s, or where baritone / a new drop kept the adjustment scheduler from steering for at
        # least 1 s (the module starts the next trip without waiting for the alignment), are not counted.
        nonlocal short_windows
        controlled = sum(1 for row in trace if not row[4] and row[7] == 0)
        if len(trace) < 8 or controlled < 4:
            short_windows += 1
            return
        corner_after_return.append(round(minimum, 3))
        window_traces.append((round(minimum, 3), trace))
    window_started_with_return = False
    librarian_episodes = 0
    last_spot = None
    last_prof = None
    last_inv = None
    last_items = {}
    magma_vanish_candidates = 0
    burnt = 0
    last_progress = time.time()
    lost_since = None
    max_stall = 0.0
    failures = []
    began = time.time()
    try:
        while time.time() - began < args.seconds:
            time.sleep(0.25)
            s = client.js(state_js)
            now = time.time() - began
            # fling every new dropped lectern in a random horizontal direction
            if not args.no_fling:
                for item in s["items"]:
                    if item["uuid"] not in flung:
                        flung.add(item["uuid"])
                        angle = rng.uniform(0, 2 * math.pi)
                        speed = rng.uniform(0.15, 0.35)
                        client.cmd(f"data merge entity {item['uuid']} "
                                   f"{{Motion:[{speed * math.cos(angle):.3f}d,0.25d,{speed * math.sin(angle):.3f}d]}}")
                        flings += 1
                        events.append((round(now, 1), "fling", round(math.degrees(angle)), round(speed, 2)))
            prof = s["villager"]["prof"] if s["villager"] else None
            if last_spot is not None and s["spot"] != last_spot:
                distance = corner_distance(s)
                if s["spot"] == "minecraft:lectern":
                    placements += 1
                    events.append((round(now, 1), "placed", round(distance, 3)))
                else:
                    # The module breaks the lectern from its refresh spot: after a pickup trip the player must be
                    # back there, pressed into the wall corner.
                    events.append((round(now, 1), "broken", round(distance, 3)))
                last_progress = time.time()
            if window_min is not None:
                window_min = min(window_min, corner_distance(s))
                window_trace.append((round(now, 1), round(s["x"] - OX, 2), round(s["z"] - OZ, 2), s["adjust"],
                                     "path" if s["pathing"] else "", s["spot"][10:], s["lecterns"], len(s["items"])))
            if last_inv is not None and s["lecterns"] > last_inv:
                # A pickup means a trip is in progress: close the previous return window. A new window opens only
                # when this pickup collected the last dropped lectern (the trip is over, the player walks back).
                if window_min is not None and window_started_with_return:
                    close_window(window_min, window_trace)
                window_trace = []
                window_min = corner_distance(s) if not s["items"] else None
                window_started_with_return = not s["items"]
                pickups += s["lecterns"] - last_inv
                events.append((round(now, 1), "pickup", s["lecterns"]))
                last_progress = time.time()
            if prof != last_prof:
                if prof == "minecraft:librarian":
                    librarian_episodes += 1
                events.append((round(now, 1), "profession", prof))
                last_prof = prof
                last_progress = time.time()
            # Remember lecterns that vanished while lying on the magma base (and did not merge into another item):
            # only those can explain a missing lectern as burnt (vanilla hot floor).
            current_items = {i["uuid"]: i for i in s["items"]}
            for uuid, item in last_items.items():
                if uuid not in current_items and args.base == "magma":
                    on_magma = (math.floor(item["x"]) == OX + 1 and math.floor(item["z"]) == OZ
                                and abs(item["y"] - Y) < 0.6)
                    merged = any(math.dist((o["x"], o["y"], o["z"]), (item["x"], item["y"], item["z"])) < 1.0
                                 for o in current_items.values())
                    if on_magma and not merged:
                        magma_vanish_candidates += item["count"]
            last_items = current_items
            total = s["lecterns"] + (1 if s["spot"] == "minecraft:lectern" else 0) + sum(i["count"] for i in s["items"])
            if total < expected_total:
                lost_since = lost_since or time.time()
                if time.time() - lost_since > 10:
                    deficit = expected_total - total
                    if magma_vanish_candidates >= deficit:
                        burnt += deficit
                        expected_total -= deficit
                        magma_vanish_candidates = 0
                        lost_since = None
                        events.append((round(now, 1), "burnt on magma", deficit))
                    else:
                        failures.append(f"lecterns lost: total {total} < {expected_total} at {now:.0f}s")
                        break
            else:
                lost_since = None
            max_stall = max(max_stall, time.time() - last_progress)
            if time.time() - last_progress > 40:
                failures.append(f"no progress for 40 s at {now:.0f}s: {json.dumps(s)[:400]}")
                break
            if s["villager"] is None and now > 10:
                failures.append("villager missing")
                break
            last_spot, last_inv = s["spot"], s["lecterns"]
    finally:
        if window_min is not None and window_started_with_return:
            close_window(window_min, window_trace)
        client.cmd("tick rate 20")
        client.set_config({"enable": False})
    if placements < args.min_cycles:
        failures.append(f"only {placements} lectern placements (< {args.min_cycles})")
    bad_corners = [d for d in corner_after_return if d > 0.1]
    if bad_corners:
        failures.append(f"after a pickup trip the player never got back within 0.1 of the wall corner: {bad_corners}")
    if pickups == 0:
        failures.append("no lectern was picked up")
    print(json.dumps({"floor": args.floor, "lecternAtStart": args.lectern, "seconds": round(time.time() - began),
                      "placements": placements, "librarianEpisodes": librarian_episodes, "pickups": pickups,
                      "flings": flings, "burntOnMagma": burnt, "lecternsLeft": expected_total, "closestCornerDistanceAfterEachReturn": corner_after_return,
                      "shortWindowsIgnored": short_windows,
                      "maxStallSeconds": round(max_stall, 1), "failures": failures}, ensure_ascii=False, indent=1))
    for event in events[-40:]:
        print(event)
    for distance, trace in sorted(window_traces, key=lambda w: -w[0])[:3]:
        print("worst return window", distance)
        for row in trace[:40]:
            print("   ", row)
    print("PASS" if not failures else "FAIL")
    raise SystemExit(0 if not failures else 1)


if __name__ == "__main__":
    main()
