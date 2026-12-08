#!/usr/bin/env python3
# Diagnostic: AutoTrade automation in the 48-cleric hall stalls. Builds the same hall as test-auto-trade-hall.py,
#   enables automation and dumps AutoTrade / PathingSchedular internals (via reflection) every 2 s.
#   Setup: same as test-auto-trade-hall.py (dev client, controller-mcp + JsRunner, local world "villager-test").
#   Steps: 1. build the hall and configure AutoTrade (functions reused from test-auto-trade-hall.py)
#          2. enable automation, poll --seconds seconds: scheduler state, stage/anchor, round targets, traded count,
#             current path goal, engine pathing flag, entity manager state, player position
#          3. disable automation, restore settings, kill hall villagers (blocks stay).
#   Pass/Fail: none - output is for diagnosis only.
#   Output: test-mcp-scripts/logs/diag-auto-trade-hall.log
# Usage: python test-mcp-scripts/AutoTrade/diag-auto-trade-hall.py --kit-path <kit-path> [--seconds N] [--filler-stacks N]

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("hall", HERE / "test-auto-trade-hall.py")
hall = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hall)

LOG = hall.LOG_DIR / "diag-auto-trade-hall.log"

DUMP = (
    f"var m = {hall.MODULE_EXPR};"
    "function get(o, name) { var c = o.getClass(); while (c != null) { try { var f = c.getDeclaredField(name);"
    " f.setAccessible(true); return f.get(o); } catch (e) { c = c.getSuperclass(); } } return 'NOFIELD:' + name; }"
    "var ps = get(m, 'pathingSchedular'); var machine = get(ps, 'machine'); var engine = get(ps, 'engine');"
    "var em = get(m, 'entityManager'); var rt = get(m, 'roundTargets'); var traded = 0;"
    "if (rt != null) for (var j = 0; j < rt.size(); j++) { if (m.getTradeTime(get(rt.get(j), 'villager')) != null) traded++; }"
    "var targets = []; if (rt != null) for (var i = 0; i < Math.min(rt.size(), 6); i++) {"
    " var t = rt.get(i); targets.push(get(t, 'villager').getCustomName().getString() + '@' + get(t, 'point').toShortString()); }"
    "var cur = em.getCurrent();"
    "JSON.stringify({pos: mc.player.getBlockPos().toShortString(), state: machine.getState(),"
    " stage: ['PATH','PAUSE','GO_STORE','STORE','CRAFT','WAIT_VILLAGER_REFRESH'][get(m, 'machine').getState()], anchor: String(get(m, 'anchor')),"
    " storageScanned: String(get(ps, 'storageScanned')), roundTargets: rt == null ? null : rt.size(),"
    " first: targets, traded: traded,"
    " lastRoundGoal: String(get(m, 'lastRoundGoal')), engineGoal: String(engine.getCurrentGoal()),"
    " enginePathing: Boolean(engine.isPathing()), emBusy: Boolean(em.isBusy()),"
    " emCurrent: cur == null ? null : cur.getCustomName().getString(), invBusy: Boolean(m.isInventoryBusy()),"
    " batches: String(get(m, 'inventoryBatches')), screen: mc.currentScreen == null ? 'null' :"
    " mc.currentScreen.getClass().getSimpleName()})"
)


def main() -> int:
    parser = argparse.ArgumentParser()
    hall.add_kit_path_arg(parser)
    parser.add_argument("--url", default=hall.DEFAULT_URL)
    parser.add_argument("--world", default=hall.DEFAULT_WORLD)
    parser.add_argument("--seconds", type=int, default=40)
    parser.add_argument("--filler-stacks", type=int, default=20)
    args = parser.parse_args()
    client = hall.McpClient(url=args.url)
    client.wait_ready(timeout=60)
    configured = False
    try:
        hall.ensure_world(client, args.world)
        hall.close_screen(client)
        x, y, z = hall.origin_position(client)
        hall.log("origin", x, y, z)
        hall.build_hall(client, x, y, z, args.filler_stacks)
        hall.snapshot_and_configure_autotrade(client)
        configured = True
        hall.js(client, f"{hall.MODULE_EXPR}.automationEnable.set(true); true")
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            hall.log("DUMP", hall.js(client, DUMP))
            time.sleep(2.0)
    except Exception as exc:  # noqa: BLE001
        hall.log("ERROR", repr(exc))
    finally:
        try:
            hall.js(client, f"{hall.MODULE_EXPR}.automationEnable.set(false); true")
            hall.cmd(client, "kill @e[type=villager,tag=sfh-hall]")
            if configured:
                hall.restore_autotrade(client)
        except Exception as exc:  # noqa: BLE001
            hall.log("cleanup error", repr(exc))
        LOG.write_text("\n".join(hall.log_lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
