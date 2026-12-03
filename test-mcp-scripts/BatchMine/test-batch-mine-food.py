# Test flow: BatchMine food restock in the shovel-replenish step (available-food, one stack only).
#   Why: STORE's replenish step must take one stack of available-food from a container at the start when the
#        backpack has none, together with a usable shovel, and must not take food while the backpack still has some.
#   Setup: local world "batchmine-test2" (cheats on). The player stands on a 9x9 stone platform built 80 blocks above
#          the current position (air around it, so nothing is mined); a chest 2 blocks east holds two stacks of
#          cooked beef and one netherite shovel. Inventory: one netherite shovel with 6 durability left (below
#          BatchMine's 10, so it is not usable) and no food. BatchMine: storage on, auto-store on, auto-replenish
#          shovel on, min-shovels 1, auto-eat on, default available-food (contains cooked beef). Schedular: replenish
#          and discharge on. Resistance V is given in survival so the player cannot die.
#   Steps: 1. build the platform and chest, clear the inventory, give the worn shovel, enable BatchMine.
#          2. phase "restock": every second read the inventory and the chest, up to --timeout seconds, until the
#             backpack holds a usable netherite shovel and cooked beef; then wait 5 s more.
#          3. phase "no-restock": with 64 beef in the backpack, empty the chest's beef into two new stacks, break the
#             held shovel again (worn copy), and run up to --timeout seconds until a usable shovel is back; check
#             that no further beef was taken.
#          4. disable BatchMine, remove the platform and chest.
#   Pass:  restock: backpack beef == 64 (one stack), chest beef == 64, usable shovel in the backpack, module
#          still enabled. no-restock: usable shovel taken again and backpack beef unchanged (64), chest beef == 128.
#          Fail otherwise (the RESULT lines give the counts and the BatchMine debugState).
#   Output: test-mcp-scripts/logs/test-batch-mine-food.log by default (override with --out).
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
BEEF = "minecraft:cooked_beef"
SHOVEL = "minecraft:netherite_shovel"
SHOVEL_MAX = 2031
WORN_DAMAGE = SHOVEL_MAX - 6  # 6 durability left: BatchMine needs at least 10

c = McpClient()
log_lines = []


def log(*args):
    line = " ".join(str(a) for a in args)
    print(line, flush=True)
    log_lines.append(line)


def cmd(text, wait=200):
    r = c.call("chat", text=text, waitMillis=wait)
    return [f.get("text") or "" for f in r.get("feedback", [])]


def pose():
    return c.call("player", mode="pose").get("pose", {})


def inventory():
    return c.call("player", mode="inventory").get("inventory", {}).get("nonEmptySlots", [])


def backpack(items, item_id):
    return [s for s in items if s.get("id") == item_id and s.get("slot", 99) < 36]


def usable_shovels(items):
    return [s for s in backpack(items, SHOVEL) if SHOVEL_MAX - (s.get("damage") or 0) >= 10]


def chest_count(pos, item_id):
    fb = " ".join(cmd(f"/data get block {pos[0]} {pos[1]} {pos[2]} Items", wait=400))
    return sum(int(n) for n in re.findall(r'count: (\d+), Slot: \d+b, id: "' + re.escape(item_id) + '"', fb))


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


def debug_state():
    try:
        return c.call("execute_js", code="Java.type('me.matl114.hacks.modules.survival.BatchMine').INSTANCE"
                                         ".debugState()").get("value")
    except McpToolError as e:
        return f"js failed: {e}"


def chest_nbt(beef_stacks, shovel):
    items = [f'{{Slot:{i}b,id:"{BEEF}",count:64}}' for i in range(beef_stacks)]
    if shovel:
        items.append(f'{{Slot:{beef_stacks}b,id:"{SHOVEL}",count:1}}')
    return "{Items:[" + ",".join(items) + "]}"


def give_worn_shovel():
    cmd(f"/item replace entity @s hotbar.0 with {SHOVEL}[damage={WORN_DAMAGE}] 1")


def wait_for(timeout, done):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        items = inventory()
        last = {"t": round(time.time() - t0, 1), "beef": sum(s["count"] for s in backpack(items, BEEF)),
                "usableShovels": len(usable_shovels(items)), "state": debug_state()}
        log("SAMPLE", json.dumps(last, ensure_ascii=False))
        if done(items):
            return True, last
        time.sleep(1)
    return False, last


def main():
    ap = argparse.ArgumentParser()
    add_kit_path_arg(ap)
    ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--out", default=str(LOG_DIR / (Path(__file__).stem + ".log")))
    args = ap.parse_args()
    c.wait_ready(timeout=60)
    if not c.call("connection").get("inWorld"):
        c.call("local_world", action="join", name=WORLD, waitMillis=120000)
        time.sleep(5)
    results = []
    platform = None
    try:
        c.call("slimefunhelper", action="disable", module=MODULE)
        cmd("/gamemode creative")
        p = pose()["position"]
        x, y, z = int(p["x"] // 1), int(p["y"] // 1) + 80, int(p["z"] // 1)
        platform = (x, y, z)
        cmd(f"/fill {x - 6} {y - 1} {z - 6} {x + 6} {y + 5} {z + 6} air")
        cmd(f"/fill {x - 4} {y - 1} {z - 4} {x + 4} {y - 1} {z + 4} stone")
        chest = (x + 2, y, z)
        cmd(f"/setblock {chest[0]} {chest[1]} {chest[2]} chest{chest_nbt(2, True)}")
        cmd(f"/tp @s {x + 0.5} {y} {z + 0.5}", wait=1000)
        cmd("/clear @s")
        give_worn_shovel()
        cmd("/kill @e[type=item,distance=..16]")
        cmd("/gamemode survival")
        cmd("/effect give @s minecraft:resistance infinite 4 true")
        set_settings({"replenish": True, "discharge": True}, module="Schedular")
        set_settings({"storage-settings.enable-storage": True, "storage-settings.auto-store": True,
                      "storage-settings.auto-replenish-shovel": True, "storage-settings.min-shovels": 1,
                      "food-level.auto-eat": True})
        log("SETUP", json.dumps({"platform": platform, "chest": chest,
                                 "chestBeef": chest_count(chest, BEEF), "chestShovel": chest_count(chest, SHOVEL)}))
        c.call("slimefunhelper", action="enable", module=MODULE)

        # phase restock: shovel and one stack of food come from the chest
        got, last = wait_for(args.timeout, lambda items: usable_shovels(items) and backpack(items, BEEF))
        time.sleep(5)
        items = inventory()
        beef = sum(s["count"] for s in backpack(items, BEEF))
        chest_beef = chest_count(chest, BEEF)
        enabled = module_info().get("enabled")
        res = {"phase": "restock", "pass": bool(got and beef == 64 and chest_beef == 64 and usable_shovels(items)
                                                and enabled),
               "backpackBeef": beef, "chestBeef": chest_beef, "usableShovels": len(usable_shovels(items)),
               "enabled": enabled, "last": last, "state": debug_state()}
        log("RESULT", json.dumps(res, ensure_ascii=False))
        results.append(res)

        # phase no-restock: food in the backpack, shovel worn again: only the shovel is taken
        c.call("slimefunhelper", action="disable", module=MODULE)
        cmd("/gamemode creative")
        cmd(f"/setblock {chest[0]} {chest[1]} {chest[2]} air")
        cmd(f"/setblock {chest[0]} {chest[1]} {chest[2]} chest{chest_nbt(2, True)}")
        cmd(f"/clear @s {SHOVEL}")
        give_worn_shovel()
        cmd("/kill @e[type=item,distance=..16]")
        cmd(f"/tp @s {x + 0.5} {y} {z + 0.5}", wait=1000)
        cmd("/gamemode survival")
        before = sum(s["count"] for s in backpack(inventory(), BEEF))
        c.call("slimefunhelper", action="enable", module=MODULE)
        got, last = wait_for(args.timeout, lambda items: bool(usable_shovels(items)))
        time.sleep(5)
        items = inventory()
        beef = sum(s["count"] for s in backpack(items, BEEF))
        chest_beef = chest_count(chest, BEEF)
        res = {"phase": "no-restock", "pass": bool(got and beef == before == 64 and chest_beef == 128),
               "backpackBeefBefore": before, "backpackBeef": beef, "chestBeef": chest_beef,
               "usableShovels": len(usable_shovels(items)), "last": last, "state": debug_state()}
        log("RESULT", json.dumps(res, ensure_ascii=False))
        results.append(res)
    except Exception as e:  # noqa: BLE001
        results.append({"phase": "error", "pass": False, "error": repr(e)})
        log("ERROR", repr(e))
    finally:
        try:
            c.call("slimefunhelper", action="disable", module=MODULE)
            cmd("/gamemode creative")
            if platform is not None:
                x, y, z = platform
                cmd(f"/fill {x - 6} {y - 1} {z - 6} {x + 6} {y + 5} {z + 6} air")
        except Exception as e:  # noqa: BLE001
            log("cleanup error", repr(e))
        log("FINAL", json.dumps({"pass": bool(results) and all(r.get("pass") for r in results),
                                 "phases": [{k: r.get(k) for k in ("phase", "pass")} for r in results]}))
        Path(args.out).write_text("\n".join(log_lines), encoding="utf-8")


if __name__ == "__main__":
    main()
