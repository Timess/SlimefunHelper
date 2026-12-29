#!/usr/bin/env python3
# Test flow: Predict the position of every living entity one tick ahead and match it with the real one.
#   Setup: same client and world as AdjustmentSchedular/test-adjustment-schedular.py (its MCP client is reused).
#          A flat platform with husks chasing the player, who is teleported from side to side.
#   Steps: 1. JS handlers, registered once: PreGameTick predicts with CombatExtra's tracker (client interpolation and
#             Grim's possible positions), PostTick (after CLIENT_TICK_END, before new packets) compares. The entity pre
#             tick handler records what ticks before the player and what moved without having ticked.
#          2. joined:    husks spawned while the player is there.
#          3. respawned: the player is killed and respawns in the same dimension, next to the same husks.
#   Pass:  in both phases entities moved, all client and Grim predictions match, nothing moved without having ticked.
#          beforePlayer (entity ticks that ran before the player's) and ticksBehind (ticks with any) are only reported.
# Usage: python test-entity-interpolation.py [--world NAME] [--reset-moved]     (CONTROLLER_MCP_URL overrides the endpoint)

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
_path = Path(__file__).resolve().parents[1] / "AdjustmentSchedular" / "test-adjustment-schedular.py"
_spec = importlib.util.spec_from_file_location("adjustment", _path)
adj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(adj)

SETUP_JS = r"""
if (typeof sfhLerp === 'undefined') {
  sfhLerp = { active: false };
  sfhLerp.reset = function () {
    sfhLerp.r = { ticks: 0, client: 0, clientOk: 0, grim: 0, grimOk: 0, beforePlayer: 0, ticksBehind: 0,
                  movedUnticked: 0, clientDetails: [], grimDetails: [] };
    sfhLerp.map = {}; sfhLerp.playerTicked = false;
  };
  sfhLerp.reset();
  var CE = Java.type('me.matl114.hacks.modules.combat.CombatExtra');
  var Living = Java.type('net.minecraft.entity.LivingEntity');
  var Bat = Java.type('net.minecraft.entity.passive.BatEntity');
  var Listener = Java.type('me.matl114.events.Listener');
  var on = function (channel, f) {      // a Predicate handler stays registered while it returns true
    channel['registerHandler(java.util.function.Predicate)'](function (e) {
      if (sfhLerp.active && mc.player != null) f(e);
      return true;
    });
  };
  var near = function (a, b) { return Math.abs(a - b) < 1e-4; };
  var samePos = function (e, p) { return near(e.getX(), p[0]) && near(e.getY(), p[1]) && near(e.getZ(), p[2]); };
  var boxOf = function (b) { return b == null ? null : [b.minX, b.minY, b.minZ, b.maxX, b.maxY, b.maxZ]; };
  var sameArr = function (a, b) { for (var i = 0; i < a.length; i++) if (!near(a[i], b[i])) return false; return true; };
  var note = function (list, text) { if (list.length < 5) list.push(text); };

  var PSM = Java.type('me.matl114.hacks.modules.move.PlayerStateManager');
  on(Listener.getPreGameTick(), function () {
    if (sfhLerp.resetMoved) PSM.INSTANCE.lastTickHasMovement = false;
    sfhLerp.map = {}; sfhLerp.playerTicked = false; sfhLerp.behind = false;
    var skip = CE.INSTANCE.maySkipInterpolationTick();
    for (var e of mc.world.getEntities()) {
      // passengers are placed by their vehicle, not by the interpolation
      if (!(e instanceof Living) || e.equals(mc.player) || e.hasVehicle()) continue;
      var t = CE.INSTANCE.getTracker(e);
      var b = t.getVanillaInterpolatedBox(e, 1);
      sfhLerp.map[e.getId()] = { e: e, start: [e.getX(), e.getY(), e.getZ()], ticked: false,
        steps: e.getInterpolator() == null ? -1 : e.getInterpolator().data.step,
        next: [(b.minX + b.maxX) / 2, b.minY, (b.minZ + b.maxZ) / 2], grim: boxOf(t.getPossiblePositions(1, skip)) };
    }
  });
  on(Listener.getEntityPreTickListener(), function (event) {
    var e = event.context();
    if (!e.equals(mc.player)) {
      var p = sfhLerp.map[e.getId()];
      if (p) {
        p.ticked = true;
        if (!sfhLerp.playerTicked) { sfhLerp.r.beforePlayer++; sfhLerp.behind = true; }
      }
      return;
    }
    sfhLerp.playerTicked = true;
    for (var id in sfhLerp.map) {
      var q = sfhLerp.map[id];
      if (!q.ticked && !samePos(q.e, q.start)) { sfhLerp.r.movedUnticked++; note(sfhLerp.r.clientDetails, 'moved without ticking #' + id); }
    }
  });
  on(Listener.getPostTick(), function () {
    var r = sfhLerp.r;
    r.ticks++;
    if (sfhLerp.behind) r.ticksBehind++;
    for (var id in sfhLerp.map) {
      var p = sfhLerp.map[id];
      if (!p.ticked || p.e.isRemoved() || p.e.hasVehicle()) continue;
      // a roosting bat snaps to the ceiling in its own tick
      if (!(p.e instanceof Bat && p.e.isRoosting()) && (!samePos(p.e, p.start) || !sameArr(p.next, p.start))) {     // standing still proves nothing
        r.client++;
        if (samePos(p.e, p.next)) r.clientOk++;
        else note(r.clientDetails, p.e.getType().getUntranslatedName() + ' #' + id + ' lerpSteps ' + p.steps + ' start ' + p.start + ' predicted ' + p.next + ' actual '
                  + [p.e.getX(), p.e.getY(), p.e.getZ()]);
      }
      var g = boxOf(CE.INSTANCE.getTracker(p.e).getPossiblePositions(0, false));
      if (g == null || p.grim == null) continue;
      r.grim++;
      if (sameArr(g, p.grim)) r.grimOk++;
      else note(r.grimDetails, '#' + id + ' predicted ' + p.grim + ' actual ' + g + ' moved='
                + PSM.INSTANCE.lastTickHasMovement);
    }
    sfhLerp.map = {};
  });
}
true;
"""


def measure(client, world, phase, seconds=8):
    client.js("sfhLerp.reset(); sfhLerp.active = true; true;")
    for i in range(seconds // 2):
        world.tp(-6.5 if i % 2 else 6.5, adj.Y0 + 1, 0.5)
        time.sleep(2)
    r = json.loads(client.js("sfhLerp.active = false; JSON.stringify(sfhLerp.r)"))
    ok = 0 < r["client"] == r["clientOk"] and r["grim"] == r["grimOk"] and r["movedUnticked"] == 0
    return {"phase": phase, "ok": ok, **r}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--world", default="adjust-test")
    parser.add_argument("--reset-moved", action="store_true",
                        help="clear PlayerStateManager.lastTickHasMovement every tick from the script")
    args = parser.parse_args()
    client = adj.Mcp(adj.URL)
    client.init()
    adj.prepare(client, args.world)
    client.js(SETUP_JS)
    client.js(f"sfhLerp.resetMoved = {str(args.reset_moved).lower()}; true;")
    world = adj.World(client)
    world.base()
    for command in ("difficulty easy", "effect give @s regeneration infinite 4 true",
                    f"spawnpoint @s {adj.OX} {adj.Y0 + 1} {adj.OZ}"):
        client.cmd(command)
    for i in range(6):
        client.cmd(f"summon husk {adj.OX - 5 + 2 * i} {adj.Y0 + 1} {adj.OZ + 4} "
                   "{Tags:[\"sfhlerp\"],PersistenceRequired:1b}")
    try:
        results = [measure(client, world, "joined")]
        client.cmd("kill @s")
        time.sleep(1.5)
        client.js("if (mc.player.isDead()) { mc.player.requestRespawn(); mc.setScreen(null); } true")
        time.sleep(3)
        client.cmd("effect give @s resistance infinite 4 true")
        results.append(measure(client, world, "respawned"))
    finally:
        client.js("sfhLerp.active = false; true;")
        client.cmd("kill @e[tag=sfhlerp]")
        client.cmd("difficulty peaceful")
    for result in results:
        print(json.dumps(result))
    passed = all(r["ok"] for r in results)
    print("PASS" if passed else "FAIL")
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
