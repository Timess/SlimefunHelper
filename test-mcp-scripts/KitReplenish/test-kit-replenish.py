#!/usr/bin/env python3
# Test flow: Verify KitReplenish can replenish a 27-slot totem kit from a shulker.
#   Setup: Ready Fabric dev client, local singleplayer world with cheats, default Interact settings.
#   Options: --enable-ender temporarily turns on KitReplenish enable-ender-replenish (restored afterwards).
#   Steps: 1. Import a kit from 27 main-inventory totems.  2. Request that kit and clear inventory.
#          3. Put a 27-totem shulker in the inventory, or in ender chest slot 0 for the second case.
#          4. Run kit start and inspect player slots 9-35.
#   Pass: 27 totems in slots 9-35 (ender case: 26 plus the one slot reserved for the shulker) within 15 s; fail with handler/chat evidence otherwise.

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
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
    count_item,
    diagnostic,
    ensure_in_world,
    inventory_layout,
    make_client,
    prepare_case,
    sfh_cmd,
    wait_until,
)

MAIN_INVENTORY_SLOTS = range(9, 36)
TOTEM_ID = "minecraft:totem_of_undying"
SHULKER_ITEM = "minecraft:shulker_box"


def totem_shulker_stack() -> str:
    entries = ",".join(
        f'{{slot:{slot},item:{{id:"{TOTEM_ID}",count:1}}}}' for slot in range(27)
    )
    return f"minecraft:shulker_box[container=[{entries}]]"


def unique_kit_name() -> str:
    return "mcp_totem_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def build_kit(client: McpClient, name: str) -> None:
    for slot in range(27):
        cmd(client, f"/item replace entity @s inventory.{slot} with {TOTEM_ID} 1")
    imported = sfh_cmd(client, f"kit import {name}")
    if imported.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle kit import: {imported}")
    requested = sfh_cmd(client, f"kit request {name}")
    if requested.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle kit request: {requested}")


def run_inventory_shulker(client: McpClient) -> tuple[bool, str]:
    name = unique_kit_name()
    build_kit(client, name)
    cmd(client, "/clear")
    cmd(client, f"/give @s {totem_shulker_stack()} 1")
    started = sfh_cmd(client, "kit start")
    if started.get("handled") is False:
        return False, f"kit start was not handled: {started}"

    reached_target = wait_until(
        lambda: count_item(client, TOTEM_ID, MAIN_INVENTORY_SLOTS) >= 27,
        timeout_s=15,
        interval_s=0.25,
    )
    layout = inventory_layout(client, TOTEM_ID, MAIN_INVENTORY_SLOTS)
    total = sum(layout.values())
    return reached_target, f"main inventory totems={total}; per-slot layout={layout}"


def find_ender_setting(value: object) -> bool | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if key == "enable-ender-replenish":
                return nested if isinstance(nested, bool) else None
            found = find_ender_setting(nested)
            if found is not None:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_ender_setting(nested)
            if found is not None:
                return found
    return None


def ender_replenish_enabled(client: McpClient) -> bool | None:
    result = client.call("config", request="GET_CONFIG", payload={})
    return find_ender_setting(result.get("payload", result))


ENDER_SETTING_KEY = "slimefunhelper:Inv.KitReplenish.settings.auto-inv.replenish.enable-ender-replenish"


def set_ender_replenish(client: McpClient, value: bool) -> None:
    client.call("config", request="MODIFY_CONFIG", payload={ENDER_SETTING_KEY: value})


def run_ender_shulker(client: McpClient) -> tuple[bool, str]:
    name = unique_kit_name()
    build_kit(client, name)
    cmd(client, "/clear")
    cmd(client, f"/item replace entity @s enderchest.0 with {totem_shulker_stack()} 1")
    cmd(client, "/item replace entity @s weapon.mainhand with minecraft:ender_chest 1")
    if count_item(client, SHULKER_ITEM) != 0:
        return False, "setup error: the player inventory contains a shulker box"
    started = sfh_cmd(client, "kit start")
    if started.get("handled") is False:
        return False, f"kit start was not handled: {started}"

    # The shulker taken out of the ender chest goes to the first empty player slot (main slot 9 here), and
    # KitReplenish keeps that slot empty for the shulker (leftEmptySlotForShulker), so 26 totems are expected.
    reached_target = wait_until(
        lambda: count_item(client, TOTEM_ID, MAIN_INVENTORY_SLOTS) >= 26,
        timeout_s=15,
        interval_s=0.25,
    )
    layout = inventory_layout(client, TOTEM_ID, MAIN_INVENTORY_SLOTS)
    total = sum(layout.values())
    empty = [slot for slot in MAIN_INVENTORY_SLOTS if slot not in layout]
    passed = reached_target and len(empty) <= 1
    return passed, f"main inventory totems={total}; reserved shulker slot(s)={empty}; per-slot layout={layout}"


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
    parser = argparse.ArgumentParser(description="Run KitReplenish controller-mcp cases")
    add_common_arguments(parser)
    add_kit_path_arg(parser)
    parser.add_argument(
        "--enable-ender",
        action="store_true",
        help="temporarily enable KitReplenish enable-ender-replenish for the ender case (restored afterwards)",
    )
    args = parser.parse_args()
    client: McpClient | None = None
    failures = 0
    try:
        client = make_client(args.url)
        client.wait_ready(timeout=60)
        selected_world = ensure_in_world(client, args.world)
        print(f"World: {selected_world or 'already connected'}")
        if not run_case(client, "totem-27", run_inventory_shulker):
            failures += 1
        ender_enabled = ender_replenish_enabled(client)
        if ender_enabled is False and args.enable_ender:
            # opt-in: enable the KitReplenish setting only for this case and restore it afterwards
            set_ender_replenish(client, True)
            try:
                if not run_case(client, "totem-27-ender", run_ender_shulker):
                    failures += 1
            finally:
                set_ender_replenish(client, False)
                print("restored enable-ender-replenish=false")
        elif ender_enabled is True:
            if not run_case(client, "totem-27-ender", run_ender_shulker):
                failures += 1
        else:
            reason = "enable-ender-replenish is false" if ender_enabled is False else "setting was not found in GET_CONFIG"
            print(f"SKIP totem-27-ender: {reason}; no settings were changed (pass --enable-ender to enable it temporarily)")
    except Exception as exc:
        print(f"FAIL setup: {exc}")
        failures = 1
    finally:
        if client is not None:
            cleanup_client(client)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
