#!/usr/bin/env python3
# Test flow: AutoTrade test (2) - automated route through a realistic 48-cleric trading hall. It checks the closed-tour
#            solver (start -> villagers -> start), replenishes emerald blocks from the supply chest at the start, trades
#            each cleric from the aisle block outside its brewing stand, stores at the start and waits there.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats
#          (default save "villager-test"). At origin O = the player's starting block position, X=O.x, Y=O.y,
#          Z=O.z: a 3-wide aisle X-1..X+1 (floor blocks at Y-1) runs toward +Z under a ceiling at Y+3. Per side,
#          one cell every other block (Z+2, Z+4, ..., Z+48, stone-brick separators between): a magma block at X-2/X+2
#          in the floor layer (Y-1) with a brewing stand on it (Y), and a cleric behind it at X-3/X+3 with its feet
#          at Y; walls at X-4/X+4. Stand points are the aisle blocks X-1/X+1. A supply chest is at (X-1,Y,Z);
#          discharge chests are at (X+1,Y,Z) and (X+1,Y,Z-1). Blocks are built in creative; trading is in survival.
#          AutoTrade settings are snapshotted and restored.
#   Steps: 1. Run the aisle-end, aisle-middle, and seeded random TspApprox.solveCycle checks.
#          2. Clear/build the hall, summon 48 master clerics with rotten flesh, redstone, lapis and experience-bottle
#             offers, place 192 emerald blocks in the supply chest, and fill the player's inventory with cobblestone
#             (kept: only trade products are stored).
#          3. Start automated AutoTrade (the start O becomes its anchor) and poll every 2 seconds until all clerics
#             are traded, AutoTrade is idle (PAUSE / WAIT_VILLAGER_REFRESH) and bottle totals are stable for 3 polls, or --timeout.
#          4. Check route order, 576 experience bottles, 1728 emeralds spent, no redstone/lapis, chest use,
#             completion time, inventory-busy state, screen state, and that the player waits (PAUSE or
#             WAIT_VILLAGER_REFRESH) at the anchor.
#          With --empty-inventory the player starts with an empty inventory (no emeralds, no filler) and the supply
#          chest holds 4x64 emerald blocks, so every emerald comes from restocking at the start; D7 is skipped.
#          With --empty-supply (implies --empty-inventory) the supply chest starts empty: AutoTrade must explore the
#          chests, wait in PAUSE and go back to STORE every 600 ticks (S1-S3); after --supply-wait seconds the script
#          fills the supply chest with 4x64 emerald blocks and the normal checks follow (trips counted from the refill).
#          D13 logs the number of store trips (PATH -> GO_STORE/STORE) seen by the poll and checks it against the
#          minimum: ceil(48 * 36 / (9 * emerald-block-amount)) loads, plus the final store.
#   Pass:  all solver cases pass (aisle tour lengths 50.0 and 46.0; random approximation ratios <=1.10), all 48
#          clerics are traded with each side walked in one direction, totals and chest-use checks match, and automation ends idle (PAUSE / WAIT_VILLAGER_REFRESH) at the
#          anchor.
#   Fail:  any check differs from its expected value or the controller/tool operation errors or times out.
#   Output: test-mcp-scripts/logs/test-auto-trade-hall.log by default (override with --out).
# Usage: python test-mcp-scripts/AutoTrade/test-auto-trade-hall.py --kit-path <kit-path> [--url URL] [--world NAME]
#        [--out FILE] [--timeout SECONDS] [--filler-stacks COUNT] [--empty-inventory] [--emerald-block-amount N]
#        [--empty-supply] [--supply-wait SECONDS]

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import re
import sys
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import DEFAULT_URL, McpClient, McpToolError  # noqa: E402

SESSION = "sfh-test-auto-trade-hall"
DEFAULT_WORLD = "villager-test"
MODULE_EXPR = "Java.type('me.matl114.hacks.SurvivalTasks').getAutoTrade()"
# after a round AutoTrade idles in PAUSE or, once PATH found no due villager, in WAIT_VILLAGER_REFRESH
IDLE_STAGES = ("PAUSE", "WAIT_VILLAGER_REFRESH")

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
            if client.call("execute_js", code="mc.player != null && mc.world != null", session=SESSION).get("value"):
                client.call(
                    "execute_js",
                    code="if (mc.player.isDead()) { mc.player.requestRespawn(); mc.setScreen(null); } true",
                    session=SESSION,
                )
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
                for w in sorted(worlds, key=lambda x: x.get("lastPlayed", 0), reverse=True)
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


def count_item(client: McpClient, item: str) -> int:
    return int(
        js(
            client,
            "var inv = mc.player.getInventory(); var n = 0;"
            "for (var i = 0; i < inv.size(); i++) { var s = inv.getStack(i);"
            f" if (!s.isEmpty() && Java.type('net.minecraft.registry.Registries').ITEM.getId(s.getItem()).toString() == '{item}') n += s.getCount(); }}"
            "n",
        )
    )


def wait_until(pred, timeout: float = 10.0, interval: float = 0.2) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(interval)
    return bool(pred())


def offer(buy: str, n: int, sell: str, uses: int = 12, demand: int = 0,
          buy_b: tuple[str, int] | None = None, used: int = 0) -> str:
    b = f',buyB:{{id:"{buy_b[0]}",count:{buy_b[1]}}}' if buy_b else ""
    return (
        f'{{buy:{{id:"{buy}",count:{n}}}{b},sell:{{id:"{sell}",count:1}},maxUses:{uses},uses:{used},'
        f'rewardExp:0b,priceMultiplier:0.05f,demand:{demand},specialPrice:0,xp:1}}'
    )


def snapshot_and_configure_autotrade(client: McpClient, emerald_block_amount: int) -> None:
    js(
        client,
        f"var m = {MODULE_EXPR};"
        "var s = Java.type('me.matl114.hacks.modules.survival.SchedularSettings').INSTANCE;"
        "sfhHallSettingsSnapshot = {"
        " enable: Boolean(m.enable.get()), automationEnable: Boolean(m.automationEnable.get()),"
        " autoClose: Boolean(m.autoClose.get()), skipRaisedPrice: Boolean(m.skipRaisedPrice.get()),"
        " buyGoods: Boolean(m.buyGoods.get()), sellGoods: Boolean(m.sellGoods.get()), trades: m.trades.get(),"
        " refreshTime: m.refreshTime.get(), searchRadius: m.searchRadius.get(),"
        " emeraldBlockAmount: m.emeraldBlockAmount.get(),"
        " enableAutoReplenish: Boolean(s.enableAutoReplenish.get()),"
        " enableAutoDischarge: Boolean(s.enableAutoDischarge.get())"
        "};"
        "m.trades.resetValue();"
        "m.enable.set(true);"
        "m.automationEnable.set(false);"
        "m.autoClose.set(false);"
        "m.skipRaisedPrice.set(true);"
        "m.buyGoods.set(true);"
        "m.sellGoods.set(false);"
        "m.refreshTime.set(12000);"
        "m.searchRadius.set(64);"
        f"m.emeraldBlockAmount.set({emerald_block_amount});"
        "s.enableAutoReplenish.set(true);"
        "s.enableAutoDischarge.set(true);"
        "String(m.trades.get().entryList())",
    )


def restore_autotrade(client: McpClient) -> None:
    js(
        client,
        f"if (typeof sfhHallSettingsSnapshot !== 'undefined') {{"
        f" var m = {MODULE_EXPR};"
        " var s = Java.type('me.matl114.hacks.modules.survival.SchedularSettings').INSTANCE;"
        " m.automationEnable.set(false);"
        " m.trades.set(sfhHallSettingsSnapshot.trades);"
        " m.emeraldBlockAmount.set(sfhHallSettingsSnapshot.emeraldBlockAmount);"
        " m.searchRadius.set(sfhHallSettingsSnapshot.searchRadius);"
        " m.refreshTime.set(sfhHallSettingsSnapshot.refreshTime);"
        " m.sellGoods.set(sfhHallSettingsSnapshot.sellGoods);"
        " m.buyGoods.set(sfhHallSettingsSnapshot.buyGoods);"
        " m.skipRaisedPrice.set(sfhHallSettingsSnapshot.skipRaisedPrice);"
        " m.autoClose.set(sfhHallSettingsSnapshot.autoClose);"
        " s.enableAutoReplenish.set(sfhHallSettingsSnapshot.enableAutoReplenish);"
        " s.enableAutoDischarge.set(sfhHallSettingsSnapshot.enableAutoDischarge);"
        " m.enable.set(sfhHallSettingsSnapshot.enable);"
        " m.automationEnable.set(sfhHallSettingsSnapshot.automationEnable);"
        "}"
        "true",
    )


def close_screen(client: McpClient) -> None:
    js(client, "if (mc.currentScreen != null) mc.player.closeHandledScreen(); true")
    time.sleep(0.3)


def random_solver_cases() -> tuple[list[dict], list[float]]:
    rng = random.Random(20261204)
    cases: list[dict] = []
    optimal_lengths: list[float] = []
    for _ in range(20):
        points = [(rng.randint(0, 15), rng.randint(0, 15)) for _ in range(8)]
        start = points[0]

        def distance(a: tuple[int, int], b: tuple[int, int]) -> float:
            return math.hypot(a[0] - b[0], a[1] - b[1])

        optimum = min(
            sum(distance(a, b) for a, b in zip(route, route[1:] + route[:1]))
            for route in ((start,) + order for order in itertools.permutations(points[1:]))
        )
        cases.append({"points": points})
        optimal_lengths.append(optimum)
    return cases, optimal_lengths


def solver_check(client: McpClient, check) -> None:
    cases, optimal_lengths = random_solver_cases()
    cases_json = json.dumps(cases, separators=(",", ":"))
    code = (
        "var TspApprox = Java.type('me.matl114.utils.algorithms.TspApprox');"
        "var Vec3d = Java.type('net.minecraft.util.math.Vec3d');"
        "var ArrayList = Java.type('java.util.ArrayList');"
        "var solver = new TspApprox(p => p);"
        "function aisle(startZ) { var a = new ArrayList(); a.add(new Vec3d(0.5, 0, startZ));"
        " for (var i = 0; i < 24; i++) { var z = i + 2.5;"
        " a.add(new Vec3d(0.5, 0, z)); a.add(new Vec3d(0.5, 0, z)); } return a; }"
        "var hall = new ArrayList(); hall.add(new Vec3d(0.5, 0, 0.5));"
        " for (var i = 0; i < 24; i++) { hall.add(new Vec3d(-0.5, 0, 2.5 + 2 * i)); hall.add(new Vec3d(1.5, 0, 2.5 + 2 * i)); }"
        "var hallLength = TspApprox.cycleLength(solver.solveCycle(hall, 0), p => p);"
        "var a1Order = solver.solveCycle(aisle(0.5), 0);"
        "var a2Order = solver.solveCycle(aisle(12.5), 0);"
        "var a1Z = []; for (var i = 0; i < a1Order.size(); i++) a1Z.push(a1Order.get(i).z);"
        "var randomCases = " + cases_json + "; var randomLengths = [];"
        "for (var c of randomCases) { var points = new ArrayList();"
        " for (var p of c.points) points.add(new Vec3d(p[0], 0, p[1]));"
        " var order = solver.solveCycle(points, 0);"
        " randomLengths.push(TspApprox.cycleLength(order, p => p)); }"
        "JSON.stringify({a1Length:TspApprox.cycleLength(a1Order, p => p),a1Z:a1Z,a1Size:a1Order.size(),"
        "a2Length:TspApprox.cycleLength(a2Order, p => p),hallLength:hallLength,randomLengths:randomLengths})"
    )

    try:
        raw = js(client, code, timeout_ms=30000)
        result = json.loads(str(raw))
        a1_length = float(result["a1Length"])
        a1_z = [float(z) for z in result["a1Z"]]
        a1_starts_at_anchor = bool(a1_z) and abs(a1_z[0] - 0.5) <= 1e-9 and int(result["a1Size"]) == 49
        a2_length = float(result["a2Length"])
        random_lengths = [float(length) for length in result["randomLengths"]]
        ratios = [actual / optimum if optimum > 1e-12 else (1.0 if actual <= 1e-12 else math.inf)
                  for actual, optimum in zip(random_lengths, optimal_lengths)]
        max_ratio = max(ratios)
        mean_ratio = sum(ratios) / len(ratios)
        check("A1 aisle tour from end", abs(a1_length - 50.0) <= 1e-6 and a1_starts_at_anchor,
              f"length={a1_length:.9f} (expect 50.0), starts_at_anchor_with_49_nodes={a1_starts_at_anchor}")
        check("A2 aisle tour from middle", abs(a2_length - 46.0) <= 1e-6,
              f"length={a2_length:.9f} (expect 46.0)")
        hall_length = float(result["hallLength"])
        hall_optimum = 2 * math.sqrt(5) + 2 * 46 + 2
        check("A4 hall layout tour", hall_length <= hall_optimum * 1.05,
              f"length={hall_length:.3f} (optimum {hall_optimum:.3f}: out along one side, back along the other)")
        check("A3 seeded random solver", len(random_lengths) == 20 and len(ratios) == 20 and all(ratio <= 1.10 for ratio in ratios),
              f"cases={len(ratios)}, max_ratio={max_ratio:.6f}, mean_ratio={mean_ratio:.6f}, ratios={ratios}")
    except Exception as exc:  # noqa: BLE001
        detail = f"solver check error: {exc!r}"
        check("A1 aisle tour from end", False, detail)
        check("A2 aisle tour from middle", False, detail)
        check("A3 seeded random solver", False, detail)
        check("A4 hall layout tour", False, detail)


def origin_position(client: McpClient) -> tuple[int, int, int]:
    raw = js(
        client,
        "var p = mc.player.getBlockPos(); JSON.stringify({x:p.getX(),y:p.getY(),z:p.getZ()})",
    )
    pos = json.loads(str(raw))
    return int(pos["x"]), int(pos["y"]), int(pos["z"])


def hall_count(client: McpClient) -> int:
    return int(
        js(
            client,
            "var n = 0; for (var e of mc.world.getEntities()) {"
            " if (e.hasCustomName() && e.getCustomName().getString().startsWith('sfh-hall-')) n++; } n",
        )
    )


def build_hall(client: McpClient, x: int, y: int, z: int, filler_stacks: int, empty_inventory: bool,
               initial_supply_stacks: int) -> None:
    cmd(client, "gamemode creative")
    cmd(client, "time set day")
    cmd(client, "gamerule doMobSpawning false")
    cmd(client, "kill @e[type=villager,tag=sfh-hall]")
    cmd(client, "kill @e[type=item]")

    # chests and halls of earlier runs (built at other origins) must not be within the container scan range
    cmd(client, f"fill {x - 25} {y} {z - 25} {x + 25} {y + 4} {z + 60} minecraft:air")
    cmd(client, f"fill {x - 5} {y - 1} {z - 4} {x + 5} {y - 1} {z + 52} minecraft:stone")
    cmd(client, f"fill {x - 5} {y} {z - 4} {x + 5} {y + 4} {z + 52} minecraft:air")
    # clearing the previous run's chests drops their contents
    cmd(client, "kill @e[type=item]")

    # Real hall layout: one cell per cleric every other block (Z+2, Z+4, ..., Z+48), a stone-brick separator in
    # between; per cell a magma block in the floor layer (Y-1) under the brewing stand (Y) and the cleric behind it
    # with its feet level with the brewing stand; walls behind the clerics and a ceiling over the whole hall.
    for side in (-1, 1):
        cmd(client, f"fill {x + 2 * side} {y} {z + 1} {x + 3 * side} {y + 2} {z + 49} minecraft:stone_bricks")
        cmd(client, f"fill {x + 4 * side} {y} {z + 1} {x + 4 * side} {y + 2} {z + 49} minecraft:stone_bricks")
        for i in range(24):
            row_z = z + 2 + 2 * i
            cmd(client, f"setblock {x + 2 * side} {y - 1} {row_z} minecraft:magma_block", wait_ms=50)
            cmd(client, f"setblock {x + 2 * side} {y} {row_z} minecraft:brewing_stand", wait_ms=50)
            cmd(client, f"fill {x + 2 * side} {y + 1} {row_z} {x + 3 * side} {y + 2} {row_z} minecraft:air", wait_ms=50)
            cmd(client, f"setblock {x + 3 * side} {y} {row_z} minecraft:air", wait_ms=50)
    cmd(client, f"fill {x - 4} {y + 3} {z + 1} {x + 4} {y + 3} {z + 49} minecraft:stone_bricks")

    offers = [
        offer("minecraft:rotten_flesh", 32, "minecraft:emerald", uses=16),
        offer("minecraft:emerald", 1, "minecraft:redstone", uses=12),
        offer("minecraft:emerald", 1, "minecraft:lapis_lazuli", uses=12),
        offer("minecraft:emerald", 3, "minecraft:experience_bottle", uses=12),
    ]
    recipes = ",".join(offers)
    for i in range(24):
        row_z = z + 2 + 2 * i
        for side, label in ((-1, "L"), (1, "R")):
            name = f"sfh-hall-{label}-{i}"
            villager_x = x + 3 * side + 0.5
            villager_y = y
            cmd(
                client,
                f'summon villager {villager_x} {villager_y} {row_z + 0.5} '
                f'{{NoAI:1b,Silent:1b,Invulnerable:1b,PersistenceRequired:1b,Tags:["sfh-hall"],'
                f'CustomName:"{name}",VillagerData:{{profession:"minecraft:cleric",level:5,type:"minecraft:plains"}},'
                f'Xp:250,Offers:{{Recipes:[{recipes}]}}}}',
                wait_ms=100,
            )

    supply_items = ",".join(
        f'{{Slot:{slot}b,id:"minecraft:emerald_block",count:64}}' for slot in range(initial_supply_stacks)
    )
    cmd(
        client,
        f'setblock {x - 1} {y} {z} minecraft:chest[facing=east]{{Items:[{supply_items}]}}',
    )
    cmd(client, f"setblock {x + 1} {y} {z} minecraft:chest[facing=west,type=single]")
    cmd(client, f"setblock {x + 1} {y} {z - 1} minecraft:chest[facing=west,type=single]")

    cmd(client, f"tp @s {x + 0.5} {y} {z + 0.5} facing {x + 0.5} {y} {z + 10}")
    cmd(client, "clear @s")
    if not empty_inventory:
        cmd(client, "give @s minecraft:emerald_block 64")
        cmd(client, "give @s minecraft:emerald 64")
        for _ in range(filler_stacks):
            cmd(client, "give @s minecraft:cobblestone 64")
    cmd(client, "gamemode survival")

    if not wait_until(lambda: hall_count(client) == 48, timeout=15.0, interval=0.5):
        raise RuntimeError(f"expected 48 visible hall villagers, found {hall_count(client)}")


def supply_stacks(empty_inventory: bool) -> int:
    # an empty start needs every emerald from the chest; one stack spare, since a villager is opened only with >= 64
    return 4 if empty_inventory else 3


def poll_state_code(chests: list[tuple[int, int, int]]) -> str:
    chest_literal = json.dumps(chests, separators=(",", ":"))
    return (
        f"var m = {MODULE_EXPR}; var inv = mc.player.getInventory();"
        "var machineField = m.getClass().getDeclaredField('machine'); machineField.setAccessible(true);"
        "var stageNames = ['PATH','PAUSE','GO_STORE','STORE','CRAFT','WAIT_VILLAGER_REFRESH'];"
        "var ids = ['minecraft:experience_bottle','minecraft:emerald','minecraft:emerald_block','minecraft:cobblestone'];"
        "var counts = {}; for (var id of ids) { var n = 0; for (var i = 0; i < inv.size(); i++) {"
        " var stack = inv.getStack(i); if (!stack.isEmpty() &&"
        " Java.type('net.minecraft.registry.Registries').ITEM.getId(stack.getItem()).toString() == id) n += stack.getCount(); }"
        " counts[id] = n; }"
        "var hall = []; var traded = 0; for (var e of mc.world.getEntities()) {"
        " if (e.hasCustomName()) { var name = e.getCustomName().getString(); if (name.startsWith('sfh-hall-')) {"
        " var t = m.getTradeTime(e); if (t != null) traded++;"
        " hall.push({name:name,z:e.getBlockPos().getZ(),time:t == null ? null : String(t)}); } } }"
        "var BlockPos = Java.type('net.minecraft.util.math.BlockPos'); var bottleChests = 0;"
        f"for (var p of {chest_literal}) {{ var be = mc.world.getBlockEntity(new BlockPos(p[0],p[1],p[2]));"
        " if (be != null) for (var j = 0; j < be.size(); j++) { var st = be.getStack(j);"
        " if (!st.isEmpty() && Java.type('net.minecraft.registry.Registries').ITEM.getId(st.getItem()).toString() == 'minecraft:experience_bottle')"
        " bottleChests += st.getCount(); } }"
        "JSON.stringify({x:mc.player.getX(),y:mc.player.getY(),z:mc.player.getZ(),hall:hall,traded:traded,"
        "counts:counts,bottleTotal:counts['minecraft:experience_bottle']+bottleChests,"
        "screen:mc.currentScreen == null ? 'null' : mc.currentScreen.getClass().getSimpleName(),"
        "busy:Boolean(m.isInventoryBusy()),stage:stageNames[machineField.get(m).getState()]})"
    )


def read_poll_state(client: McpClient, chests: list[tuple[int, int, int]]) -> dict:
    return json.loads(str(js(client, poll_state_code(chests))))


def chest_counts(text: str) -> dict[str, int]:
    """Parse item id/count pairs from each flat item compound in a /data get block Items response."""
    counts: dict[str, int] = {}
    for compound_match in re.finditer(r"\{([^{}]*)\}", text):
        compound = compound_match.group(1)
        id_match = re.search(r'\bid\s*:\s*"(minecraft:[^"]+)"', compound)
        if not id_match:
            continue
        count_match = re.search(r"\bcount\s*:\s*(\d+)(?:[bBsSlL])?", compound)
        count = int(count_match.group(1)) if count_match else 1
        item_id = id_match.group(1)
        counts[item_id] = counts.get(item_id, 0) + count
    return counts


def read_chest_counts(client: McpClient, label: str, pos: tuple[int, int, int]) -> dict[str, int]:
    x, y, z = pos
    feedback = cmd(client, f"data get block {x} {y} {z} Items", wait_ms=500)
    raw = "\n".join(feedback)
    log(f"CHEST {label} RAW", raw[:2000])
    return chest_counts(raw)


def run_tests(client: McpClient, world_name: str, timeout: int, filler_stacks: int, empty_inventory: bool,
              emerald_block_amount: int, empty_supply: bool = False, supply_wait: float = 75.0) -> list[dict]:
    results: list[dict] = []
    settings_snapshot_started = False
    origin: tuple[int, int, int] | None = None

    def check(name: str, ok: bool, detail: str) -> None:
        entry = {"check": name, "pass": bool(ok), "detail": detail}
        results.append(entry)
        log("PASS" if ok else "FAIL", name, "-", detail)
        log("RESULT", json.dumps(entry, ensure_ascii=False))

    try:
        solver_check(client, check)

        ensure_world(client, world_name)
        # automation may still be on from an interrupted earlier run (the setting is saved): stop it before building
        js(client, f"{MODULE_EXPR}.automationEnable.set(false); true")
        time.sleep(0.5)
        close_screen(client)
        origin = origin_position(client)
        x, y, z = origin
        log("origin", json.dumps({"x": x, "y": y, "z": z}))
        log("mode", json.dumps({"empty_inventory": empty_inventory, "filler_stacks": 0 if empty_inventory else filler_stacks,
                                "emerald_block_amount": emerald_block_amount}))
        build_hall(client, x, y, z, filler_stacks, empty_inventory,
                   0 if empty_supply else supply_stacks(empty_inventory))

        supply_pos = (x - 1, y, z)
        discharge_positions = [(x + 1, y, z), (x + 1, y, z - 1)]
        all_positions = [supply_pos] + discharge_positions
        settings_snapshot_started = True
        snapshot_and_configure_autotrade(client, emerald_block_amount)
        log("trade list: default cleric -> experience_bottle")

        t0 = time.time() * 1000
        started = time.monotonic()
        js(client, f"{MODULE_EXPR}.automationEnable.set(true); true")

        deadline = started + timeout
        previous_bottle_total: int | None = None
        stable_polls = 0
        poll_positions: list[tuple[float, float, float]] = []
        max_player_z = float("-inf")
        last_poll: dict | None = None
        stage_sequence: list[str] = []
        store_trips = 0
        poll_index = 0
        refilled = not empty_supply
        # empty-supply phase: monotonic times at which the stage became STORE / PAUSE
        store_entries: list[float] = []
        pause_entries: list[float] = []
        supply_state: dict | None = None
        stage_code = (f"var m = {MODULE_EXPR}; var f = m.getClass().getDeclaredField('machine'); f.setAccessible(true);"
                      "['PATH','PAUSE','GO_STORE','STORE','CRAFT','WAIT_VILLAGER_REFRESH'][f.get(m).getState()]")
        while not refilled and time.monotonic() < deadline:
            # empty-supply phase: a STORE visit without supply lasts under a second, so poll only the stage, fast
            stage = str(js(client, stage_code))
            if not stage_sequence or stage_sequence[-1] != stage:
                (store_entries if stage == "STORE" else pause_entries if stage == "PAUSE" else []).append(
                    time.monotonic() - started)
                stage_sequence.append(stage)
            if time.monotonic() - started >= supply_wait:
                break
            time.sleep(0.05)
        while time.monotonic() < deadline:
            state = read_poll_state(client, discharge_positions)
            last_poll = state
            player_pos = (float(state["x"]), float(state["y"]), float(state["z"]))
            poll_positions.append(player_pos)
            max_player_z = max(max_player_z, player_pos[2])
            stage = state["stage"]
            if not stage_sequence or stage_sequence[-1] != stage:
                if stage in ("GO_STORE", "STORE") and (not stage_sequence or stage_sequence[-1] in ("PATH", "PAUSE", "CRAFT", "WAIT_VILLAGER_REFRESH")):
                    store_trips += 1
                stage_sequence.append(stage)
            poll_index += 1
            bottle_total = int(state["bottleTotal"])
            stable_polls = stable_polls + 1 if bottle_total == previous_bottle_total else 1
            previous_bottle_total = bottle_total
            if poll_index % 4 == 1:
                log(
                    "POLL",
                    f"elapsed={time.monotonic() - started:.1f}s",
                    f"pos=({player_pos[0]:.2f},{player_pos[1]:.2f},{player_pos[2]:.2f})",
                    f"traded={state['traded']}/48",
                    f"bottles={state['counts']['minecraft:experience_bottle']}+chest={bottle_total - int(state['counts']['minecraft:experience_bottle'])}",
                    f"emeralds={state['counts']['minecraft:emerald']}",
                    f"emerald_blocks={state['counts']['minecraft:emerald_block']}",
                    f"cobblestone={state['counts']['minecraft:cobblestone']}",
                    f"screen={state['screen']}",
                    f"busy={state['busy']}",
                    f"stage={state['stage']}",
                )
            if not refilled and time.monotonic() - started >= supply_wait:
                supply_state = state
                log("empty-supply stage sequence:", "->".join(stage_sequence))
                log("empty-supply STORE entries (s):", ",".join(f"{t:.1f}" for t in store_entries))
                log("empty-supply PAUSE entries (s):", ",".join(f"{t:.1f}" for t in pause_entries))
                supply_items = ",".join(
                    f'{{Slot:{slot}b,id:"minecraft:emerald_block",count:64}}' for slot in range(4))
                cmd(client, f"data merge block {x - 1} {y} {z} {{Items:[{supply_items}]}}")
                log("supply chest refilled with 4x64 emerald blocks at", f"{time.monotonic() - started:.1f}s")
                refilled = True
                stage_sequence = [stage]
                store_trips = 0
            if (refilled and state["traded"] == 48 and state["screen"] == "null" and state["stage"] in IDLE_STAGES
                    and stable_polls >= 12):
                break
            time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))

        elapsed = time.monotonic() - started
        if empty_supply:
            if supply_state is None:
                check("S1 waits without supply", False, "the supply chest was never refilled (timeout before --supply-wait)")
            else:
                # the first STORE comes from GO_STORE; every PAUSE after it should be followed ~600 ticks later by a
                # retry STORE, and every retry STORE (no emerald blocks) by PAUSE again
                first_store = store_entries[0] if store_entries else None
                waits = [t for t in pause_entries if first_store is not None and t > first_store]
                retries = [t for t in store_entries if waits and t > waits[0]]
                gaps = []
                for pause_at in waits:
                    following = [t for t in retries if t > pause_at]
                    if following:
                        gaps.append(following[0] - pause_at)
                anchor_dist = math.hypot(float(supply_state["x"]) - (x + 0.5), float(supply_state["z"]) - (z + 0.5))
                check("S1 waits without supply",
                      bool(waits) and supply_state["traded"] == 0 and anchor_dist <= 2.5,
                      f"first PAUSE after STORE at {waits[0] if waits else None}s, traded={supply_state['traded']}"
                      f" (expect 0), distance to anchor={anchor_dist:.2f} (expect <=2.5)")
                check("S2 alternates STORE/PAUSE", len(retries) >= 1 and len(waits) >= len(retries),
                      f"PAUSE entries after the first STORE={len(waits)}, retry STORE entries={len(retries)}"
                      f" (expect >=1 retry, each followed by PAUSE), stage at refill={supply_state['stage']}")
                check("S3 retry interval ~600 ticks", bool(gaps) and all(28.0 <= g <= 34.0 for g in gaps),
                      f"PAUSE -> retry STORE intervals={[round(g, 1) for g in gaps]}s (expect ~30s)")
        idle_state = read_poll_state(client, discharge_positions)
        js(client, f"{MODULE_EXPR}.automationEnable.set(false); true")
        time.sleep(0.5)
        final_state = read_poll_state(client, discharge_positions)
        if last_poll is None:
            last_poll = final_state
        log("max player z", max_player_z, "poll positions", json.dumps(poll_positions))

        valid_trades = []
        for villager in final_state["hall"]:
            trade_time = villager["time"]
            if trade_time is not None and float(trade_time) >= t0:
                valid_trades.append(villager)
        check(
            "D1 all 48 traded",
            len(valid_trades) == 48,
            f"trade times >= t0: {len(valid_trades)}/48 (t0={t0:.0f}ms)",
        )

        ordered = sorted(valid_trades, key=lambda villager: float(villager["time"]))
        indices = [int(villager["name"].rsplit("-", 1)[1]) for villager in ordered]
        # each side is walked in one direction (out along one side and back along the other, or zigzag): per side
        # the trade order is monotone in the row index, allowing small swaps from opening several villagers in reach
        regressions = 0
        for side in ("L", "R"):
            side_indices = [index for villager, index in zip(ordered, indices)
                            if villager["name"].split("-")[-2] == side]
            up = sum(1 for i, v in enumerate(side_indices) if i > 0 and v < max(side_indices[:i]) - 2)
            down = sum(1 for i, v in enumerate(side_indices) if i > 0 and v > min(side_indices[:i]) + 2)
            regressions += min(up, down)
        route = ["{}{}".format(villager["name"].split("-")[-2], villager["name"].split("-")[-1])
                 for villager in ordered]
        log("trade order (by trade time):", ",".join(route), f"per-side direction changes={regressions}")

        chest_labels = ["supply", "discharge-1", "discharge-2"]
        chest_contents = {
            label: read_chest_counts(client, label, pos)
            for label, pos in zip(chest_labels, all_positions)
        }
        player_bottles = int(final_state["counts"]["minecraft:experience_bottle"])
        discharge_bottles = sum(chest_contents[label].get("minecraft:experience_bottle", 0)
                                for label in chest_labels[1:])
        total_bottles = player_bottles + discharge_bottles
        check("D3 experience bottles", total_bottles == 576,
              f"player={player_bottles}, discharge={discharge_bottles}, total={total_bottles} (expect 576)")

        starting_value = (0 if empty_inventory else 64 * 9 + 64) + (4 if empty_supply else supply_stacks(empty_inventory)) * 64 * 9
        player_emeralds = int(final_state["counts"]["minecraft:emerald"])
        player_blocks = int(final_state["counts"]["minecraft:emerald_block"])
        supply_blocks = chest_contents["supply"].get("minecraft:emerald_block", 0)
        chest_emeralds = sum(contents.get("minecraft:emerald", 0) for contents in chest_contents.values())
        remaining_value = player_emeralds + 9 * player_blocks + 9 * supply_blocks + chest_emeralds
        spent = starting_value - remaining_value
        check("D4 emeralds spent", spent == 48 * 36,
              f"spent={spent} (expect {48 * 36}); starting_value={starting_value}, remaining_value={remaining_value}")

        player_redstone = count_item(client, "minecraft:redstone")
        player_lapis = count_item(client, "minecraft:lapis_lazuli")
        chest_redstone = sum(contents.get("minecraft:redstone", 0) for contents in chest_contents.values())
        chest_lapis = sum(contents.get("minecraft:lapis_lazuli", 0) for contents in chest_contents.values())
        check("D5 no unlisted goods", player_redstone + chest_redstone == 0 and player_lapis + chest_lapis == 0,
              f"redstone player/chests={player_redstone}/{chest_redstone}, lapis_lazuli={player_lapis}/{chest_lapis}")

        supply_total = (4 if empty_supply else supply_stacks(empty_inventory)) * 64
        check("D6 supply used", supply_blocks < supply_total,
              f"supply emerald_blocks={supply_blocks} (expect <{supply_total})")
        if not empty_inventory:
            # only trade products are stored: the filler stays in the inventory
            discharged_cobblestone = sum(chest_contents[label].get("minecraft:cobblestone", 0)
                                         for label in chest_labels[1:])
            player_cobblestone = int(final_state["counts"]["minecraft:cobblestone"])
            check("D7 only trade products stored",
                  discharged_cobblestone == 0 and player_cobblestone == filler_stacks * 64,
                  f"discharge cobblestone={discharged_cobblestone} (expect 0), player cobblestone={player_cobblestone}"
                  f" (expect {filler_stacks * 64})")

        check("D8 finished in time", elapsed < timeout,
              f"elapsed={elapsed:.1f}s (timeout={timeout}s)")
        check("D9 inventory busy and screen cleared", final_state["busy"] is False and final_state["screen"] == "null",
              f"inventoryBusy={final_state['busy']}, screen={final_state['screen']}")
        anchor_distance = math.hypot(float(idle_state["x"]) - (x + 0.5), float(idle_state["z"]) - (z + 0.5))
        check("D10 paused at anchor", idle_state["stage"] in IDLE_STAGES and anchor_distance <= 2.5,
              f"stage={idle_state['stage']}, horizontal distance to anchor={anchor_distance:.2f} (expect <=2.5)")
        short_villagers = []
        for i in range(24):
            for label in ("L", "R"):
                name = f"sfh-hall-{label}-{i}"
                feedback = ""
                for _ in range(3):
                    feedback = "\n".join(cmd(
                        client,
                        f"data get entity @e[type=villager,tag=sfh-hall,name={name},limit=1] Offers.Recipes[3].uses",
                        wait_ms=400))
                    if feedback.strip():
                        break
                if not feedback.strip():
                    short_villagers.append(f"{label}{i}:no-reply")
                    continue
                uses_match = re.search(r"data:\s*(\d+)", feedback)
                uses = int(uses_match.group(1)) if uses_match else 0  # an unused offer stores no uses
                if uses != 12:
                    short_villagers.append(f"{label}{i}:{uses}")
        check("D12 everything stored at the end", int(idle_state["counts"]["minecraft:experience_bottle"]) == 0,
              f"experience bottles left in the inventory={idle_state['counts']['minecraft:experience_bottle']} (expect 0)")
        check("D11 every bottle offer used up", not short_villagers,
              f"villagers whose experience_bottle offer uses != 12: {short_villagers}")
        # emeralds a load gives: emerald-block-amount blocks, villagers per load: whole 36-emerald trades in it
        villagers_per_load = max(1, emerald_block_amount * 9 // 36)
        min_loads = math.ceil(48 / villagers_per_load)
        initial_villagers = 0 if empty_inventory else (64 * 9 + 64) // 36
        min_trips = math.ceil(max(0, 48 - initial_villagers) / villagers_per_load) + 1
        log("stage sequence:", "->".join(stage_sequence))
        check("D13 store trips", store_trips <= min_trips + 1,
              f"store trips seen={store_trips}, minimum={min_trips} (loads of {villagers_per_load} villagers,"
              f" {min_loads} loads for 48 without a starting stock)")
    finally:
        try:
            js(client, f"{MODULE_EXPR}.automationEnable.set(false); true")
        except Exception as exc:  # noqa: BLE001
            log("cleanup automation error:", repr(exc))
        try:
            close_screen(client)
        except Exception as exc:  # noqa: BLE001
            log("cleanup close_screen error:", repr(exc))
        try:
            cmd(client, "kill @e[type=villager,tag=sfh-hall]")
        except Exception as exc:  # noqa: BLE001
            log("cleanup villager error:", repr(exc))
        if settings_snapshot_started:
            try:
                restore_autotrade(client)
            except Exception as exc:  # noqa: BLE001
                log("cleanup restore_autotrade error:", repr(exc))
        try:
            client.call("execute_js", action="close", session=SESSION)
        except Exception:
            pass
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run AutoTrade automated 48-cleric hall controller-MCP checks.")
    add_kit_path_arg(parser)
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--world", default=DEFAULT_WORLD, help=f"local save to join when not in a world (default: {DEFAULT_WORLD})")
    parser.add_argument("--out", default=str(LOG_DIR / (Path(__file__).stem + ".log")), help="output log file path")
    parser.add_argument("--timeout", type=int, default=900, help="automation timeout in seconds (default: 900)")
    parser.add_argument("--filler-stacks", type=int, default=20, help="cobblestone stacks to fill inventory (default: 20)")
    parser.add_argument("--empty-inventory", action="store_true",
                        help="start with an empty inventory; all emeralds come from the supply chest (4x64 blocks)")
    parser.add_argument("--emerald-block-amount", type=int, default=192,
                        help="AutoTrade emerald-block-amount during the test (default: 192)")
    parser.add_argument("--empty-supply", action="store_true",
                        help="start with an empty supply chest and empty inventory; refill after --supply-wait seconds")
    parser.add_argument("--supply-wait", type=float, default=75.0,
                        help="seconds to wait before refilling the supply chest with --empty-supply (default: 75)")
    args = parser.parse_args()
    if args.empty_supply:
        args.empty_inventory = True

    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.filler_stacks < 0:
        parser.error("--filler-stacks must be non-negative")

    client = McpClient(url=args.url)
    results: list[dict] = []
    exit_code = 0
    try:
        client.wait_ready(timeout=60)
        results = run_tests(client, args.world, args.timeout, args.filler_stacks, args.empty_inventory,
                            args.emerald_block_amount, args.empty_supply, args.supply_wait)
    except McpToolError as exc:
        log("TOOL ERROR:", repr(exc), json.dumps(exc.result, ensure_ascii=False)[:800])
        exit_code = 2
    except Exception as exc:  # noqa: BLE001
        log("SCRIPT ERROR:", repr(exc))
        exit_code = 2
    finally:
        passed = sum(1 for r in results if r.get("pass"))
        failed = len(results) - passed
        summary = {"passed": passed, "failed": failed, "pass": exit_code == 0 and bool(results) and failed == 0}
        log("SUMMARY", json.dumps(summary, ensure_ascii=False))
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    if exit_code != 0:
        return exit_code
    return 1 if any(not r.get("pass") for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
