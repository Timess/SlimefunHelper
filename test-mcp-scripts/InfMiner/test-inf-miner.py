# Test flow: InfMiner's natural ore mining, pickaxe mending, storage, food use, and bedrock protection.
#   Setup: local natural world with cheats. Each phase disables InfMiner, spreads to a fresh area centered near
#          --corner (default 200000 200000; phase centers advance 2000 blocks), waits for chunks, moves to Y=-59
#          in the overworld or Y=5 in the nether, clears a small air pocket, clears player XP/inventory/ender chest,
#          and gives the phase loadout. Natural ore phases use generated terrain; basic-bedrock builds two controlled
#          pits. The test leaves the player in the overworld and restores tick rate and difficulty after each phase.
#          --speed N > 1 runs the server with /tick rate 20*N and the client Timer module at N x.
#          The player always gets Resistance V (infinite) when switched to survival, so it does not die mid-test.
#          Targets are InfMiner ore types (DIAMOND; NETHERITE for debris; basic-storage also IRON/GOLD/COPPER/
#          REDSTONE/LAPIS so its minerals are stored, not thrown as junk); extra blocks and item whitelist stay empty.
#   Steps (phases, --phase all runs them in this order; each runs for --duration real seconds):
#          RESULT records are written to test-mcp-scripts/logs/test-inf-miner.log.
#          basic-mending      silk touch + auto-mending, two 15%-durability Mending picks, diamond targets; observe
#                              MENDING, Fortune repair first, Silk Touch repair later, no broken pick/death.
#          basic-xp-bottle    auto-store + XP-bottle mending, an 8-durability Silk Touch pick, and four 64-bottle
#                              stacks in an ender-chest shulker; observe STORING (store + supply) -> MINING, repair,
#                              leftover bottles put back into the supply box (none left in the backpack),
#                              bottle consumption, returned items/boxes, and no nearby placed storage blocks.
#          basic-bedrock      replace nearby diamond ores, then test an unreachable ore below bedrock and a trapped
#                              player who must mine up through deepslate to reach an ore above; subcase A passes when
#                              the shaft ore stays protected, the player stays above bedrock, and any diamond is mined;
#                              subcase B runs for 10s and passes when finalY > -60.
#          basic-storage      fill 35 backpack slots with ores and supplies; observe STORING, compression for items
#                              with >= 9 count occupying >= 2 backpack slots (diamond/raw-iron/raw-copper blocks), no
#                              compression for single-slot/nugget-chain gold (gold_block == 0, gold_ingot == 4,
#                              gold_nugget == 45), returned supplies, two shulker boxes, and no death.
#          basic-full-inventory 1 silk pick + 1 stack of ender chests + 34 diamond stacks (full 36-slot backpack),
#                              2 empty shulkers in ender chest; observe STORING -> MINING, at least one shulker box
#                              completely filled (27 full 64-stacks = 1728 diamonds), pick/ender chest/boxes
#                              returned, and no placed storage blocks left behind.
#          basic-eating        drain hunger with the hunger effect; observe food use, recovery above level 14,
#                              cooked beef consumption, continued mining/movement, preserved special foods, no death.
#          basic-food-supply   no food on the player, two stacks of cooked beef in an ender-chest shulker, hunger
#                              effect, auto-store and auto-eat on: hungry without food goes to supply (STORING with
#                              its food step -> MINING), exactly one stack of beef comes back (backpack beef
#                              plus eaten <= 64, ender beef == 64), the player eats it, all boxes go back into the
#                              ender chest, no storage block is left placed within 32 blocks of the final position,
#                              no death. A Silk Touch pick is in the loadout so the ender chest can be mined back.
#          comp-diamond-fortune Fortune mining with auto-mending/storage/eating and hunger; report diamonds, phases,
#                              eating, 20-second position stalls, deaths, and minimum Y.
#          comp-diamond-silk  Silk Touch mining with Fortune and Silk Touch picks; report collected ore blocks.
#          comp-debris-nether Fortune mining ancient debris at nether Y=5 with fire resistance; report debris, quartz,
#                              deaths, and minimum Y.
#   Pass: each phase's RESULT.pass applies the explicit scenario checks, including storage compression/return and
#         eating recovery; bedrock subcase A checks shaft safety and any mined diamond, not Baritone's target order.
#         No death and the height floor are enforced in comprehensive mining. Any MCP/setup exception is a failed RESULT.
import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient, McpToolError  # noqa: E402

MODULE = "InfMiner"
MODULE_CLASS = "me.matl114.hacks.modules.survival.InfMiner"
PHASE_ORDER = [
    "basic-mending",
    "basic-xp-bottle",
    "basic-bedrock",
    "basic-storage",
    "basic-full-inventory",
    "basic-eating",
    "basic-food-supply",
    "comp-diamond-fortune",
    "comp-diamond-silk",
    "comp-debris-nether",
]
DIAMOND_TARGETS = ["minecraft:diamond_ore", "minecraft:deepslate_diamond_ore"]
DIAMOND_ORE_TYPES = ["DIAMOND"]
# InfMiner keeps Baritone at world bottom + 4 or higher (MIN_Y_ABOVE_BOTTOM, 2026-11-30): feet y >= -60 in the
# overworld (bottom -64) and >= 4 in the nether (bottom 0); the checks allow 0.5 for standing on partial blocks.
MIN_SAFE_Y_OVERWORLD = -64 + 4 - 0.5
MIN_SAFE_Y_NETHER = 0 + 4 - 0.5
STORAGE_ORE_TYPES = ["DIAMOND", "IRON", "GOLD", "COPPER", "REDSTONE", "LAPIS"]
ALL_SHULKER_BLOCKS = [
    "minecraft:shulker_box",
    "minecraft:white_shulker_box",
    "minecraft:orange_shulker_box",
    "minecraft:magenta_shulker_box",
    "minecraft:light_blue_shulker_box",
    "minecraft:yellow_shulker_box",
    "minecraft:lime_shulker_box",
    "minecraft:pink_shulker_box",
    "minecraft:gray_shulker_box",
    "minecraft:light_gray_shulker_box",
    "minecraft:cyan_shulker_box",
    "minecraft:purple_shulker_box",
    "minecraft:blue_shulker_box",
    "minecraft:brown_shulker_box",
    "minecraft:green_shulker_box",
    "minecraft:red_shulker_box",
    "minecraft:black_shulker_box",
]
COMMON_KIT = [
    "minecraft:cooked_beef 64",
    "minecraft:ender_chest 1",
    "minecraft:crafting_table 1",
    "minecraft:cobblestone 16",
]
TARGET_ITEM_IDS = [
    "minecraft:diamond",
    "minecraft:diamond_block",
    "minecraft:diamond_ore",
    "minecraft:deepslate_diamond_ore",
    "minecraft:ancient_debris",
    "minecraft:quartz",
    "minecraft:quartz_block",
]

c = McpClient()
log_lines = []
corner = [200000, 200000]
phase_number = 0


def log(*args):
    line = " ".join(str(a) for a in args)
    print(line, flush=True)
    log_lines.append(line)


def cmd(text, wait=250):
    result = c.call("chat", text=text, waitMillis=wait)
    return [entry.get("text") or "" for entry in result.get("feedback", [])]


def module_info():
    return c.call("slimefunhelper", action="get", module=MODULE)


def set_settings(values):
    """Resolve each setting suffix against InfMiner's runtime module_info and write via config."""
    info = module_info()
    settings = {setting["key"]: setting for setting in info.get("settings", [])}
    payload = {}
    for key, value in values.items():
        setting = settings.get(key) or next(
            (entry for name, entry in settings.items() if name.endswith("." + key)), None
        )
        if setting is None:
            raise RuntimeError(f"unknown setting {key} of {MODULE}; have {sorted(settings)}")
        payload[f"slimefunhelper:{info.get('group')}.{MODULE}.settings.{setting['path']}"] = value
    return c.call("config", request="MODIFY_CONFIG", payload=payload)


def set_timer(enabled, multiplier):
    """Client tick speed through the Timer module (Extra group, other.timer.*)."""
    info = c.call("slimefunhelper", action="get", module="Timer")
    prefix = f"slimefunhelper:{info.get('group')}.Timer.settings."
    c.call("config", request="MODIFY_CONFIG", payload={prefix + "other.timer.multiplier": float(multiplier)})
    c.call("slimefunhelper", action="enable" if enabled else "disable", module="Timer")


def set_targets(ore_types, extra_blocks=(), whitelist_items=()):
    # InfMiner is OreType driven (2026-11-30): select the ore types, plus optional extra blocks for Baritone and an
    # item whitelist. EntrySet / flag-map settings are not editable through MODIFY_CONFIG; build them in the client.
    types = ", ".join(json.dumps(i) for i in ore_types)
    blocks = ", ".join(json.dumps(i) for i in extra_blocks)
    items = ", ".join(json.dumps(i) for i in whitelist_items)
    code = (
        "var Reg = Java.type('net.minecraft.registry.Registries');"
        "var Id = Java.type('net.minecraft.util.Identifier');"
        "var ES = Java.type('me.matl114.hacks.utils.config.EntrySet');"
        "var AL = Java.type('java.util.ArrayList');"
        "var OT = Java.type('me.matl114.hacks.utils.world.OreType');"
        "var IM = Java.type('me.matl114.hacks.modules.survival.InfMiner');"
        "var M = IM.INSTANCE;"
        "var sel = new IM.InfMinerOreTypes(); var map = sel.toMap();"
        "OT.values().forEach(function (t) { map.put(t, false); });"
        f"[{types}].forEach(function (n) {{ map.put(OT.valueOf(n), true); }});"
        "M.oreTypes.set(sel);"
        "var bl = new AL();"
        f"[{blocks}].forEach(function (s) {{ bl.add(Reg.BLOCK.get(Id.of(s))); }});"
        "M.extraMineTarge.set(new ES(Reg.BLOCK, bl));"
        "var il = new AL();"
        f"[{items}].forEach(function (s) {{ il.add(Reg.ITEM.get(Id.of(s))); }});"
        "M.whiteListedBlock.set(new ES(Reg.ITEM, il));"
        "var on = []; OT.values().forEach(function (t) { if (M.oreTypes.get().getState(t)) on.push(String(t)); });"
        "JSON.stringify({oreTypes: on, extra: String(M.extraMineTarge.get().list()),"
        " whitelist: String(M.whiteListedBlock.get().list())});"
    )
    result = c.call("execute_js", code=code)
    log("TARGETS", result.get("value"))
    return result


def disable_module():
    return c.call("slimefunhelper", action="disable", module=MODULE)


def enable_module():
    return c.call("slimefunhelper", action="enable", module=MODULE)


def chat_seq():
    return c.call("chat_history", limit=1).get("nextSeq", 0)


def chat_since(seq):
    return [message.get("text", "") for message in c.call("chat_history", sinceSeq=seq, limit=1000).get("messages", [])]


def pose():
    return c.call("player", mode="pose").get("pose", {})


def player_info():
    result = c.call("player", mode="info")
    return result.get("info", result)


def inventory():
    return c.call("player", mode="inventory").get("inventory", {})


def inventory_counts(inv=None):
    inv = inv if inv is not None else inventory()
    counts = Counter()
    for stack in inv.get("nonEmptySlots", []):
        item_id = stack.get("id")
        if item_id:
            counts[item_id] += int(stack.get("count", 0))
    return counts


def inventory_count(item_id, inv=None):
    return inventory_counts(inv).get(item_id, 0)


def empty_slots(inv=None):
    inv = inv if inv is not None else inventory()
    used = {stack.get("slot") for stack in inv.get("nonEmptySlots", []) if stack.get("slot", 99) < 36}
    return 36 - len(used)


def item_counts_from_feedback(feedback):
    """Pair each SNBT item id with its adjacent count, including items nested in shulker components."""
    text = " ".join(feedback) if isinstance(feedback, (list, tuple)) else str(feedback)
    counts = Counter()
    for start, char in enumerate(text):
        if char != "{":
            continue
        depth = 0
        quoted = False
        escaped = False
        end = None
        for index in range(start, len(text)):
            current = text[index]
            if quoted:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    quoted = False
            elif current == '"':
                quoted = True
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end is None:
            continue
        body = text[start + 1:end]
        fields = []
        field_start = 0
        curly = square = 0
        quoted = escaped = False
        for index, current in enumerate(body):
            if quoted:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    quoted = False
            elif current == '"':
                quoted = True
            elif current == "{":
                curly += 1
            elif current == "}":
                curly -= 1
            elif current == "[":
                square += 1
            elif current == "]":
                square -= 1
            elif current == "," and curly == 0 and square == 0:
                fields.append(body[field_start:index])
                field_start = index + 1
        fields.append(body[field_start:])
        item_id = None
        count = None
        for field in fields:
            id_match = re.match(r'\s*id\s*:\s*"([^"]+)"\s*$', field)
            count_match = re.match(r"\s*count\s*:\s*(\d+)\s*[bBsSlL]?\s*$", field)
            if id_match:
                item_id = id_match.group(1)
            elif count_match:
                count = int(count_match.group(1))
        if item_id is not None and count is not None:
            counts[item_id] += count
    return counts


def ender_items_text():
    return " ".join(cmd("/data get entity @s EnderItems", wait=1000))


def ender_item_counts():
    return item_counts_from_feedback(ender_items_text())


def _top_level_braced_objects(text):
    """Yield top-level `{...}` substrings inside the outermost `[...]` or `{...}` list."""
    objs = []
    start = None
    depth = 0
    quoted = False
    escaped = False
    for index, ch in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quoted = False
            continue
        if ch == '"':
            quoted = True
        elif ch == "{":
            if depth == 0:
                start = index
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    objs.append(text[start:index + 1])
                    start = None
    return objs


def ender_shulker_boxes(text=None):
    """Return per-shulker-box slot/item summaries from `/data get entity @s EnderItems`."""
    raw = text if text is not None else ender_items_text()
    boxes = []
    for entry in _top_level_braced_objects(raw):
        id_match = re.search(r'\bid\s*:\s*"(minecraft:(?:[a-z_]+_)?shulker_box)"', entry)
        if not id_match:
            continue
        slot_match = re.search(r"\bSlot\s*:\s*(\d+)\s*[bBsSlL]?\b", entry)
        container_match = re.search(r'(?:"minecraft:container"|minecraft:container|container)\s*:\s*\[', entry)
        slots = []
        if container_match:
            # Find matching `]` for the container list.
            list_start = container_match.end() - 1
            sq = 0
            quoted = False
            escaped = False
            list_end = None
            for i in range(list_start, len(entry)):
                ch = entry[i]
                if quoted:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        quoted = False
                elif ch == '"':
                    quoted = True
                elif ch == "[":
                    sq += 1
                elif ch == "]":
                    sq -= 1
                    if sq == 0:
                        list_end = i + 1
                        break
            if list_end is not None:
                for slot_obj in _top_level_braced_objects(entry[list_start:list_end]):
                    counts = item_counts_from_feedback(slot_obj)
                    if counts:
                        slots.append(dict(counts))
        total_items = sum(sum(s.values()) for s in slots)
        diamond_count = sum(s.get("minecraft:diamond", 0) for s in slots)
        full_slots = sum(1 for s in slots if sum(s.values()) >= 64)
        boxes.append({
            "enderSlot": int(slot_match.group(1)) if slot_match else None,
            "id": id_match.group(1),
            "slotCount": len(slots),
            "fullSlots": full_slots,
            "totalItems": total_items,
            "diamondCount": diamond_count,
            "isFull": len(slots) == 27 and full_slots == 27,
        })
    return boxes


def combined_item_counts(inv=None, ender=None):
    counts = inventory_counts(inv)
    for item_id, count in (ender if ender is not None else ender_item_counts()).items():
        counts[item_id] += count
    return counts


def count_world_blocks(block_ids, center, radius=8):
    x, y, z = center
    result = c.call(
        "world",
        mode="scan",
        blocks=block_ids,
        x1=x - radius,
        y1=y - radius,
        z1=z - radius,
        x2=x + radius,
        y2=y + radius,
        z2=z + radius,
        pageSize=500,
    )
    return result.get("total", 0), result.get("matches", [])


def block_id_at(x, y, z):
    result = c.call("world", mode="block", x=x, y=y, z=z)
    return (result.get("block") or {}).get("id")


def shulker(items=()):
    """Build a 1.21.11 shulker_box[container=[...]] item component from (item id, count) pairs."""
    entries = []
    for slot, (item_id, count) in enumerate(items):
        if not item_id.startswith("minecraft:"):
            item_id = "minecraft:" + item_id
        entries.append(f'{{slot:{slot},item:{{id:"{item_id}",count:{int(count)}}}}}')
    return "minecraft:shulker_box[container=[" + ",".join(entries) + "]]"


def replace_ender_slot(slot, item_spec):
    return cmd(f"/item replace entity @s enderchest.{slot} with {item_spec}", wait=250)


def clear_ender_chest():
    for slot in range(27):
        replace_ender_slot(slot, "air")


def reset_player_items():
    cmd("/clear @s")
    cmd("/xp set @s 0 levels")
    clear_ender_chest()


def give_inventory(items):
    """Replace inventory from slot zero; the first nine entries are hotbar slots."""
    for slot, spec in enumerate(items):
        if slot >= 36:
            raise ValueError("phase loadout exceeds 36 player inventory slots")
        if not spec:
            continue
        target = f"hotbar.{slot}" if slot < 9 else f"inventory.{slot - 9}"
        cmd(f"/item replace entity @s {target} with {spec}", wait=50)


def pick(kind, frac_left):
    remaining = max(1, min(2031, int(round(2031 * frac_left))))
    damage = 2031 - remaining
    if kind == "fortune":
        enchantments = "mending:1,fortune:3,efficiency:5,unbreaking:3"
    elif kind == "silk":
        enchantments = "mending:1,silk_touch:1,efficiency:5,unbreaking:3"
    else:
        raise ValueError(f"unknown pick kind: {kind}")
    return f"minecraft:netherite_pickaxe[enchantments={{{enchantments}}},damage={damage}]"


def common_inventory(*picks):
    return list(picks) + COMMON_KIT


def info_field(info, *names):
    for name in names:
        if name in info:
            return info[name]
    return None


PROBE_JS = r"""
var IM = Java.type('me.matl114.hacks.modules.survival.InfMiner').INSTANCE;
function fld(o, n) {
  var f = o.getClass().getDeclaredField(n); f.setAccessible(true); return f.get(o);
}
function call(o, n) {
  var m = o.getClass().getDeclaredMethod(n); m.setAccessible(true); return m.invoke(o);
}
var Registries = Java.type('net.minecraft.registry.Registries');
var DataComponentTypes = Java.type('net.minecraft.component.DataComponentTypes');
function stackInfo(stack, slot) {
  if (stack == null || stack.isEmpty()) return null;
  var id = Registries.ITEM.getId(stack.getItem()).toString();
  var ench = stack.get(DataComponentTypes.ENCHANTMENTS);
  return {id: id, slot: slot, count: stack.getCount(), enchantments: ench == null ? '' : String(ench),
          damage: stack.getDamage(), maxDamage: stack.getMaxDamage(),
          remaining: stack.getMaxDamage() - stack.getDamage()};
}
var out = {};
// phases run on a StateMachine since 2026-11-30: read them through the public getters
out.phase = String(IM.getPhase());
out.eating = Boolean(IM.isEating());
var active = call(IM, 'getActiveTargets');
out.activeTargets = [];
if (active != null) {
  var it = active.iterator();
  while (it.hasNext()) out.activeTargets.push(String(it.next()));
}
var player = mc.player;
out.mainHand = stackInfo(player.getMainHandStack(), 'main');
out.offHand = stackInfo(player.getOffHandStack(), 'offhand');
out.picks = [];
var inv = player.getInventory();
for (var i = 0; i < 36; i++) {
  var st = stackInfo(inv.getStack(i), i);
  if (st != null && st.id.indexOf('_pickaxe') >= 0) out.picks.push(st);
}
var off = stackInfo(player.getOffHandStack(), 40);
if (off != null && off.id.indexOf('_pickaxe') >= 0) out.picks.push(off);
JSON.stringify(out);
"""


def probe():
    result = c.call("execute_js", code=PROBE_JS)
    value = result.get("value")
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
    raise RuntimeError(f"unexpected execute_js probe result: {value!r}")


def fallback_picks(inv):
    picks = []
    for stack in inv.get("nonEmptySlots", []):
        item_id = stack.get("id", "")
        if "_pickaxe" not in item_id:
            continue
        picks.append({
            "id": item_id,
            "slot": stack.get("slot"),
            "count": stack.get("count", 1),
            "enchantments": stack.get("enchantments", stack.get("components", "")),
            "damage": stack.get("damage"),
            "maxDamage": stack.get("maxDamage"),
            "remaining": (stack.get("maxDamage", 0) - stack.get("damage", 0))
            if stack.get("maxDamage") is not None and stack.get("damage") is not None else None,
        })
    return picks


def pick_kind(stack):
    text = str(stack.get("enchantments", "")).lower()
    if "silk_touch" in text or "silk touch" in text:
        return "silk"
    if "fortune" in text:
        return "fortune"
    return "other"


def snapshot(elapsed, state, record_phase=True):
    p = pose().get("position", {})
    info = player_info()
    inv = inventory()
    try:
        status = probe()
    except (McpToolError, RuntimeError) as exc:
        status = {"phase": "UNKNOWN", "eating": False, "activeTargets": [], "picks": []}
        log("PROBE ERROR", repr(exc))
    picks = status.get("picks") or fallback_picks(inv)
    y = float(p.get("y", 0))
    state["minY"] = min(state["minY"], y)
    health = float(info_field(info, "health") or 0)
    food = info_field(info, "foodLevel", "food", "hunger")
    food = int(food) if food is not None else None
    phase = str(status.get("phase", "UNKNOWN"))
    if record_phase:
        if phase != state["lastPhase"]:
            state["phaseTransitions"].append(phase)
            state["lastPhase"] = phase
        if phase not in state["phasesSeen"]:
            state["phasesSeen"].append(phase)
    eating = bool(status.get("eating", False))
    state["eatingSeen"] = state["eatingSeen"] or eating
    if food is not None and food < 14:
        state["foodBelowThreshold"] = True

    if health <= 0:
        if not state["dead"]:
            state["deaths"] += 1
        state["dead"] = True
    elif state["dead"]:
        state["respawns"] += 1
        state["dead"] = False

    pos = [round(float(p.get(k, 0)), 2) for k in ("x", "y", "z")]
    pos_key = tuple(round(value, 1) for value in pos)
    if pos_key == state["lastPosKey"]:
        if state["stillSince"] is None:
            state["stillSince"] = elapsed
        still_for = elapsed - state["stillSince"]
        if still_for >= 20 and not state["stillRecorded"]:
            state["stalls"].append({"start": round(state["stillSince"], 1), "at": pos, "duration": round(still_for, 1)})
            state["stillRecorded"] = True
    else:
        state["lastPosKey"] = pos_key
        state["stillSince"] = elapsed
        state["stillRecorded"] = False

    current_remaining = {}
    for stack in picks:
        kind = pick_kind(stack)
        remaining = stack.get("remaining")
        max_damage = stack.get("maxDamage")
        damage = stack.get("damage")
        if remaining is None and max_damage is not None and damage is not None:
            remaining = int(max_damage) - int(damage)
        if remaining is not None:
            remaining = int(remaining)
            current_remaining[kind] = max(current_remaining.get(kind, 0), remaining)
            state["bestRemaining"][kind] = max(state["bestRemaining"].get(kind, remaining), remaining)
            if kind not in state["initialRemaining"]:
                state["initialRemaining"][kind] = remaining
            if remaining > state["initialRemaining"][kind] and kind not in state["firstRepairAt"]:
                state["firstRepairAt"][kind] = round(elapsed, 1)
        if max_damage is not None and damage is not None and int(damage) >= int(max_damage):
            state["brokenSeen"] = True
    if state["initialPickCount"] is None:
        state["initialPickCount"] = len(picks)
    state["minPickCount"] = min(state["minPickCount"], len(picks))

    counts = inventory_counts(inv)
    collected = {item_id: counts.get(item_id, 0) for item_id in TARGET_ITEM_IDS}
    dimension = info_field(info, "dimension")
    snap = {
        "t": round(elapsed, 1),
        "pos": pos,
        "phase": phase,
        "activeTargets": status.get("activeTargets", []),
        "eating": eating,
        "foodLevel": food,
        "health": health,
        "picks": picks,
        "pickRemaining": current_remaining,
        "collected": collected,
        "emptySlots": empty_slots(inv),
        "dimension": dimension,
        "minY": round(state["minY"], 2),
        "deaths": state["deaths"],
        "respawns": state["respawns"],
    }
    log("SNAPSHOT", json.dumps(snap, ensure_ascii=False))
    state["snapshots"].append(snap)
    return snap


def new_run_state():
    return {
        "startedAt": None,
        "snapshots": [],
        "phasesSeen": [],
        "phaseTransitions": [],
        "lastPhase": None,
        "eatingSeen": False,
        "foodBelowThreshold": False,
        "deaths": 0,
        "respawns": 0,
        "dead": False,
        "minY": float("inf"),
        "lastPosKey": None,
        "stillSince": None,
        "stillRecorded": False,
        "stalls": [],
        "initialRemaining": {},
        "bestRemaining": {},
        "firstRepairAt": {},
        "initialPickCount": None,
        "minPickCount": 99,
        "brokenSeen": False,
    }


def ensure_world():
    connection = c.call("connection")
    if not connection.get("inWorld"):
        worlds = c.call("local_world", action="list").get("worlds", [])
        usable = [world for world in worlds if world.get("loadableWithoutPrompt", True)]
        if not usable:
            raise RuntimeError("no loadable local natural world is available; join/create one before running this script")
        usable.sort(key=lambda world: world.get("lastPlayed", 0), reverse=True)
        selected = usable[0]
        log("join world", selected.get("name"), selected.get("displayName"))
        result = c.call("local_world", action="join", name=selected["name"], waitMillis=120000)
        if not result.get("inWorld"):
            raise RuntimeError(f"could not join local world {selected.get('name')}: {result}")
    metadata = c.call("world", mode="metadata")
    metadata = metadata.get("metadata", metadata)
    if metadata.get("flat") is True:
        raise RuntimeError("InfMiner scenarios require a natural (non-flat) world")


def world_difficulty():
    result = c.call("world", mode="metadata")
    metadata = result.get("metadata", result)
    return (metadata.get("difficulty") or "normal").lower()


LAVA_CHECK_RADIUS = 8
LAVA_RETRIES = 6
LAVA_RETRY_STEP = 300


def lava_near(radius=LAVA_CHECK_RADIUS):
    """Lava blocks within `radius` of the player (Baritone treats them as danger and may refuse to move)."""
    p = pose()["position"]
    x, y, z = (int(p[axis] // 1) for axis in ("x", "y", "z"))
    result = c.call("world", mode="scan", blocks=["minecraft:lava"],
                    x1=x - radius, y1=y - radius, z1=z - radius, x2=x + radius, y2=y + radius, z2=z + radius,
                    pageSize=50)
    return result.get("matches", [])


def prepare_location(name, dimension, y):
    global phase_number
    disable_module()
    cmd("/tick rate 20")
    x = corner[0] + phase_number * 2000
    z = corner[1]
    phase_number += 1
    dimension_key = "minecraft:the_nether" if dimension == "nether" else "minecraft:overworld"
    # environment check: never leave the player in or next to lava (Baritone would treat it as danger and stall)
    for attempt in range(LAVA_RETRIES):
        cmd(f"/spreadplayers {x + attempt * LAVA_RETRY_STEP} {z} 0 1000 false @s", wait=5000)
        time.sleep(4)
        cmd(f"/execute in {dimension_key} run tp @s ~ {y} ~", wait=500)
        time.sleep(3)
        lava = lava_near()
        if not lava:
            break
        log("LAVA NEAR SPAWN", json.dumps({"phase": name, "attempt": attempt, "count": len(lava)}))
    else:
        r = LAVA_CHECK_RADIUS
        cmd(f"/fill ~-{r} ~-{r} ~-{r} ~{r} ~{r} ~{r} minecraft:stone replace minecraft:lava", wait=500)
        log("LAVA REPLACED", json.dumps({"phase": name, "remaining": len(lava_near())}))
    cmd("/gamemode creative")
    cmd("/time set day")
    cmd("/gamerule doDaylightCycle false")
    cmd("/effect clear @s")
    cmd(f"/fill ~-1 ~ ~-1 ~1 ~1 ~1 air")
    log("ANCHOR", json.dumps({"phase": name, "center": [x, z], "dimension": dimension_key, "y": y}))


def base_settings_for_phase(*, ore_types, silk_touch, auto_mending, auto_eat=False, auto_store=False,
                            xp_bottle=False):
    return {
        "mining-methods.ore-types": list(ore_types),
        "mining-methods.silk-touch": silk_touch,
        "mending-mining.auto-mending": auto_mending,
        "mending-mining.mending-threshold": 0.2,
        "mending-mining.mending-exit-threshold": 0.9,
        # eating needs both "eating" and "auto-eat"; food supply also needs "eating-supply" (InfMiner 2026-11-30)
        "food-level.eating": auto_eat,
        "food-level.auto-eat": auto_eat,
        "food-level.eating-supply": auto_eat,
        "food-level.eat-food-level": 14,
        "replenish.auto-store": auto_store,
        "replenish.required-empty-slots": 2,
        "replenish.xp-mending": xp_bottle,
        "log": True,
    }


def set_all_settings(values):
    """Use the suffix-resolving helper for all keys, including targets."""
    ore_types = values["mining-methods.ore-types"]
    set_settings({key: value for key, value in values.items() if key != "mining-methods.ore-types"})
    set_targets(ore_types)


def reset_and_loadout(items, ender_slots=None):
    reset_player_items()
    give_inventory(items)
    for slot, spec in (ender_slots or {}).items():
        replace_ender_slot(slot, spec)


def scan_placed_storage(anchor):
    ids = ALL_SHULKER_BLOCKS + ["minecraft:ender_chest", "minecraft:crafting_table"]
    return count_world_blocks(ids, anchor, radius=8)


def monitor(name, duration, speed, state, on_snapshot=None):
    if speed != 1:
        # /tick rate only speeds up the server; the Timer module scales the client tick by the same factor.
        set_timer(True, speed)
        cmd(f"/tick rate {20 * speed}")
    snap = snapshot(0, state, record_phase=False)
    if on_snapshot is not None:
        on_snapshot(snap, state)
    state["startedAt"] = time.monotonic()
    enable_module()
    next_poll = state["startedAt"] + 2
    while True:
        remaining = state["startedAt"] + duration - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(max(0, next_poll - time.monotonic()), remaining))
        elapsed = time.monotonic() - state["startedAt"]
        snap = snapshot(elapsed, state)
        if on_snapshot is not None:
            on_snapshot(snap, state)
        next_poll += 2
    return state


def cleanup_phase(original_difficulty, state):
    try:
        disable_module()
    except Exception as exc:  # noqa: BLE001
        log("cleanup disable error", repr(exc))
    try:
        cmd("/tick rate 20")
        set_timer(False, 1.0)
    except Exception as exc:  # noqa: BLE001
        log("cleanup tick-rate error", repr(exc))
    if original_difficulty:
        try:
            cmd(f"/difficulty {original_difficulty}")
        except Exception as exc:  # noqa: BLE001
            log("cleanup difficulty error", repr(exc))
    if state.get("startedAt") is not None:
        try:
            snapshot(time.monotonic() - state["startedAt"], state)
        except Exception as exc:  # noqa: BLE001
            log("final snapshot error", repr(exc))


def execute_phase(name, *, duration, speed, dimension, y, loadout, ender_slots, settings, setup, evaluate,
                  before_loadout=None, on_snapshot=None, phase_difficulty=None, emit_result=True):
    state = new_run_state()
    original_difficulty = None
    anchor = None
    seq = chat_seq()
    error = None
    try:
        original_difficulty = world_difficulty()
        prepare_location(name, dimension, y)
        p = pose().get("position", {})
        anchor = [int(float(p.get("x", 0))), y, int(float(p.get("z", 0)))]
        difficulty = phase_difficulty or ("easy" if name == "comp-diamond-fortune" else "peaceful")
        cmd(f"/difficulty {difficulty}")
        if before_loadout is not None:
            before_loadout(anchor)
        reset_and_loadout(loadout, ender_slots)
        setup(anchor)
        if dimension == "nether" and name == "comp-debris-nether":
            cmd("/effect give @s minecraft:fire_resistance infinite 0 true")
        if name == "comp-diamond-fortune":
            cmd("/effect give @s minecraft:hunger 60 2")
        cmd("/gamemode survival")
        cmd("/effect give @s minecraft:resistance infinite 4 true")  # Resistance V: no deaths mid-test
        set_all_settings(settings)
        monitor(name, duration, speed, state, on_snapshot=on_snapshot)
    except Exception as exc:  # noqa: BLE001 - preserve a RESULT line for every requested phase
        error = repr(exc)
        log("PHASE ERROR", name, error)
    finally:
        cleanup_phase(original_difficulty, state)

    result = {
        "phase": name,
        "pass": False,
        "duration": duration,
        "elapsed": round(time.monotonic() - state["startedAt"], 1) if state.get("startedAt") else 0,
        "snapshots": len(state["snapshots"]),
        "phasesSeen": state["phasesSeen"],
        "phaseTransitions": state["phaseTransitions"],
        "eatingSeen": state["eatingSeen"],
        "foodBelow14": state["foodBelowThreshold"],
        "stalls": state["stalls"],
        "deaths": state["deaths"],
        "respawns": state["respawns"],
        "minY": None if state["minY"] == float("inf") else round(state["minY"], 2),
        "firstRepairAt": state["firstRepairAt"],
        "initialRemaining": state["initialRemaining"],
        "bestRemaining": state["bestRemaining"],
        "pickBrokenSeen": state["brokenSeen"],
        "initialPickCount": state["initialPickCount"],
        "minPickCount": None if state["minPickCount"] == 99 else state["minPickCount"],
        "anchor": anchor,
    }
    if error:
        result["error"] = error
    if state["snapshots"]:
        result["finalSnapshot"] = state["snapshots"][-1]
    try:
        if error is None:
            result.update(evaluate(state, anchor, seq))
    except Exception as exc:  # noqa: BLE001
        result["error"] = repr(exc)
        log("EVALUATION ERROR", name, repr(exc))
    result["pass"] = bool(result.get("pass", False)) and "error" not in result
    if emit_result:
        log("RESULT", json.dumps(result, ensure_ascii=False))
    return result


def phase_basic_mending(duration, speed):
    def setup(_anchor):
        pass

    def evaluate(state, _anchor, _seq):
        initial = state["initialRemaining"]
        best = state["bestRemaining"]
        repair_at = state["firstRepairAt"]
        return {
            "pass": (
                "MENDING" in state["phasesSeen"]
                and best.get("fortune", 0) > initial.get("fortune", 10**9)
                and best.get("silk", 0) > initial.get("silk", 10**9)
                and repair_at.get("fortune", float("inf")) < repair_at.get("silk", float("inf"))
                and not state["brokenSeen"]
                and state["minPickCount"] == 2
                and state["deaths"] == 0
            ),
            "fortuneRepairedFirst": repair_at.get("fortune") is not None
            and repair_at.get("fortune", float("inf")) < repair_at.get("silk", float("inf")),
            "silkRepaired": best.get("silk", 0) > initial.get("silk", 10**9),
        }

    return execute_phase(
        "basic-mending",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=common_inventory(pick("fortune", 0.15), pick("silk", 0.15)),
        ender_slots={},
        settings=base_settings_for_phase(ore_types=DIAMOND_ORE_TYPES, silk_touch=True, auto_mending=True),
        setup=setup,
        evaluate=evaluate,
    )


def phase_basic_xp_bottle(duration, speed):
    bottle_chest = shulker([("experience_bottle", 64)] * 4)

    def setup(_anchor):
        pass

    def evaluate(state, anchor, seq):
        ender = ender_item_counts()
        total = combined_item_counts(ender=ender)
        bottles_left = total.get("minecraft:experience_bottle", 0)
        # leftover bottles must go back into the supply box, not stay in the backpack
        bottles_in_backpack = inventory_count("minecraft:experience_bottle")
        # STORING may finish within one snapshot when nothing is stored; the module's chat line proves it ran
        storing_logged = any("开始存货" in text for text in chat_since(seq)) if seq is not None else False
        silk_start = state["initialRemaining"].get("silk", 0)
        silk_best = state["bestRemaining"].get("silk", 0)
        storage_count, blocks = scan_placed_storage(anchor)
        returned = {
            "enderChest": inventory_count("minecraft:ender_chest"),
            "craftingTable": inventory_count("minecraft:crafting_table"),
            "shulkerBoxesInEnderChest": ender.get("minecraft:shulker_box", 0),
        }
        return {
            "pass": (
                # storing and supply are one STORING phase (MinerSupply) since 2026-11-30
                (phase_sequence_seen(state["phaseTransitions"], ["STORING", "MINING"]) or storing_logged)
                and bottles_in_backpack == 0
                and silk_best > silk_start
                and silk_best / 2031 > 0.20
                and bottles_left < 256
                and all(value > 0 for value in returned.values())
                and storage_count == 0
            ),
            "bottlesStart": 256,
            "bottlesRemaining": bottles_left,
            "bottlesInBackpack": bottles_in_backpack,
            "storingLogged": storing_logged,
            "silkRemainingStart": silk_start,
            "silkRemainingBest": silk_best,
            "nearbyStorageBlocks": blocks,
            "nearbyStorageBlockCount": storage_count,
            **returned,
        }

    return execute_phase(
        "basic-xp-bottle",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=common_inventory(pick("silk", 8 / 2031)),
        ender_slots={0: bottle_chest, 1: shulker(), 2: shulker()},
        settings=base_settings_for_phase(
            ore_types=DIAMOND_ORE_TYPES, silk_touch=True, auto_mending=True, auto_store=True, xp_bottle=True
        ),
        setup=setup,
        evaluate=evaluate,
    )


def phase_sequence_seen(seen, expected):
    index = 0
    for phase in seen:
        if index < len(expected) and phase == expected[index]:
            index += 1
    return index == len(expected)


def replace_nearby_diamonds(anchor):
    x, _y, z = anchor
    x1, x2, z1, z2 = x - 24, x + 24, z - 24, z + 24
    # 49 x 49 x 13 = 31,213 blocks, below the /fill 32,768-block limit.
    for block_id in DIAMOND_TARGETS:
        for y1 in range(-64, -40, 13):
            y2 = min(y1 + 12, -40)
            cmd(f"/fill {x1} {y1} {z1} {x2} {y2} {z2} deepslate replace {block_id}", wait=1000)


def phase_basic_bedrock(duration, speed):
    state = {"aOre": None, "aInventoryStart": 0, "bOre": None, "bEscaped": False, "subcase": "A"}

    def setup(anchor):
        x, _y, z = anchor
        replace_nearby_diamonds(anchor)
        # A: 1x1 shaft at x+2 with a bedrock floor/walls; the shaft is open at y=-59.
        sx, sz = x + 2, z
        cmd(f"/fill {sx - 1} -64 {sz - 1} {sx + 1} -64 {sz + 1} bedrock")
        cmd(f"/fill {sx - 1} -63 {sz - 1} {sx - 1} -60 {sz + 1} bedrock")
        cmd(f"/fill {sx + 1} -63 {sz - 1} {sx + 1} -60 {sz + 1} bedrock")
        cmd(f"/fill {sx} -63 {sz - 1} {sx} -60 {sz - 1} bedrock")
        cmd(f"/fill {sx} -63 {sz + 1} {sx} -60 {sz + 1} bedrock")
        cmd(f"/setblock {sx} -62 {sz} minecraft:deepslate_diamond_ore")
        cmd(f"/setblock {x + 6} -59 {z} minecraft:deepslate_diamond_ore")
        state["aOre"] = [x + 6, -59, z]
        state["aInventoryStart"] = inventory_count("minecraft:diamond")

    def evaluate_a(run_state, anchor, _seq):
        if state["subcase"] == "A":
            ax, ay, az = state["aOre"]
            shaft_id = block_id_at(anchor[0] + 2, -62, anchor[2])
            target_id = block_id_at(ax, ay, az)
            diamonds = inventory_count("minecraft:diamond")
            pass_a = shaft_id == "minecraft:deepslate_diamond_ore" \
                and run_state["minY"] >= MIN_SAFE_Y_OVERWORLD and diamonds > state["aInventoryStart"]
            return {
                "pass": pass_a,
                "subcase": "A-ignore-bedrock",
                "targetBlock": target_id,
                "shaftOreBlock": shaft_id,
                "diamondsInventory": diamonds,
                "playerMinY": None if run_state["minY"] == float("inf") else round(run_state["minY"], 2),
            }
        bx, by, bz = state["bOre"]
        target_id = block_id_at(bx, by, bz)
        current_y = float(pose().get("position", {}).get("y", -999))
        escaped = current_y > -60
        return {
            "pass": escaped,
            "subcase": "B-escape-bedrock",
            "targetBlock": target_id,
            "escaped": escaped,
            "finalY": current_y,
        }

    def run_a():
        return execute_phase(
            "basic-bedrock",
            duration=duration / 2,
            speed=speed,
            dimension="overworld",
            y=-59,
            loadout=common_inventory(pick("fortune", 1.0)),
            ender_slots={},
            settings=base_settings_for_phase(ore_types=DIAMOND_ORE_TYPES, silk_touch=False, auto_mending=False),
            setup=setup,
            evaluate=evaluate_a,
            emit_result=False,
        )

    result_a = run_a()
    # Use a second fresh corner for the escape sub-case so the first run's blocks and mined drops are isolated.
    if not result_a.get("anchor"):
        log("RESULT", json.dumps(result_a, ensure_ascii=False))
        return result_a
    state.update({"subcase": "B", "bEscaped": False})

    def setup_b(anchor):
        x, _y, z = anchor
        replace_nearby_diamonds(anchor)
        bx, bz = x + 6, z
        cmd(f"/fill {x - 1} -64 {z - 1} {x + 1} -60 {z + 1} bedrock")
        cmd(f"/fill {x} -63 {z} {x} -62 {z} air")
        # Clear the vertical exit, then put mineable deepslate in the former bedrock column above the player.
        cmd(f"/fill {x} -61 {z} {x} -59 {z} air")
        cmd(f"/fill {x} -61 {z} {x} -59 {z} deepslate")
        cmd(f"/setblock {bx} -55 {bz} minecraft:deepslate_diamond_ore")
        cmd(f"/tp @s {x + 0.5} -63 {z + 0.5}")
        state["bOre"] = [bx, -55, bz]

    def evaluate_b(run_state, anchor, _seq):
        state["subcase"] = "B"
        result = evaluate_a(run_state, anchor, _seq)
        return result

    result_b = execute_phase(
        "basic-bedrock",
        duration=10,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=common_inventory(pick("fortune", 1.0)),
        ender_slots={},
        settings=base_settings_for_phase(ore_types=DIAMOND_ORE_TYPES, silk_touch=False, auto_mending=False),
        setup=setup_b,
        evaluate=evaluate_b,
        emit_result=False,
    )
    combined_pass = bool(result_a.get("pass", False) and result_b.get("pass", False))
    # The protocol requires one RESULT line per named phase; emit a combined RESULT for the public basic-bedrock phase.
    combined_result = {"phase": "basic-bedrock", "pass": combined_pass, "duration": duration,
                       "subcaseA": result_a, "subcaseB": result_b}
    log("RESULT", json.dumps(combined_result, ensure_ascii=False))
    return combined_result


def phase_basic_storage(duration, speed):
    # a Silk Touch pick so the ender chest and crafting table are mined back as items (not obsidian)
    loadout = common_inventory(pick("fortune", 1.0), pick("silk", 1.0))
    loadout.extend(
        ["minecraft:diamond 64"] * 3
        + ["minecraft:raw_iron 64"] * 2
        + [
            "minecraft:raw_gold 64",
            "minecraft:redstone 64",
            "minecraft:lapis_lazuli 64",
            "minecraft:gold_nugget 45",
            "minecraft:gold_ingot 4",
        ]
        + ["minecraft:raw_copper 64"] * 19
    )
    if len(loadout) != 35:
        raise ValueError(f"basic-storage loadout must fill exactly 35 slots, got {len(loadout)}")
    log("SLOT PLAN basic-storage", json.dumps(
        [{"slot": slot, "item": item} for slot, item in enumerate(loadout)] + [{"slot": 35, "empty": True}],
        ensure_ascii=False,
    ))

    def before_loadout(_anchor):
        cmd("/recipe give @s *")

    def setup(_anchor):
        pass

    def evaluate(state, anchor, seq):
        inv = inventory()
        ender = ender_item_counts()
        total = combined_item_counts(inv=inv, ender=ender)
        storing_chat = any("开始存货" in text for text in chat_since(seq)) if seq is not None else False
        storing_phase = "STORING" in state["phaseTransitions"]
        storing_observed = storing_phase or storing_chat
        final_phase = state["snapshots"][-1]["phase"] if state["snapshots"] else None
        mining_after_storing = phase_sequence_seen(state["phaseTransitions"], ["STORING", "MINING"]) \
            or final_phase == "MINING"
        crafted = {
            "diamondBlock": total.get("minecraft:diamond_block", 0),
            "rawIronBlock": total.get("minecraft:raw_iron_block", 0),
            "rawCopperBlock": total.get("minecraft:raw_copper_block", 0),
        }
        uncompressed = {
            "goldBlock": total.get("minecraft:gold_block", 0),
            "goldIngot": total.get("minecraft:gold_ingot", 0),
            "goldNugget": total.get("minecraft:gold_nugget", 0),
            "rawGoldBlock": total.get("minecraft:raw_gold_block", 0),
            "redstoneBlock": total.get("minecraft:redstone_block", 0),
            "lapisBlock": total.get("minecraft:lapis_block", 0),
        }
        empty_slot_count = empty_slots(inv)
        returned = {
            "enderChest": inventory_count("minecraft:ender_chest", inv),
            "craftingTable": inventory_count("minecraft:crafting_table", inv),
        }
        shulkers_in_ender = ender.get("minecraft:shulker_box", 0)
        storage_count, storage_blocks = scan_placed_storage(anchor)
        deaths = state["deaths"]
        return {
            "pass": storing_observed and mining_after_storing
            and all(count >= 1 for count in crafted.values())
            and uncompressed["goldBlock"] == 0
            and uncompressed["goldIngot"] == 4
            and uncompressed["goldNugget"] == 45
            and empty_slot_count >= 2
            and all(count > 0 for count in returned.values()) and shulkers_in_ender == 2
            and storage_count == 0 and deaths == 0,
            "storingObserved": storing_observed,
            "storingPhaseSeen": storing_phase,
            "storingChatSeen": storing_chat,
            "phaseTransitions": state["phaseTransitions"],
            "miningAfterStoring": mining_after_storing,
            "finalPhase": final_phase,
            "craftedBlocksInventoryAndEnder": crafted,
            "uncompressedGoldAndSingleSlot": uncompressed,
            "emptySlots": empty_slot_count,
            **returned,
            "shulkerBoxesInEnderChest": shulkers_in_ender,
            "nearbyStorageBlocks": storage_blocks,
            "nearbyStorageBlockCount": storage_count,
            "deaths": deaths,
        }

    return execute_phase(
        "basic-storage",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=loadout,
        ender_slots={0: shulker(), 1: shulker()},
        settings=base_settings_for_phase(
            # every mineral in the loadout is a selected ore type, so it is stored (crafted) instead of thrown as junk
            ore_types=STORAGE_ORE_TYPES,
            silk_touch=False,
            auto_mending=False,
            auto_eat=False,
            auto_store=True,
            xp_bottle=False,
        ),
        setup=setup,
        evaluate=evaluate,
        before_loadout=before_loadout,
    )


def phase_basic_full_inventory(duration, speed):
    loadout = [pick("silk", 1.0), "minecraft:ender_chest 64"] + ["minecraft:diamond 64"] * 34

    def setup(anchor):
        x, y, z = anchor
        cmd(f"/fill {x - 3} {y - 1} {z - 3} {x + 3} {y - 1} {z + 3} minecraft:deepslate")
        cmd(f"/fill {x - 3} {y} {z - 3} {x + 3} {y + 2} {z + 3} minecraft:air")

    def evaluate(state, anchor, seq):
        inv = inventory()
        ender_raw = ender_items_text()
        ender = item_counts_from_feedback(ender_raw)
        boxes = ender_shulker_boxes(ender_raw)
        full_boxes = [box for box in boxes if box["isFull"]]
        storing_chat = any("开始存货" in text for text in chat_since(seq)) if seq is not None else False
        storing_phase = "STORING" in state["phaseTransitions"]
        storing_observed = storing_phase or storing_chat
        final_phase = state["snapshots"][-1]["phase"] if state["snapshots"] else None
        mining_after_storing = phase_sequence_seen(state["phaseTransitions"], ["STORING", "MINING"]) \
            or final_phase == "MINING"
        shulkers_in_ender = ender.get("minecraft:shulker_box", 0)
        storage_count, storage_blocks = scan_placed_storage(anchor)
        pick_count = inventory_count("minecraft:netherite_pickaxe", inv)
        ender_chest_count = inventory_count("minecraft:ender_chest", inv)
        deaths = state["deaths"]
        return {
            "pass": storing_observed and mining_after_storing
            and shulkers_in_ender == 2
            and len(full_boxes) >= 1
            and pick_count >= 1
            and ender_chest_count >= 1
            and storage_count == 0
            and deaths == 0,
            "storingObserved": storing_observed,
            "storingPhaseSeen": storing_phase,
            "storingChatSeen": storing_chat,
            "phaseTransitions": state["phaseTransitions"],
            "miningAfterStoring": mining_after_storing,
            "finalPhase": final_phase,
            "shulkerBoxesInEnderChest": shulkers_in_ender,
            "enderBoxes": boxes,
            "fullBoxCount": len(full_boxes),
            "pickCount": pick_count,
            "enderChest": ender_chest_count,
            "emptySlots": empty_slots(inv),
            "nearbyStorageBlocks": storage_blocks,
            "nearbyStorageBlockCount": storage_count,
            "deaths": deaths,
        }

    return execute_phase(
        "basic-full-inventory",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=loadout,
        ender_slots={0: shulker(), 1: shulker()},
        settings=base_settings_for_phase(
            ore_types=DIAMOND_ORE_TYPES,
            silk_touch=True,
            auto_mending=False,
            auto_eat=False,
            auto_store=True,
            xp_bottle=False,
        ),
        setup=setup,
        evaluate=evaluate,
    )


def phase_basic_eating(duration, speed):
    food_ids = {
        "cookedBeef": "minecraft:cooked_beef",
        "bread": "minecraft:bread",
        "goldenApple": "minecraft:golden_apple",
        "enchantedGoldenApple": "minecraft:enchanted_golden_apple",
        "rottenFlesh": "minecraft:rotten_flesh",
    }
    counts_before = {}
    hunger_retry = {"applied": False}

    def setup(_anchor):
        inv = inventory()
        counts_before.update({name: inventory_count(item_id, inv) for name, item_id in food_ids.items()})
        cmd("/effect give @s minecraft:hunger 8 200 true")

    def on_snapshot(snap, _state):
        if not hunger_retry["applied"] and snap["t"] >= 15 and snap["foodLevel"] is not None \
                and snap["foodLevel"] >= 15:
            cmd("/effect give @s minecraft:hunger 8 200 true")
            hunger_retry["applied"] = True
            log("HUNGER RETRY", json.dumps({"t": snap["t"], "foodLevel": snap["foodLevel"]}))

    def evaluate(state, _anchor, _seq):
        inv = inventory()
        counts_after = {name: inventory_count(item_id, inv) for name, item_id in food_ids.items()}
        counts_unchanged = {
            name: counts_after[name] == counts_before[name]
            for name in ("goldenApple", "enchantedGoldenApple", "rottenFlesh")
        }
        snapshots = state["snapshots"]
        eating_indices = [index for index, snap in enumerate(snapshots) if snap["eating"]]
        first_eating_index = eating_indices[0] if eating_indices else None
        last_eating_index = eating_indices[-1] if eating_indices else None
        first_eating = snapshots[first_eating_index] if first_eating_index is not None else None
        post_first_eating = snapshots[first_eating_index + 1:] if first_eating_index is not None else []
        post_last_eating = snapshots[last_eating_index + 1:] if last_eating_index is not None else []
        # InfMiner eats to full while it has food (eat-food-level only starts eating / the food supply)
        food_above_14_after_last = next(
            (snap for snap in post_last_eating if snap["foodLevel"] is not None and snap["foodLevel"] > 14),
            None,
        )
        mining_after_eating = any(snap["phase"] == "MINING" and not snap["eating"] for snap in post_first_eating)
        max_displacement = 0.0
        if first_eating is not None:
            origin = first_eating["pos"]
            max_displacement = max(
                ((sum((pos - start) ** 2 for pos, start in zip(snap["pos"], origin))) ** 0.5
                 for snap in post_first_eating),
                default=0.0,
            )
        food_timeline = [
            {"t": snap["t"], "foodLevel": snap["foodLevel"], "eating": snap["eating"]}
            for snap in snapshots
        ]
        return {
            "pass": state["eatingSeen"] and food_above_14_after_last is not None
            and all(counts_unchanged.values())
            and counts_after["cookedBeef"] < counts_before["cookedBeef"]
            and counts_after["bread"] == counts_before["bread"]
            and mining_after_eating and max_displacement > 3 and state["deaths"] == 0,
            "eatingSeen": state["eatingSeen"],
            "foodAbove14AfterLastEating": food_above_14_after_last is not None,
            "foodSnapshotAfterLastEating": None if food_above_14_after_last is None else {
                "t": food_above_14_after_last["t"],
                "foodLevel": food_above_14_after_last["foodLevel"],
            },
            "countsBefore": counts_before,
            "countsAfter": counts_after,
            "specialFoodCountsUnchanged": counts_unchanged,
            "breadUntouchedWhileEatingCookedBeef": counts_after["bread"] == counts_before["bread"],
            "miningAgainAfterEating": mining_after_eating,
            "firstEatingSnapshot": None if first_eating is None else {
                "t": first_eating["t"], "phase": first_eating["phase"], "pos": first_eating["pos"],
            },
            "maxDisplacementAfterFirstEating": round(max_displacement, 2),
            "movedMoreThanThreeBlocks": max_displacement > 3,
            "foodTimeline": food_timeline,
            "hungerRetryApplied": hunger_retry["applied"],
            "deaths": state["deaths"],
        }

    return execute_phase(
        "basic-eating",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=[
            pick("fortune", 1.0),
            "minecraft:cooked_beef 32",
            "minecraft:bread 16",
            "minecraft:golden_apple 2",
            "minecraft:enchanted_golden_apple 1",
            "minecraft:rotten_flesh 8",
            "minecraft:ender_chest 1",
            "minecraft:crafting_table 1",
            "minecraft:cobblestone 16",
        ],
        ender_slots={},
        settings=base_settings_for_phase(
            ore_types=DIAMOND_ORE_TYPES,
            silk_touch=False,
            auto_mending=False,
            auto_eat=True,
            auto_store=False,
        ),
        setup=setup,
        evaluate=evaluate,
        on_snapshot=on_snapshot,
        phase_difficulty="easy",
    )


def phase_basic_food_supply(duration, speed):
    beef_id = "minecraft:cooked_beef"
    hunger_retry = {"applied": False}
    storage_ids = ALL_SHULKER_BLOCKS + ["minecraft:ender_chest", "minecraft:crafting_table"]
    # storage blocks already in the world (left by earlier runs in this save) are not this run's leftovers
    pre_existing = set()

    def setup(anchor):
        _, blocks = count_world_blocks(storage_ids, tuple(int(v) for v in anchor), radius=64)
        pre_existing.update((b["x"], b["y"], b["z"]) for b in blocks)
        cmd("/effect give @s minecraft:hunger 8 200 true")

    def on_snapshot(snap, _state):
        if not hunger_retry["applied"] and snap["t"] >= 15 and snap["foodLevel"] is not None \
                and snap["foodLevel"] >= 15:
            cmd("/effect give @s minecraft:hunger 8 200 true")
            hunger_retry["applied"] = True
            log("HUNGER RETRY", json.dumps({"t": snap["t"], "foodLevel": snap["foodLevel"]}))

    def evaluate(state, anchor, seq):
        inv = inventory()
        ender = ender_item_counts()
        backpack_beef = inventory_count(beef_id, inv)
        ender_beef = ender.get(beef_id, 0)
        taken = 128 - ender_beef
        storing_logged = any("开始存货" in text for text in chat_since(seq)) if seq is not None else False
        no_food_logged = any("没有找到可用食物" in text for text in chat_since(seq)) if seq is not None else False
        # the supply may run away from the anchor (danger escape): scan around the player's final position
        p = pose()["position"]
        final_pos = (int(p["x"] // 1), int(p["y"] // 1), int(p["z"] // 1))
        _, blocks = count_world_blocks(storage_ids, final_pos, radius=32)
        blocks = [b for b in blocks if (b["x"], b["y"], b["z"]) not in pre_existing]
        storage_count = len(blocks)
        returned = {
            "enderChest": inventory_count("minecraft:ender_chest", inv),
            "craftingTable": inventory_count("minecraft:crafting_table", inv),
            "shulkerBoxesInEnderChest": ender.get("minecraft:shulker_box", 0),
        }
        # storing and supply are one STORING phase (MinerSupply) since 2026-11-30
        supply_seen = phase_sequence_seen(state["phaseTransitions"], ["STORING", "MINING"]) or storing_logged
        return {
            "pass": (
                supply_seen
                and taken == 64
                and backpack_beef <= 64
                and state["eatingSeen"]
                and not no_food_logged
                and returned["enderChest"] > 0
                and returned["craftingTable"] > 0
                and returned["shulkerBoxesInEnderChest"] == 3
                and storage_count == 0
                and state["deaths"] == 0
            ),
            "supplySeen": supply_seen,
            "storingLogged": storing_logged,
            "noFoodLogged": no_food_logged,
            "phaseTransitions": state["phaseTransitions"],
            "beefTakenFromEnder": taken,
            "enderBeef": ender_beef,
            "backpackBeef": backpack_beef,
            "eatingSeen": state["eatingSeen"],
            "nearbyStorageBlocks": blocks,
            "nearbyStorageBlockCount": storage_count,
            "hungerRetryApplied": hunger_retry["applied"],
            "deaths": state["deaths"],
            **returned,
        }

    return execute_phase(
        "basic-food-supply",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        # the Silk Touch pick lets the ender chest and boxes be mined back as themselves
        loadout=[
            pick("fortune", 1.0),
            pick("silk", 1.0),
            "minecraft:ender_chest 1",
            "minecraft:crafting_table 1",
            "minecraft:cobblestone 16",
        ],
        ender_slots={0: shulker([("cooked_beef", 64), ("cooked_beef", 64)]), 1: shulker(), 2: shulker()},
        settings=base_settings_for_phase(
            ore_types=DIAMOND_ORE_TYPES,
            silk_touch=False,
            auto_mending=False,
            auto_eat=True,
            auto_store=True,
        ),
        setup=setup,
        evaluate=evaluate,
        on_snapshot=on_snapshot,
        phase_difficulty="easy",
    )


def phase_comp_diamond_fortune(duration, speed):
    def setup(_anchor):
        pass

    def evaluate(state, _anchor, _seq):
        ender = ender_item_counts()
        inv = inventory_counts()
        inv_count_diamonds = inv.get("minecraft:diamond", 0)
        inventory_diamond_blocks = inv.get("minecraft:diamond_block", 0)
        stored_diamonds = ender.get("minecraft:diamond", 0) + 9 * ender.get("minecraft:diamond_block", 0)
        diamonds = inv_count_diamonds + 9 * inventory_diamond_blocks + stored_diamonds
        return {
            "pass": diamonds >= 1 and state["deaths"] == 0 and state["minY"] >= MIN_SAFE_Y_OVERWORLD
            and (not state["foodBelowThreshold"] or state["eatingSeen"]),
            "diamondsInventory": inv_count_diamonds,
            "diamondBlocksInventory": inventory_diamond_blocks,
            "diamondsEnderChest": stored_diamonds,
            "diamondsCollected": diamonds,
            "eatingRequired": state["foodBelowThreshold"],
        }

    return execute_phase(
        "comp-diamond-fortune",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=common_inventory(pick("fortune", 1.0)),
        ender_slots={0: shulker(), 1: shulker()},
        settings=base_settings_for_phase(
            ore_types=DIAMOND_ORE_TYPES, silk_touch=False, auto_mending=True, auto_eat=True, auto_store=True
        ),
        setup=setup,
        evaluate=evaluate,
    )


def phase_comp_diamond_silk(duration, speed):
    def setup(_anchor):
        pass

    def evaluate(state, _anchor, _seq):
        ender = ender_item_counts()
        inv = inventory_counts()
        collected = sum(inv.get(item_id, 0) + ender.get(item_id, 0) for item_id in DIAMOND_TARGETS)
        return {
            "pass": collected >= 1,
            "oreItemsInventory": sum(inv.get(item_id, 0) for item_id in DIAMOND_TARGETS),
            "oreItemsEnderChest": sum(ender.get(item_id, 0) for item_id in DIAMOND_TARGETS),
            "oreItemsCollected": collected,
        }

    return execute_phase(
        "comp-diamond-silk",
        duration=duration,
        speed=speed,
        dimension="overworld",
        y=-59,
        loadout=common_inventory(pick("silk", 1.0), pick("fortune", 1.0)),
        ender_slots={0: shulker(), 1: shulker()},
        settings=base_settings_for_phase(
            ore_types=DIAMOND_ORE_TYPES, silk_touch=True, auto_mending=True, auto_eat=True, auto_store=True
        ),
        setup=setup,
        evaluate=evaluate,
    )


def phase_comp_debris_nether(duration, speed):
    def setup(_anchor):
        pass

    def evaluate(state, _anchor, _seq):
        ender = ender_item_counts()
        inv = inventory_counts()
        debris = inv.get("minecraft:ancient_debris", 0) + ender.get("minecraft:ancient_debris", 0)
        quartz = inv.get("minecraft:quartz", 0) + ender.get("minecraft:quartz", 0)
        quartz_blocks = inv.get("minecraft:quartz_block", 0) + ender.get("minecraft:quartz_block", 0)
        return {
            "pass": debris >= 1 and state["deaths"] == 0 and state["minY"] >= MIN_SAFE_Y_NETHER,
            "ancientDebrisInventory": inv.get("minecraft:ancient_debris", 0),
            "ancientDebrisEnderChest": ender.get("minecraft:ancient_debris", 0),
            "ancientDebrisCollected": debris,
            "quartz": quartz,
            "quartzBlock": quartz_blocks,
        }

    return execute_phase(
        "comp-debris-nether",
        duration=duration,
        speed=speed,
        dimension="nether",
        y=5,
        loadout=common_inventory(pick("fortune", 1.0)),
        ender_slots={0: shulker(), 1: shulker()},
        settings=base_settings_for_phase(
            ore_types=["NETHERITE"], silk_touch=False, auto_mending=True, auto_eat=True, auto_store=True
        ),
        setup=setup,
        evaluate=evaluate,
    )


PHASES = {
    "basic-mending": phase_basic_mending,
    "basic-xp-bottle": phase_basic_xp_bottle,
    "basic-bedrock": phase_basic_bedrock,
    "basic-storage": phase_basic_storage,
    "basic-full-inventory": phase_basic_full_inventory,
    "basic-eating": phase_basic_eating,
    "basic-food-supply": phase_basic_food_supply,
    "comp-diamond-fortune": phase_comp_diamond_fortune,
    "comp-diamond-silk": phase_comp_diamond_silk,
    "comp-debris-nether": phase_comp_debris_nether,
}


def main():
    parser = argparse.ArgumentParser(description="Run the InfMiner MCP scenarios against the Minecraft dev client.")
    add_kit_path_arg(parser)
    parser.add_argument("--phase", choices=list(PHASES) + ["all"], default="all")
    parser.add_argument("--duration", "--timeout", dest="duration", type=float, default=60,
                        help="real seconds to run each phase (default: 60; --timeout is an alias)")
    parser.add_argument("--speed", type=int, choices=range(1, 21), default=1,
                        help="server /tick rate and client Timer multiplier (default 1)")
    parser.add_argument("--corner", type=int, nargs=2, default=[200000, 200000], metavar=("X", "Z"),
                        help="spreadplayers center; phase centers advance 2000 blocks (default: 200000 200000)")
    args = parser.parse_args()
    if args.duration <= 0:
        parser.error("--duration must be greater than zero")
    global corner
    corner = list(args.corner)
    results = []
    try:
        c.wait_ready(timeout=60)
        ensure_world()
        selected = PHASE_ORDER if args.phase == "all" else [args.phase]
        for name in selected:
            results.append(PHASES[name](args.duration, args.speed))
        if selected and selected[-1] == "comp-debris-nether":
            cmd("/execute in minecraft:overworld run tp @s ~ -59 ~", wait=1000)
            time.sleep(2)
    except Exception as exc:  # noqa: BLE001 - retain final trace and clean up if setup itself fails
        log("SCRIPT ERROR", repr(exc))
        if args.phase in PHASES and not results:
            results.append({"phase": args.phase, "pass": False, "error": repr(exc)})
    finally:
        try:
            disable_module()
        except Exception as exc:  # noqa: BLE001
            log("final disable error", repr(exc))
        try:
            cmd("/tick rate 20")
        except Exception as exc:  # noqa: BLE001
            log("final tick-rate error", repr(exc))
        log("SUMMARY", json.dumps([{key: result.get(key) for key in ("phase", "pass", "error")} for result in results]))
        (LOG_DIR / (Path(__file__).stem + ".log")).write_text("\n".join(log_lines), encoding="utf-8")


if __name__ == "__main__":
    main()
