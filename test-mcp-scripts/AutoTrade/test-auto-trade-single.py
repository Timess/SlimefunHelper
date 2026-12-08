#!/usr/bin/env python3
# Test flow: AutoTrade test (1) - non-automated trading. Opening a listed villager's trade screen by hand must make
#            AutoTrade trade every matching offer in one batch (select -> shift output -> shift inputs), honour the
#            "skip raised price" option, ignore professions that are not in the list, record the villager's trade time
#            and close the screen when auto-close is on.
#   Setup: Fabric dev client with controller-mcp + JsRunner (enableExecuteJs=true), local world with cheats
#          (default save "villager-test"), player in survival on flat ground. AutoTrade: enable=true,
#          automation-enable=false, trades=default (cleric -> experience_bottle), buy-goods=true,
#          sell-goods=false, skip-raised-price=true, auto-close=true. (Settings are saved and restored.)
#   Steps: 1. Clear inventory, give 128 emeralds + 64 glass bottles.
#          2. Summon a master (level 5) cleric "sfh-cleric" 2 blocks east (NoAI) with offers:
#             [0] emerald x1 -> experience_bottle, uses 12/12 (disabled / used up, must be skipped)
#             [1] emerald x3 -> experience_bottle (maxUses 12)
#             [2] emerald x2 + glass_bottle x1 -> experience_bottle (maxUses 12, second buy item)
#             [3] emerald x3 -> experience_bottle with demand 50 (raised price, must be skipped)
#             [4] emerald x1 -> redstone (not in list, must be skipped)
#          3. Start a packetdebug capture of outgoing select_trade packets, interactEntity on the cleric (vanilla
#             right click, like a player), wait for the trades, stop the capture.
#          4. Summon a farmer "sfh-farmer" 2 blocks west with emerald x1 -> experience_bottle, interact, wait 2 s.
#   Pass:  after 3: select_trade sent exactly for offers [1, 2] (never 0 = used-up), 24 experience bottles,
#          emeralds 128-36-24=68, glass bottles 52, no redstone, merchant inputs returned, screen closed,
#          AutoTrade has a trade time for the cleric (getTradeTime), and inventoryBusy is false;
#          after 4: inventory unchanged, farmer screen still open (not in list -> untouched), no trade time.
#   Fail:  any count differs, a skipped offer was traded, or a wait times out (10 s).
#   Output: test-mcp-scripts/logs/test-auto-trade-single.log by default (override with --out).
# Usage: python test-mcp-scripts/AutoTrade/test-auto-trade-single.py --kit-path <kit-path> [--url URL] [--world NAME] [--out FILE]

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import DEFAULT_URL, McpClient, McpToolError  # noqa: E402

SESSION = "sfh-test-auto-trade-single"
DEFAULT_WORLD = "villager-test"
MODULE_EXPR = "Java.type('me.matl114.hacks.SurvivalTasks').getAutoTrade()"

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


def screen_name(client: McpClient) -> str:
    return str(js(client, "mc.currentScreen == null ? 'null' : mc.currentScreen.getClass().getSimpleName()"))


def find_uuid(client: McpClient, name: str) -> str | None:
    return js(
        client,
        "var r = null; for (var e of mc.world.getEntities()) {"
        f" if (e.hasCustomName() && e.getCustomName().getString() == '{name}') r = e.getUuidAsString(); }} r",
    )


def trade_time(client: McpClient, name: str) -> str | None:
    return js(
        client,
        f"var m = {MODULE_EXPR}; var r = null; for (var e of mc.world.getEntities()) {{"
        f" if (e.hasCustomName() && e.getCustomName().getString() == '{name}') r = m.getTradeTime(e); }}"
        " r == null ? null : String(r)",
    )


def wait_until(pred, timeout: float = 10.0, interval: float = 0.2) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(interval)
    return bool(pred())


def selected_trades(capture: dict) -> list[int]:
    """Trade indices (SelectMerchantTradeC2SPacket.tradeId) of the captured select_trade packets, in send order."""
    return [
        p["fields"]["tradeId"]
        for p in capture.get("packets", [])
        if p.get("kind") == "packet" and p.get("direction") == "out" and p.get("nativeResource") == "select_trade"
    ]


def offer(buy: str, n: int, sell: str, uses: int = 12, demand: int = 0,
          buy_b: tuple[str, int] | None = None, used: int = 0) -> str:
    b = f',buyB:{{id:"{buy_b[0]}",count:{buy_b[1]}}}' if buy_b else ""
    return (
        f'{{buy:{{id:"{buy}",count:{n}}}{b},sell:{{id:"{sell}",count:1}},maxUses:{uses},uses:{used},'
        f'rewardExp:0b,priceMultiplier:0.05f,demand:{demand},specialPrice:0,xp:1}}'
    )


def summon(client: McpClient, name: str, profession: str, offers: list[str], dx: int) -> None:
    cmd(client, f"kill @e[type=villager,name={name}]")
    cmd(
        client,
        f'summon villager ~{dx} ~ ~ {{NoAI:1b,Silent:1b,Invulnerable:1b,PersistenceRequired:1b,CustomName:"{name}",'
        f'VillagerData:{{profession:"minecraft:{profession}",level:5,type:"minecraft:plains"}},Xp:250,'
        f'Offers:{{Recipes:[{",".join(offers)}]}}}}',
    )


def close_screen(client: McpClient) -> None:
    js(client, "if (mc.currentScreen != null) mc.player.closeHandledScreen(); true")
    time.sleep(0.3)


def snapshot_and_configure_autotrade(client: McpClient) -> str:
    return str(
        js(
            client,
            f"var m = {MODULE_EXPR};"
            "sfhAutoTradeSnapshot = {"
            " enable: Boolean(m.enable.get()),"
            " automationEnable: Boolean(m.automationEnable.get()),"
            " autoClose: Boolean(m.autoClose.get()),"
            " skipRaisedPrice: Boolean(m.skipRaisedPrice.get()),"
            " buyGoods: Boolean(m.buyGoods.get()),"
            " sellGoods: Boolean(m.sellGoods.get()),"
            " trades: m.trades.get()"
            "};"
            "m.trades.resetValue();"
            "m.enable.set(true);"
            "m.automationEnable.set(false);"
            "m.autoClose.set(true);"
            "m.skipRaisedPrice.set(true);"
            "m.buyGoods.set(true);"
            "m.sellGoods.set(false);"
            "String(m.trades.get().entryList())",
        )
    )


def restore_autotrade(client: McpClient) -> None:
    js(
        client,
        f"if (typeof sfhAutoTradeSnapshot !== 'undefined') {{"
        f" var m = {MODULE_EXPR};"
        " m.trades.set(sfhAutoTradeSnapshot.trades);"
        " m.sellGoods.set(sfhAutoTradeSnapshot.sellGoods);"
        " m.buyGoods.set(sfhAutoTradeSnapshot.buyGoods);"
        " m.skipRaisedPrice.set(sfhAutoTradeSnapshot.skipRaisedPrice);"
        " m.autoClose.set(sfhAutoTradeSnapshot.autoClose);"
        " m.automationEnable.set(sfhAutoTradeSnapshot.automationEnable);"
        " m.enable.set(sfhAutoTradeSnapshot.enable);"
        "}"
        "true",
    )


def run_tests(client: McpClient, world_name: str) -> list[dict]:
    results: list[dict] = []
    settings_saved = False
    packet_capture_active = False

    def check(name: str, ok: bool, detail: str) -> None:
        entry = {"check": name, "pass": bool(ok), "detail": detail}
        results.append(entry)
        log("PASS" if ok else "FAIL", name, "-", detail)
        log("RESULT", json.dumps(entry, ensure_ascii=False))

    try:
        ensure_world(client, world_name)
        close_screen(client)
        cmd(client, "gamemode survival")
        cmd(client, "kill @e[type=item]")
        cmd(client, "clear @s")
        cmd(client, "time set day")

        trade_list = snapshot_and_configure_autotrade(client)
        settings_saved = True
        log("trade list:", trade_list)

        cmd(client, "give @s minecraft:emerald 128")
        cmd(client, "give @s minecraft:glass_bottle 64")
        time.sleep(0.5)

        # --- case 1: listed cleric
        summon(
            client,
            "sfh-cleric",
            "cleric",
            [
                offer("minecraft:emerald", 1, "minecraft:experience_bottle", used=12),
                offer("minecraft:emerald", 3, "minecraft:experience_bottle"),
                offer("minecraft:emerald", 2, "minecraft:experience_bottle", buy_b=("minecraft:glass_bottle", 1)),
                offer("minecraft:emerald", 3, "minecraft:experience_bottle", demand=50),
                offer("minecraft:emerald", 1, "minecraft:redstone"),
            ],
            2,
        )
        time.sleep(1.0)
        uuid = find_uuid(client, "sfh-cleric")
        if uuid is None:
            raise RuntimeError("sfh-cleric not found after summon")

        client.call("packetdebug", action="start", types=["out"], regex="^select_trade$", includeFields=True)
        packet_capture_active = True
        try:
            client.call("action", type="interactEntity", uuid=uuid, vanilla=True)
            wait_until(lambda: count_item(client, "minecraft:experience_bottle") >= 24, timeout=10.0)
            wait_until(lambda: screen_name(client) == "null", timeout=5.0)
            time.sleep(0.5)
        finally:
            capture = client.call("packetdebug", action="stop")
            packet_capture_active = False

        selected = selected_trades(capture)
        check("used-up offer skipped", selected == [1, 2], f"selected offers={selected} (expect [1, 2]; 0 is used up)")
        bottles = count_item(client, "minecraft:experience_bottle")
        emeralds = count_item(client, "minecraft:emerald")
        glass = count_item(client, "minecraft:glass_bottle")
        redstone = count_item(client, "minecraft:redstone")
        check("cleric bottles", bottles == 24, f"experience_bottle={bottles} (expect 24)")
        check("cleric emeralds", emeralds == 68, f"emerald={emeralds} (expect 68; raised offer would cost 10 each)")
        check("cleric glass bottles", glass == 52, f"glass_bottle={glass} (expect 52)")
        check("unlisted offer skipped", redstone == 0, f"redstone={redstone} (expect 0)")
        scr = screen_name(client)
        check("auto close", scr == "null", f"screen={scr}")
        ts = trade_time(client, "sfh-cleric")
        check("cleric trade time", ts is not None and abs(int(ts) - time.time() * 1000) < 60000, f"trade_time={ts}")
        check("inventory busy cleared", js(client, f"{MODULE_EXPR}.isInventoryBusy()") is False, "inventoryBusy flag after batch")

        # --- case 2: profession not in list
        before = (count_item(client, "minecraft:experience_bottle"), count_item(client, "minecraft:emerald"))
        summon(client, "sfh-farmer", "farmer", [offer("minecraft:emerald", 1, "minecraft:experience_bottle")], -2)
        time.sleep(1.0)
        fuuid = find_uuid(client, "sfh-farmer")
        if fuuid is None:
            raise RuntimeError("sfh-farmer not found after summon")
        client.call("action", type="interactEntity", uuid=fuuid, vanilla=True)
        wait_until(lambda: screen_name(client) == "MerchantScreen", timeout=5.0)
        time.sleep(2.0)
        after = (count_item(client, "minecraft:experience_bottle"), count_item(client, "minecraft:emerald"))
        check("farmer untouched", before == after, f"before={before} after={after}")
        scr_farmer = screen_name(client)
        check("farmer screen kept", scr_farmer == "MerchantScreen", f"screen={scr_farmer}")
        ts_farmer = trade_time(client, "sfh-farmer")
        check("farmer no trade time", ts_farmer is None, f"trade_time={ts_farmer}")
    finally:
        if packet_capture_active:
            try:
                client.call("packetdebug", action="stop")
            except Exception as exc:  # noqa: BLE001
                log("cleanup packetdebug error:", repr(exc))
        try:
            close_screen(client)
        except Exception as exc:  # noqa: BLE001
            log("cleanup close_screen error:", repr(exc))
        try:
            cmd(client, "kill @e[type=villager,name=sfh-cleric]")
            cmd(client, "kill @e[type=villager,name=sfh-farmer]")
        except Exception as exc:  # noqa: BLE001
            log("cleanup villager error:", repr(exc))
        if settings_saved:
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
    parser = argparse.ArgumentParser(description="Run AutoTrade single-open non-automated controller-MCP checks.")
    add_kit_path_arg(parser)
    parser.add_argument("--url", default=DEFAULT_URL, help="controller-mcp URL (default: CONTROLLER_MCP_URL)")
    parser.add_argument("--world", default=DEFAULT_WORLD, help=f"local save to join when not in a world (default: {DEFAULT_WORLD})")
    parser.add_argument("--out", default=str(LOG_DIR / (Path(__file__).stem + ".log")), help="output log file path")
    args = parser.parse_args()

    client = McpClient(url=args.url)
    results: list[dict] = []
    exit_code = 0
    try:
        client.wait_ready(timeout=60)
        results = run_tests(client, args.world)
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
