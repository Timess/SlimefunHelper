# Test flow: diagnostic poller for InfMiner's MinerSupply (ReplenishManager) while another test runs.
#   Setup: a client in a world with InfMiner running (start a test-inf-miner.py phase first).
#   Steps: every --interval seconds read InfMiner.INSTANCE.supplyTask through execute_js reflection and print the
#          active task chain: class names, step / index / counters, the open screen and empty backpack slots.
#   Pass:  none (diagnostic only); output goes to test-mcp-scripts/logs/diag-supply-tasks.log.
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient  # noqa: E402

JS = r"""
var IM = Java.type('me.matl114.hacks.modules.survival.InfMiner').INSTANCE;
var RM = Java.type('me.matl114.hacks.utils.survival.ReplenishManager').class;
function fieldOf(o, name) {
  var c = o.getClass();
  while (c != null) {
    try { var f = c.getDeclaredField(name); f.setAccessible(true); return f.get(o); } catch (e) {}
    c = c.getSuperclass();
  }
  return undefined;
}
function describe(task, depth) {
  if (task == null || depth > 6) return null;
  var d = {cls: String(task.getClass().getName()).replace(/^.*[.$]/, '')};
  var names = ['step', 'index', 'decided', 'started', 'finishSubmitted', 'working', 'requested', 'done',
               'required', 'enderExhausted', 'progressBefore', 'passes', 'candidateIndex', 'settleTicks'];
  for (var i = 0; i < names.length; i++) {
    var v = fieldOf(task, names[i]);
    if (v !== undefined && v !== null) d[names[i]] = String(v);
  }
  var h = fieldOf(task, 'handler');
  if (h !== undefined) d.handler = h == null ? null : String(h.getClass().getSimpleName());
  var pos = fieldOf(task, 'pos');
  if (pos !== undefined && pos != null) d.pos = String(pos);
  var delegate = fieldOf(task, 'delegate');
  if (delegate !== undefined && delegate != null) d.delegate = describe(delegate, depth + 1);
  var sub = fieldOf(task, 'subTask');
  var idx = fieldOf(task, 'index');
  if (sub !== undefined && sub != null && idx !== undefined && idx < sub.size()) d.current = describe(sub.get(idx), depth + 1);
  var findTask = fieldOf(task, 'findTask');
  if (findTask !== undefined && findTask != null) d.findTask = describe(findTask, depth + 1);
  var op = fieldOf(task, 'operation');
  if (op !== undefined && op != null && typeof op.getClass === 'function') d.operation = describe(op, depth + 1);
  return d;
}
var out = {phase: String(IM.getPhase())};
var s = fieldOf(IM, 'supplyTask');
if (s != null) {
  out.running = s.isRunning();
  out.failed = s.isFailed();
  var idx = 0;
  var cur = fieldOf(s, 'currentTask'); var q = fieldOf(s, 'taskQueue');
  out.queued = q == null ? null : q.size();
  
  out.task = cur != null ? describe(cur, 0) : describe(fieldOf(s, 'cleanupTask'), 0);
}
var inv = mc.player.getInventory();
var empty = 0;
for (var i = 0; i < 36; i++) if (inv.getStack(i).isEmpty()) empty++;
out.empty = empty;
out.screen = mc.currentScreen == null ? null : String(mc.currentScreen.getClass().getSimpleName());
JSON.stringify(out);
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    add_kit_path_arg(parser)
    parser.add_argument("--duration", type=float, default=120)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "logs" / "diag-supply-tasks.log"))
    args = parser.parse_args()
    client = McpClient()
    client.wait_ready(timeout=30)
    lines = []
    last = None
    deadline = time.monotonic() + args.duration
    start = time.monotonic()
    while time.monotonic() < deadline:
        try:
            value = client.call("execute_js", code=JS, session="diag-supply").get("value")
        except Exception as exc:  # noqa: BLE001
            value = f"error {exc!r}"
        if value != last:
            line = f"{time.monotonic() - start:6.1f} {value}"
            print(line, flush=True)
            lines.append(line)
            last = value
        time.sleep(args.interval)
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
