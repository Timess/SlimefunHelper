#!/usr/bin/env python3
# Test flow: Verify AutoOpenScreen opens nearby containers or places a requested container.
#   Setup: Ready Fabric dev client, local singleplayer world with cheats, JsRunner, and
#          enableExecuteJs=true in run/config/controller-mcp.json; default Interact settings.
#   Steps: 1. Test existing and placed ender chests.  2. Test a shulker selected in hotbar slot 0.
#          3. Test existing and placed crafting tables.  4. Submit crafting then ender requests while busy.
#   Pass: Each request opens the expected handler, required placed blocks are nearby, and sequence order is observed.
#   Fail: A request is rejected, times out after 5 seconds, opens the wrong handler, or places no block.

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient  # noqa: E402

from sfh_test_common import (  # noqa: E402
    add_common_arguments,
    cleanup_client,
    cmd,
    close_screen,
    diagnostic,
    ensure_in_world,
    execute_js_enabled,
    has_block_near,
    js,
    make_client,
    prepare_case,
    screen_handler_class,
    wait_until,
)

ENDER_HANDLER = "GenericContainerScreenHandler"
SHULKER_HANDLER = "ShulkerBoxScreenHandler"
CRAFTING_HANDLER = "CraftingScreenHandler"


def request_action(client: McpClient, class_name: str, method: str) -> bool:
    value = js(
        client,
        "Java.type('me.matl114.hacks.modules.inv.AutoOpenScreen').INSTANCE."
        f"{method}()",
    )
    if value is not True:
        raise RuntimeError(f"AutoOpenScreen.{method}() did not submit a request: {value!r}")
    return wait_until(lambda: screen_handler_class(client) == class_name, timeout_s=5, interval_s=0.1)


def ender_existing(client: McpClient) -> tuple[bool, str]:
    cmd(client, "/setblock ~2 ~ ~ minecraft:ender_chest")
    opened = request_action(client, ENDER_HANDLER, "requestEnderChest")
    return opened, f"expected {ENDER_HANDLER}; observed {screen_handler_class(client)}"


def ender_place(client: McpClient) -> tuple[bool, str]:
    cmd(client, "/give @s minecraft:ender_chest 1")
    opened = request_action(client, ENDER_HANDLER, "requestEnderChest")
    placed = has_block_near(client, "minecraft:ender_chest", radius=5)
    observed = screen_handler_class(client)
    return opened and placed, f"expected {ENDER_HANDLER} and nearby ender chest; observed {observed}, placed={placed}"


def shulker_hand(client: McpClient) -> tuple[bool, str]:
    cmd(client, "/item replace entity @s hotbar.0 with minecraft:shulker_box 1")
    js(client, "mc.player.getInventory().setSelectedSlot(0)")
    opened = request_action(client, SHULKER_HANDLER, "requestSelectedShulker")
    placed = has_block_near(client, "minecraft:shulker_box", radius=5)
    observed = screen_handler_class(client)
    return opened and placed, f"expected {SHULKER_HANDLER} and nearby shulker; observed {observed}, placed={placed}"


# crafting table support: 待写/new
def crafting_existing(client: McpClient) -> tuple[bool, str]:
    cmd(client, "/setblock ~2 ~ ~ minecraft:crafting_table")
    opened = request_action(client, CRAFTING_HANDLER, "requestCraftingTable")
    return opened, f"expected {CRAFTING_HANDLER}; observed {screen_handler_class(client)}"


# crafting table support: 待写/new
def crafting_place(client: McpClient) -> tuple[bool, str]:
    cmd(client, "/give @s minecraft:crafting_table 1")
    opened = request_action(client, CRAFTING_HANDLER, "requestCraftingTable")
    placed = has_block_near(client, "minecraft:crafting_table", radius=5)
    observed = screen_handler_class(client)
    return opened and placed, f"expected {CRAFTING_HANDLER} and nearby crafting table; observed {observed}, placed={placed}"


# crafting table support: 待写/new
BUSY_SESSION = "sfh-auto-open-screen-busy"


def busy_sequence(client: McpClient) -> tuple[bool, str]:
    # The second screen replaces the first within a tick, faster than any polling, so the order is recorded by the
    # managers' postOpen callbacks into a Java list kept in the system properties between execute_js calls.
    cmd(client, "/setblock ~2 ~ ~ minecraft:crafting_table")
    cmd(client, "/setblock ~4 ~ ~ minecraft:ender_chest")
    accepted = js(
        client,
        "var L = new (Java.type('java.util.concurrent.CopyOnWriteArrayList'))();"
        "Java.type('java.lang.System').getProperties().put('sfh.test.open-order', L);"
        "var a = Java.type('me.matl114.hacks.modules.inv.AutoOpenScreen').INSTANCE;"
        "a.getEnderChestManager().placeOrOpen(false, null, null,"
        " function(h) { L.add('ender:' + (h == null ? 'null' : h.getClass().getSimpleName())); });"
        "a.getCraftingTableManager().placeOrOpen(false, null, null,"
        " function(h) { L.add('crafting:' + (h == null ? 'null' : h.getClass().getSimpleName())); });"
        "true",
        session=BUSY_SESSION,
    )
    if accepted is not True:
        return False, f"requests should submit; got {accepted!r}"
    read_order = (
        "var L = Java.type('java.lang.System').getProperties().get('sfh.test.open-order');"
        "var r = []; for (var i = 0; i < L.size(); i++) r.push(String(L.get(i))); r"
    )
    observed: list[str] = []

    def done() -> bool:
        observed[:] = js(client, read_order, session=BUSY_SESSION) or []
        return len(observed) >= 2

    wait_until(done, timeout_s=5, interval_s=0.1)
    # ender chest was submitted first, but AutoOpenScreen runs crafting table before ender chest
    expected = [f"crafting:{CRAFTING_HANDLER}", f"ender:{ENDER_HANDLER}"]
    final = screen_handler_class(client)
    try:
        client.call("execute_js", action="close", session=BUSY_SESSION)
    except Exception:
        pass
    return observed == expected and final == ENDER_HANDLER, (
        f"observed callback order={observed}; expected {expected}; final screen={final}"
    )


def run_case(client: McpClient, name: str, action: Callable[[McpClient], tuple[bool, str]]) -> bool:
    try:
        prepare_case(client)
        passed, detail = action(client)
        if passed:
            print(f"PASS {name}: {detail}")
            return True
        print(f"FAIL {name}: {detail}; {diagnostic(client)}")
        return False
    except Exception as exc:
        print(f"FAIL {name}: {exc}; {diagnostic(client)}")
        return False
    finally:
        cleanup_client(client)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run AutoOpenScreen controller-mcp cases")
    add_common_arguments(parser)
    add_kit_path_arg(parser)
    args = parser.parse_args()
    client: McpClient | None = None
    failures = 0
    try:
        client = make_client(args.url)
        client.wait_ready(timeout=60)
        if not execute_js_enabled():
            reason = (
                'execute_js is disabled; set "enableExecuteJs": true in '
                "run/config/controller-mcp.json and restart the client"
            )
            for name in (
                "ender-existing",
                "ender-place",
                "shulker-hand",
                "crafting-existing",
                "crafting-place",
                "busy-sequence",
            ):
                print(f"SKIP {name}: {reason}")
            return 0

        selected_world = ensure_in_world(client, args.world)
        print(f"World: {selected_world or 'already connected'}")
        cases = [
            ("ender-existing", ender_existing),
            ("ender-place", ender_place),
            ("shulker-hand", shulker_hand),
            ("crafting-existing", crafting_existing),
            ("crafting-place", crafting_place),
            ("busy-sequence", busy_sequence),
        ]
        failures = sum(not run_case(client, name, action) for name, action in cases)
    except Exception as exc:
        print(f"FAIL setup: {exc}")
        failures = 1
    finally:
        if client is not None:
            cleanup_client(client)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
