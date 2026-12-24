#!/usr/bin/env python3
# Test flow: In-game random test of RotationManager's new constraint solver (RotationSolver + BoxRotationConstraint).
#            The solver depends on the real player (position, eye heights from InteractExtra incl. grimExpandEyeHeight,
#            reach attribute), so it runs inside the client through execute_js instead of a unit test.
#   Setup: Fabric dev client with controller-mcp + JsRunner in run/mods, enableExecuteJs=true in
#          run/config/controller-mcp.json, a local world (default save "新的世界"). The script joins the world if needed.
#          No blocks are placed: requests only raycast against block boxes, so the world content does not matter.
#   Steps: 1. For each eye mode (grimExpandEyeHeight off / on) and each mode (NONE, PITCH, YAW, BOTH), run batches of
#             cases in one execute_js call on the client thread:
#             a. random original angle (p0, y0) set on the player (yaw may be several laps away from 0);
#             b. target angle: NONE = (p0, y0); PITCH = (random, y0); YAW = (p0, random); BOTH = (random, random);
#             c. collect the integer blocks whose box the target ray hits within 4.5 blocks from any candidate eye,
#                pick 1-3 of them at random, wrap each in RotationManager.ofBlock(...);
#             d. call RotationManager.combineRotations(requests, player pos, player, accepted) (private, via reflection)
#                and RotationSolver.solve(...) on the same constraints; the stage is read from which components it set.
#          2. Edge modes (EDGE_YAW, EDGE_PITCH, EDGE_BOTH), same loop: random original and target angle; pick ONE block
#             that the target ray hits within the real reach R (InteractExtra block reach) but not within R - 0.5, i.e.
#             the hit is at the edge of the reach; submit RotationManager.ofBlock(block) together with an angle
#             constraint RotationManager.ofDirection(...) locking the target yaw (EDGE_YAW), the target pitch
#             (EDGE_PITCH) or both (EDGE_BOTH), in random order. The target angle satisfies both, so a solution exists.
#          3. AROUND mode: every block position in InteractExtra.getCurrentInteractBlocksAround(feet) (all blocks within
#             the interaction range around the player), each from --around-angles random original angles; submit a single
#             RotationManager.ofBlock(position) request.
#          3b. Angle modes (ANGLE_YAW, ANGLE_PITCH, ANGLE_BOTH): like the edge modes, but the ONE block is any block the
#             target ray hits within 4.5 (not only at the reach edge).
#          4a. SINGLE (once): only angle constraints or none: ofDirection(pitch only / yaw only / both), ofDirection(EMPTY),
#             RotationManager.EMPTY, two empty constraints, no request; 200 random cases (20% with target = original).
#          4. CHAIN (once): request 1 locks yaw = 90, request 2 is an empty angle constraint, from several start angles;
#             expects Rotation(pitch = null, yaw = 90) with both accepted (request 1's result passes request 2 directly).
#          5. Restore the player's angle and the grimExpandEyeHeight setting.
#   Pass: every request accepted; every request's canUseRotation holds for the result; NONE keeps (p0, y0) exactly;
#         PITCH keeps y0 exactly; YAW keeps p0 exactly, except when the solver legitimately took the "yaw fixed" stage
#         first (then y0 is kept instead; counted as fixedYawInYawMode).
#         edge modes: both requests accepted and both canUseRotation hold (block hit within reach, angle constraint met).
#         edge / angle modes also: both components present (a block requires both; when an eye is inside the block
#         only the locked components are present), and the locked components equal the target (yaw compared wrapped).
#         SINGLE: pitch only -> (pitch, null); yaw only -> (null, yaw); both -> (pitch, yaw); no constraint -> EMPTY.
#         AROUND: the interactable list is not empty, and for every position and angle the request is accepted and its
#         canUseRotation holds.
#         Fail: any rejected request, missed raycast, or changed angle as above.
#         The script aborts if the connected client's run directory is not this worktree's run/ (another client on the port).
# Usage: python test-rotation-solver.py --kit-path .claude/skills/minecraft-client-testing/tools [--cases N] [--seed S]
#        (set CONTROLLER_MCP_URL when this client's controller-mcp listens on a non-default port)

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--kit-path", default=os.environ.get("SLIME_MCP_KIT_PATH"), help="path to the kit tools directory")
ap.add_argument("--world", default="新的世界")
ap.add_argument("--cases", type=int, default=600, help="cases per (eye mode, mode)")
ap.add_argument("--batch", type=int, default=150)
ap.add_argument("--seed", type=int, default=20261220)
ap.add_argument("--around-angles", type=int, default=5, help="random original angles per interactable position")
args = ap.parse_args()
if not args.kit_path:
    ap.error("--kit-path or SLIME_MCP_KIT_PATH is required")
kit_dir = Path(args.kit_path)
if not kit_dir.is_absolute() and not kit_dir.exists():
    for parent in Path(__file__).resolve().parents:
        candidate = parent / kit_dir
        if candidate.exists():
            kit_dir = candidate
            break
sys.path.insert(0, str(kit_dir))
from mcp_client import McpClient  # noqa: E402

SESSION = "sfh-test-rotation-solver"
MODES = ("NONE", "PITCH", "YAW", "BOTH", "EDGE_YAW", "EDGE_PITCH", "EDGE_BOTH", "ANGLE_YAW", "ANGLE_PITCH", "ANGLE_BOTH")

SETUP_JS = r"""
var RM = Java.type('me.matl114.hacks.modules.move.RotationManager');
var IE = Java.type('me.matl114.hacks.modules.interact.InteractExtra');
var RS = Java.type('me.matl114.hacks.utils.move.RotationSolver');
var BRC = Java.type('me.matl114.hacks.utils.move.BoxRotationConstraint');
var BlockPos = Java.type('net.minecraft.util.math.BlockPos');
var Box = Java.type('net.minecraft.util.math.Box');
var ArrayList = Java.type('java.util.ArrayList');
var JList = Java.type('java.util.List');
var Vec3d = Java.type('net.minecraft.util.math.Vec3d');
var CPE = Java.type('net.minecraft.client.network.ClientPlayerEntity');
var System = Java.type('java.lang.System');
var combine = RM.class.getDeclaredMethod('combineRotations', JList.class, Vec3d.class, CPE.class, JList.class);
combine.setAccessible(true);
var runDir = String(mc.runDirectory.getAbsolutePath());
sfhRot = {
  saved: {pitch: mc.player.getPitch(), yaw: mc.player.getYaw(), grim: IE.INSTANCE.grimExpandEyeHeight.get()},
  combine: combine
};
runDir;
"""

# One batch: %(mode)s, %(seed)d, %(count)d substituted from Python.
BATCH_JS = r"""
(function () {
  var mode = '%(mode)s';
  var seed = %(seed)d >>> 0;
  function rand() {  // mulberry32
    seed = (seed + 0x6D2B79F5) >>> 0;
    var t = seed;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }
  var RM = Java.type('me.matl114.hacks.modules.move.RotationManager');
  var IE = Java.type('me.matl114.hacks.modules.interact.InteractExtra');
  var RS = Java.type('me.matl114.hacks.utils.move.RotationSolver');
  var RotationT = Java.type('me.matl114.hacks.utils.move.Rotation');
  var edge = mode.indexOf('EDGE_') === 0;
  // 单个角度约束 + 单个 block：EDGE_*（block 在射程边缘）与 ANGLE_*（射程内任意命中的 block）
  var angle = edge || mode.indexOf('ANGLE_') === 0;
  var lockPitch = angle && mode.indexOf('_YAW') < 0;
  var lockYaw = angle && mode.indexOf('_PITCH') < 0;
  var MathHelper = Java.type('net.minecraft.util.math.MathHelper');
  var BRC = Java.type('me.matl114.hacks.utils.move.BoxRotationConstraint');
  var BlockPos = Java.type('net.minecraft.util.math.BlockPos');
  var Box = Java.type('net.minecraft.util.math.Box');
  var ArrayList = Java.type('java.util.ArrayList');
  var System = Java.type('java.lang.System');
  var player = mc.player;
  var pos = player.getPos();
  var eyes = new ArrayList();
  IE.INSTANCE.getPotentialEyeHeights(pos).forEach(function (e) { eyes.add(e); });
  var out = {tested: 0, skipped: 0, failures: [], fixedYawInYawMode: 0, stages: {}, maxMillis: 0, totalMillis: 0,
             eyes: eyes.size(), reach: IE.INSTANCE.getBlockReachDistance()};
  var first = eyes.get(0);
  for (var c = 0; c < %(count)d; c++) {
    var p0 = Math.fround(rand() * 180 - 90);
    var y0 = Math.fround(rand() * 2000 - 1000);
    var tp = (mode === 'PITCH' || mode === 'BOTH' || angle) ? Math.fround(rand() * 180 - 90) : p0;
    var ty = (mode === 'YAW' || mode === 'BOTH' || angle) ? Math.fround(y0 + rand() * 360 - 180) : y0;
    // normal modes: blocks hit by the target ray within 4.5 from any candidate eye;
    // edge modes: blocks hit within the real reach R but not within R - 0.5
    var hit = [];
    var bx = Math.floor(first.x), by = Math.floor(first.y), bz = Math.floor(first.z);
    for (var x = bx - 7; x <= bx + 7; x++) for (var y = by - 8; y <= by + 7; y++) for (var z = bz - 7; z <= bz + 7; z++) {
      var box = new Box(x, y, z, x + 1, y + 1, z + 1);
      if (edge) {
        if (new BRC(box, eyes, out.reach, null).hits(tp, ty) && !new BRC(box, eyes, out.reach - 0.5, null).hits(tp, ty))
          hit.push([x, y, z]);
      } else if (new BRC(box, eyes, 4.5, null).hits(tp, ty)) {
        hit.push([x, y, z]);
      }
    }
    if (hit.length === 0) { out.skipped++; continue; }
    for (var i = hit.length - 1; i > 0; i--) { var j = Math.floor(rand() * (i + 1)); var t = hit[i]; hit[i] = hit[j]; hit[j] = t; }
    var n = angle ? 1 : 1 + Math.floor(rand() * Math.min(3, hit.length));
    var requests = new ArrayList();
    var picked = [];
    for (var k = 0; k < n; k++) {
      (function (b) {
        var bp = new BlockPos(b[0], b[1], b[2]);
        requests.add(RM.ofBlock(function () { return bp; }));
        picked.push(b);
      })(hit[k]);
    }
    if (angle) {
      // Rotation 的构造参数是 Float，JS 数字在这里转换为 Float（Optional.of 会收到 Double）
      var direction = RM.ofDirection(new RotationT(lockPitch ? tp : null, lockYaw ? ty : null));
      if (rand() < 0.5) requests.add(direction); else requests.add(0, direction);
    }
    player.setPitch(p0);
    player.setYaw(y0);
    out.tested++;
    var accepted = new ArrayList();
    var start = System.nanoTime();
    var r = sfhRot.combine.invoke(null, requests, pos, player, accepted);
    var millis = (System.nanoTime() - start) / 1e6;
    out.maxMillis = Math.max(out.maxMillis, millis);
    out.totalMillis += millis;
    var constraints = new ArrayList();
    for (var k2 = 0; k2 < requests.size(); k2++) constraints.add(requests.get(k2).constraint(pos, player));
    var solved = RS.solve(constraints, p0, y0);
    // solve 返回的 Rotation 中，与原角度相同的分量为 null，据此还原求解所走的步骤
    var stage = solved == null ? 'NULL'
        : solved.hasPitch() ? (solved.hasYaw() ? 'FREE' : 'FIXED_YAW')
        : (solved.hasYaw() ? 'FIXED_PITCH' : 'CURRENT');
    out.stages[stage] = (out.stages[stage] || 0) + 1;
    var rp = r.hasPitch() ? r.getPitch() : p0;
    var ry = r.hasYaw() ? r.getYaw() : y0;
    var ctx = 'case ' + c + ' eye=' + first + ' p0=' + p0 + ' y0=' + y0 + ' target=(' + tp + ',' + ty + ') blocks='
        + JSON.stringify(picked) + ' result=(' + rp + ',' + ry + ') stage=' + stage + ' requests=' + requests;
    var fail = null;
    if (accepted.size() !== requests.size()) fail = 'accepted ' + accepted.size() + '/' + requests.size();
    for (var q = 0; q < requests.size() && fail == null; q++) {
      if (!requests.get(q).canUseRotation(pos, player, r)) fail = 'request ' + q + ' misses';
    }
    if (fail == null && mode === 'NONE' && (rp !== p0 || ry !== y0)) fail = 'moved';
    if (fail == null && mode === 'PITCH' && ry !== y0) fail = 'yaw changed';
    if (fail == null && mode === 'YAW' && rp !== p0) {
      if (ry === y0) out.fixedYawInYawMode++; else fail = 'pitch changed';
    }
    // 角度约束 + block：block 约束要求两个分量都显式给出（眼睛在 block 内时任意方向都命中，block 不约束任何分量，
    // 只有角度约束锁定的分量显式给出）；锁定的分量等于目标值（yaw 按 wrap 比较）
    if (fail == null && angle) {
      var inside = false;
      for (var e = 0; e < eyes.size(); e++) {
        var b0 = picked[0];
        if (new Box(b0[0], b0[1], b0[2], b0[0] + 1, b0[1] + 1, b0[2] + 1).contains(eyes.get(e))) inside = true;
      }
      if (r.hasPitch() !== (lockPitch || !inside) || r.hasYaw() !== (lockYaw || !inside))
        fail = 'component presence (inside=' + inside + ')';
      else if (lockPitch && Math.abs(r.getPitch() - tp) > 1e-3) fail = 'pitch != target';
      else if (lockYaw && Math.abs(MathHelper.wrapDegrees(r.getYaw() - ty)) > 1e-3) fail = 'yaw != target';
    }
    if (fail != null) out.failures.push(fail + ': ' + ctx);
  }
  player.setPitch(sfhRot.saved.pitch);
  player.setYaw(sfhRot.saved.yaw);
  return out;
})();
"""

# AROUND: every interactable position around the player, %(angles)d random original angles each, seed %(seed)d.
AROUND_JS = r"""
(function () {
  var seed = %(seed)d >>> 0;
  function rand() {  // mulberry32
    seed = (seed + 0x6D2B79F5) >>> 0;
    var t = seed;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }
  var RM = Java.type('me.matl114.hacks.modules.move.RotationManager');
  var IE = Java.type('me.matl114.hacks.modules.interact.InteractExtra');
  var ArrayList = Java.type('java.util.ArrayList');
  var System = Java.type('java.lang.System');
  var player = mc.player;
  var pos = player.getPos();
  var positions = IE.INSTANCE.getCurrentInteractBlocksAround(pos);
  var out = {positions: positions.size(), tested: 0, failures: [], maxMillis: 0, totalMillis: 0,
             reach: IE.INSTANCE.getBlockReachDistance()};
  for (var i = 0; i < positions.size(); i++) {
    var bp = positions.get(i);
    for (var a = 0; a < %(angles)d; a++) {
      var p0 = Math.fround(rand() * 180 - 90);
      var y0 = Math.fround(rand() * 2000 - 1000);
      var request = RM.ofBlock(function () { return bp; });
      var requests = new ArrayList();
      requests.add(request);
      player.setPitch(p0);
      player.setYaw(y0);
      out.tested++;
      var accepted = new ArrayList();
      var start = System.nanoTime();
      var r = sfhRot.combine.invoke(null, requests, pos, player, accepted);
      var millis = (System.nanoTime() - start) / 1e6;
      out.maxMillis = Math.max(out.maxMillis, millis);
      out.totalMillis += millis;
      var fail = null;
      if (accepted.size() !== 1) fail = 'rejected';
      else if (!request.canUseRotation(pos, player, r)) fail = 'misses';
      if (fail != null) {
        var rp = r.hasPitch() ? r.getPitch() : p0;
        var ry = r.hasYaw() ? r.getYaw() : y0;
        out.failures.push(fail + ': block=' + bp.toShortString() + ' p0=' + p0 + ' y0=' + y0
            + ' result=(' + rp + ',' + ry + ')');
      }
    }
  }
  player.setPitch(sfhRot.saved.pitch);
  player.setYaw(sfhRot.saved.yaw);
  return out;
})();
"""

# CHAIN: request 1 locks yaw = 90, request 2 is an empty angle constraint. The merge result of request 1 already
# satisfies request 2, so the result must be Rotation(pitch = null, yaw = 90 + k*360) with both requests accepted
# (the yaw lap follows the original angle).
# SINGLE: only angle constraints / no constraint. %(count)d random cases, seed %(seed)d. Expected results:
#   ofDirection(pitch only) -> Rotation(pitch = target, yaw = null); yaw only -> (null, target, wrapped compare);
#   both -> (target, target); ofDirection(EMPTY) / RotationManager.EMPTY / two empty constraints / no request -> EMPTY.
#   Every request accepted.
SINGLE_JS = r"""
(function () {
  var seed = %(seed)d >>> 0;
  function rand() {  // mulberry32
    seed = (seed + 0x6D2B79F5) >>> 0;
    var t = seed;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }
  var RM = Java.type('me.matl114.hacks.modules.move.RotationManager');
  var RotationT = Java.type('me.matl114.hacks.utils.move.Rotation');
  var ArrayList = Java.type('java.util.ArrayList');
  var MathHelper = Java.type('net.minecraft.util.math.MathHelper');
  var player = mc.player;
  var pos = player.getPos();
  var out = {tested: 0, failures: []};
  function check(name, p0, y0, requests, expectPitch, expectYaw) {
    player.setPitch(p0);
    player.setYaw(y0);
    var list = new ArrayList();
    for (var i = 0; i < requests.length; i++) list.add(requests[i]);
    var accepted = new ArrayList();
    var r = sfhRot.combine.invoke(null, list, pos, player, accepted);
    out.tested++;
    var fail = null;
    if (accepted.size() !== list.size()) fail = 'accepted ' + accepted.size() + '/' + list.size();
    else if (r.hasPitch() !== (expectPitch != null)) fail = 'pitch presence';
    else if (r.hasYaw() !== (expectYaw != null)) fail = 'yaw presence';
    else if (expectPitch != null && Math.abs(r.getPitch() - expectPitch) > 1e-3) fail = 'pitch value';
    else if (expectYaw != null && Math.abs(MathHelper.wrapDegrees(r.getYaw() - expectYaw)) > 1e-3) fail = 'yaw value';
    if (fail != null) {
      out.failures.push(fail + ': ' + name + ' p0=' + p0 + ' y0=' + y0 + ' expect=(' + expectPitch + ',' + expectYaw
          + ') result=' + r);
    }
  }
  for (var c = 0; c < %(count)d; c++) {
    var p0 = Math.fround(rand() * 180 - 90);
    var y0 = Math.fround(rand() * 2000 - 1000);
    // 目标与原角度相同的情况也覆盖到：约束给出的分量仍应显式给出
    var same = rand() < 0.2;
    var tp = same ? p0 : Math.fround(rand() * 180 - 90);
    var ty = same ? y0 : Math.fround(rand() * 2000 - 1000);
    check('pitch only', p0, y0, [RM.ofDirection(new RotationT(tp, null))], tp, null);
    check('yaw only', p0, y0, [RM.ofDirection(new RotationT(null, ty))], null, ty);
    check('both', p0, y0, [RM.ofDirection(new RotationT(tp, ty))], tp, ty);
    check('empty constraint', p0, y0, [RM.ofDirection(RotationT.EMPTY)], null, null);
    check('EMPTY request', p0, y0, [RM.EMPTY], null, null);
    check('two empty constraints', p0, y0, [RM.ofDirection(RotationT.EMPTY), RM.ofDirection(RotationT.EMPTY)], null, null);
    check('no request', p0, y0, [], null, null);
  }
  player.setPitch(sfhRot.saved.pitch);
  player.setYaw(sfhRot.saved.yaw);
  return out;
})();
"""

CHAIN_JS = r"""
(function () {
  var RM = Java.type('me.matl114.hacks.modules.move.RotationManager');
  var RotationT = Java.type('me.matl114.hacks.utils.move.Rotation');
  var ArrayList = Java.type('java.util.ArrayList');
  var MathHelper = Java.type('net.minecraft.util.math.MathHelper');
  var player = mc.player;
  var pos = player.getPos();
  var failures = [];
  var starts = [[10, 0], [-45, 90], [80, -170], [0, 450]];
  for (var i = 0; i < starts.length; i++) {
    player.setPitch(starts[i][0]);
    player.setYaw(starts[i][1]);
    var requests = new ArrayList();
    requests.add(RM.ofDirection(new RotationT(null, 90)));
    requests.add(RM.ofDirection(RotationT.EMPTY));
    var accepted = new ArrayList();
    var r = sfhRot.combine.invoke(null, requests, pos, player, accepted);
    var text = 'start=(' + starts[i][0] + ',' + starts[i][1] + ') result=' + r + ' accepted=' + accepted.size();
    if (accepted.size() !== 2 || r.hasPitch() || !r.hasYaw() || Math.abs(MathHelper.wrapDegrees(r.getYaw() - 90)) > 1e-3) failures.push(text);
  }
  player.setPitch(sfhRot.saved.pitch);
  player.setYaw(sfhRot.saved.yaw);
  return {tested: starts.length, failures: failures};
})();
"""

RESTORE_JS = r"""
var IE = Java.type('me.matl114.hacks.modules.interact.InteractExtra');
mc.player.setPitch(sfhRot.saved.pitch);
mc.player.setYaw(sfhRot.saved.yaw);
IE.INSTANCE.grimExpandEyeHeight.set(sfhRot.saved.grim);
true;
"""


def js(client: McpClient, code: str, timeout: int = 120000):
    result = client.call("execute_js", code=code, session=SESSION, timeoutMillis=timeout)
    if not isinstance(result, dict) or not result.get("ok"):
        raise RuntimeError(f"execute_js failed: {json.dumps(result, ensure_ascii=False)[:2000]}")
    return result.get("value")


def ensure_in_world(client: McpClient):
    state = client.call("connection")
    if not (isinstance(state, dict) and state.get("inWorld")):
        client.call("local_world", action="join", name=args.world)
    deadline = time.time() + 120
    while time.time() < deadline:
        state = client.call("connection")
        if isinstance(state, dict) and state.get("inWorld"):
            time.sleep(2)
            return
        time.sleep(1)
    raise RuntimeError("did not enter the world")


def main():
    client = McpClient()
    client.wait_ready(timeout=180)
    ensure_in_world(client)
    run_dir = Path(str(js(client, SETUP_JS))).resolve()
    expected = (Path(__file__).resolve().parents[2] / "run").resolve()
    if run_dir != expected:
        # 连到了别的工作区的客户端（例如端口被占用时），不在它上面跑测试
        raise RuntimeError(f"connected client runs in {run_dir}, expected {expected}; set CONTROLLER_MCP_URL")
    summary = []
    all_ok = True
    try:
        for grim in (False, True):
            js(client, "Java.type('me.matl114.hacks.modules.interact.InteractExtra').INSTANCE"
                       f".grimExpandEyeHeight.set({str(grim).lower()}); true;")
            for mode in MODES:
                total = {"tested": 0, "skipped": 0, "failures": [], "fixedYawInYawMode": 0, "stages": {},
                         "maxMillis": 0.0, "totalMillis": 0.0}
                done = 0
                batch_index = 0
                while done < args.cases:
                    count = min(args.batch, args.cases - done)
                    mode_index = MODES.index(mode)
                    seed = (args.seed * 1000003 + (1 if grim else 0) * 7919 + mode_index * 104729 + batch_index) \
                        & 0xFFFFFFFF
                    value = js(client, BATCH_JS % {"mode": mode, "seed": seed, "count": count})
                    for key in ("tested", "skipped", "fixedYawInYawMode"):
                        total[key] += int(value[key])
                    total["failures"].extend(value["failures"])
                    for stage, n in value["stages"].items():
                        total["stages"][stage] = total["stages"].get(stage, 0) + int(n)
                    total["maxMillis"] = max(total["maxMillis"], float(value["maxMillis"]))
                    total["totalMillis"] += float(value["totalMillis"])
                    total["eyes"] = value["eyes"]
                    total["reach"] = value["reach"]
                    done += count
                    batch_index += 1
                avg = total["totalMillis"] / max(1, total["tested"])
                line = (f"grim={grim} eyes={total['eyes']} reach={total['reach']:.2f} mode={mode} "
                        f"tested={total['tested']} skipped={total['skipped']} failures={len(total['failures'])} "
                        f"fixedYawInYawMode={total['fixedYawInYawMode']} stages={total['stages']} "
                        f"avgMs={avg:.3f} maxMs={total['maxMillis']:.3f}")
                print(line, flush=True)
                for failure in total["failures"][:10]:
                    print("   ", failure, flush=True)
                summary.append(line)
                if total["failures"]:
                    all_ok = False
            if not grim:
                value = js(client, SINGLE_JS % {"count": 200, "seed": (args.seed * 31 + 17) & 0xFFFFFFFF})
                line = f"mode=SINGLE tested={value['tested']} failures={len(value['failures'])}"
                print(line, flush=True)
                for failure in value["failures"][:10]:
                    print("   ", failure, flush=True)
                summary.append(line)
                if value["failures"]:
                    all_ok = False
                value = js(client, CHAIN_JS)
                line = f"mode=CHAIN tested={value['tested']} failures={len(value['failures'])}"
                print(line, flush=True)
                for failure in value["failures"]:
                    print("   ", failure, flush=True)
                summary.append(line)
                if value["failures"]:
                    all_ok = False
            seed = (args.seed * 1000003 + (1 if grim else 0) * 7919 + 999983) & 0xFFFFFFFF
            value = js(client, AROUND_JS % {"angles": args.around_angles, "seed": seed})
            avg = float(value["totalMillis"]) / max(1, int(value["tested"]))
            line = (f"grim={grim} reach={float(value['reach']):.2f} mode=AROUND positions={value['positions']} "
                    f"tested={value['tested']} failures={len(value['failures'])} "
                    f"avgMs={avg:.3f} maxMs={float(value['maxMillis']):.3f}")
            print(line, flush=True)
            for failure in value["failures"][:10]:
                print("   ", failure, flush=True)
            summary.append(line)
            if value["failures"] or int(value["positions"]) == 0:
                all_ok = False
    finally:
        js(client, RESTORE_JS)
    print("PASS" if all_ok else "FAIL")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
