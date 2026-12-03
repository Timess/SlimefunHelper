#!/usr/bin/env python3
# Test flow: Compare KitReplenish packet ordering with and without zero-tick supply.
#   Setup: Ready Fabric dev client in a local world with cheats and controller-mcp enabled.
#   Steps: 1. Save zero-tick-supply, then run zero-tick and normal cases with the setting toggled.
#          2. Prepare the area, build/request a 27-totem kit, give its 27-totem shulker, and
#             capture serverbound play packets around `kit start`.
#          3. Group by outbound movement markers (move_player_*, player_input, client_tick_end);
#             packetdebug has no per-packet client tick number. Save each raw capture in test-mcp-scripts/logs/.
#   Pass: 27 totems arrive; zero-tick: place + open interacts and all replenish clicks in one tick;
#         normal: interacts first, replenish clicks in a later tick. Post-reorder clicks (~10 ticks
#         later, KitReplenish post actions) are listed but not judged. Fail otherwise.

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sfh_test_common import (  # noqa: E402
    McpClient,
    add_common_arguments,
    cleanup_client,
    cmd,
    count_item,
    ensure_in_world,
    make_client,
    prepare_case,
    sfh_cmd,
    wait_until,
)

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

TOTEM_ID = "minecraft:totem_of_undying"
MAIN_INVENTORY_SLOTS = range(9, 36)
ZERO_TICK_SETTING = (
    "slimefunhelper:Inv.KitReplenish.settings.auto-inv.replenish.zero-tick-supply"
)
PACKET_REGEX = (
    r"^(?:player_interact_block|use_item_on|container_click|container_close|close_container|"
    r"player_action|use_item|move_player_.*|player_input|client_tick_end)$"
)
INTERACT_NAMES = {"player_interact_block", "use_item_on"}
CLICK_NAMES = {"container_click"}
TICK_MARKER_NAMES = {"player_input", "client_tick_end"}


def totem_shulker_stack() -> str:
    entries = ",".join(
        f'{{slot:{slot},item:{{id:"{TOTEM_ID}",count:1}}}}' for slot in range(27)
    )
    return f"minecraft:shulker_box[container=[{entries}]]"


def unique_kit_name() -> str:
    return "mcp_totem_packet_order_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def build_kit(client: McpClient, name: str) -> None:
    for slot in range(27):
        cmd(client, f"/item replace entity @s inventory.{slot} with {TOTEM_ID} 1")
    imported = sfh_cmd(client, f"kit import {name}")
    if imported.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle kit import: {imported}")
    requested = sfh_cmd(client, f"kit request {name}")
    if requested.get("handled") is False:
        raise RuntimeError(f"SlimefunHelper did not handle kit request: {requested}")


def find_setting(value: Any, key: str) -> bool | None:
    if isinstance(value, dict):
        for name, nested in value.items():
            if name == key:
                return nested if isinstance(nested, bool) else None
            found = find_setting(nested, key)
            if found is not None:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_setting(nested, key)
            if found is not None:
                return found
    return None


def get_zero_tick_setting(client: McpClient) -> bool:
    result = client.call("config", request="GET_CONFIG", payload={})
    value = find_setting(result.get("payload", result), "zero-tick-supply")
    if value is None:
        raise RuntimeError("GET_CONFIG did not return a boolean zero-tick-supply value")
    return value


def set_zero_tick_setting(client: McpClient, value: bool) -> None:
    client.call("config", request="MODIFY_CONFIG", payload={ZERO_TICK_SETTING: value})


def packet_entries(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        entries: list[dict[str, Any]] = []
        for nested in value:
            if isinstance(nested, dict) and (
                nested.get("kind") == "packet" or nested.get("nativeResource")
            ):
                entries.append(nested)
            else:
                entries.extend(packet_entries(nested))
        return entries
    if isinstance(value, dict):
        for key in ("entries", "packets", "capture", "result", "data"):
            if key in value:
                entries = packet_entries(value[key])
                if entries:
                    return entries
        if value.get("kind") == "packet" or value.get("nativeResource"):
            return [value]
    return []


def packet_name(packet: dict[str, Any]) -> str:
    raw_name = packet.get("nativeResource") or packet.get("resource") or packet.get("name") or "unknown"
    return str(raw_name).rsplit(":", 1)[-1]


def serverbound_play_packets(capture: Any) -> list[dict[str, Any]]:
    return [
        packet
        for packet in packet_entries(capture)
        if str(packet.get("direction", "")).lower() in {"out", "serverbound"}
        and str(packet.get("state", "")).lower() == "play"
    ]


def is_tick_marker(packet: dict[str, Any]) -> bool:
    name = packet_name(packet)
    return name.startswith("move_player_") or name in TICK_MARKER_NAMES


def group_by_tick(packets: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    # Movement packets close the current relative tick bucket; the next packet starts the next bucket.
    groups: list[list[dict[str, Any]]] = [[]]
    for packet in packets:
        groups[-1].append(packet)
        if is_tick_marker(packet):
            groups.append([])
    if len(groups) > 1 and not groups[-1]:
        groups.pop()
    return groups


def field_value(fields: Any, *candidates: str) -> Any:
    if not isinstance(fields, dict):
        return None
    by_lower_name = {str(name).lower(): value for name, value in fields.items()}
    for candidate in candidates:
        if candidate.lower() in by_lower_name:
            return by_lower_name[candidate.lower()]
    return None


def key_fields(packet: dict[str, Any]) -> dict[str, Any]:
    name = packet_name(packet)
    fields = packet.get("fields", {})
    if name in INTERACT_NAMES:
        candidates = (("sequence", ("sequence", "seq")),)
    elif name in CLICK_NAMES:
        candidates = (
            ("syncId", ("syncId", "sync_id")),
            ("slot", ("slot",)),
            ("button", ("button",)),
            ("action", ("action", "actionType", "action_type")),
        )
    else:
        candidates = (
            ("syncId", ("syncId", "sync_id")),
            ("action", ("action", "actionType", "action_type")),
            ("sequence", ("sequence", "seq")),
            ("slot", ("slot",)),
            ("button", ("button",)),
        )
    return {
        label: value
        for label, names in candidates
        if (value := field_value(fields, *names)) is not None
    }


def format_packet(packet: dict[str, Any]) -> str:
    name = packet_name(packet)
    suffix = " [tick marker]" if is_tick_marker(packet) else ""
    fields = key_fields(packet)
    detail = json.dumps(fields, ensure_ascii=False, sort_keys=True) if fields else "{}"
    return f"{name}{suffix} {detail}"


def print_tick_table(groups: list[list[dict[str, Any]]]) -> dict[int, int]:
    packet_ticks: dict[int, int] = {}
    print("  tick | packets")
    print("  -----+--------")
    for tick, group in enumerate(groups):
        for packet in group:
            packet_ticks[id(packet)] = tick
        detail = "; ".join(format_packet(packet) for packet in group) or "(no packets)"
        print(f"  {tick:>4} | {detail}")
    return packet_ticks


def evaluate_mode(
    mode: str,
    packets: list[dict[str, Any]],
    packet_ticks: dict[int, int],
    reached_target: bool,
) -> tuple[bool, str]:
    interactions = [packet for packet in packets if packet_name(packet) in INTERACT_NAMES]
    clicks = [packet for packet in packets if packet_name(packet) in CLICK_NAMES]
    marker_count = sum(is_tick_marker(packet) for packet in packets)
    interaction_ticks = [packet_ticks[id(packet)] for packet in interactions]
    click_ticks = [packet_ticks[id(packet)] for packet in clicks]
    enough_packets = len(interactions) >= 2 and bool(clicks)
    can_compare_ticks = marker_count > 0

    # Only the first click tick is the box replenish. KitReplenish's post-actions stage re-sorts the inventory
    # ~10 ticks later (timerPostResortInventory); those clicks are reported separately, not judged.
    replenish_tick = min(click_ticks) if click_ticks else None
    post_reorder_ticks = sorted({tick for tick in click_ticks if tick != replenish_tick})
    if mode == "zero-tick":
        order_matches = replenish_tick is not None and set(interaction_ticks) == {replenish_tick}
        expectation = "placing/opening interacts and the replenish clicks share one tick"
    else:
        order_matches = bool(interaction_ticks) and replenish_tick is not None and max(interaction_ticks) < replenish_tick
        expectation = "interacts and replenish clicks are in separate ticks (clicks after the screen opened)"
    passed = reached_target and enough_packets and can_compare_ticks and order_matches
    detail = (
        f"{expectation}; interaction ticks={interaction_ticks}, replenish click tick={replenish_tick} "
        f"({click_ticks.count(replenish_tick)} clicks), post-reorder click ticks={post_reorder_ticks}, "
        f"movement markers={marker_count}, 27 totems={reached_target}"
    )
    return passed, detail


def save_capture(mode: str, capture: Any) -> Path:
    output_dir = LOG_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output_path = output_dir / f"kit-replenish-packet-order-{timestamp}-{mode}.json"
    output_path.write_text(json.dumps(capture, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    return output_path


def run_mode(client: McpClient, mode: str) -> bool:
    prepare_case(client)
    name = unique_kit_name()
    build_kit(client, name)
    cmd(client, "/clear")
    cmd(client, f"/give @s {totem_shulker_stack()} 1")

    client.call(
        "packetdebug",
        action="start",
        types=["out"],
        regex=PACKET_REGEX,
        maxPackets=5000,
        includeFields=True,
    )
    capture_started = True
    capture: Any = None
    try:
        started = sfh_cmd(client, "kit start")
        if started.get("handled") is False:
            raise RuntimeError(f"SlimefunHelper did not handle kit start: {started}")
        reached_target = wait_until(
            lambda: count_item(client, TOTEM_ID, MAIN_INVENTORY_SLOTS) >= 27,
            timeout_s=15,
            interval_s=0.25,
        )
    finally:
        if capture_started:
            capture = client.call("packetdebug", action="stop")
            print(f"Raw capture: {save_capture(mode, capture)}")

    packets = serverbound_play_packets(capture)
    groups = group_by_tick(packets)
    packet_ticks = print_tick_table(groups)
    passed, detail = evaluate_mode(mode, packets, packet_ticks, reached_target)
    print(f"{'PASS' if passed else 'FAIL'} {mode}: {detail}")
    cleanup_client(client)
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare KitReplenish packet order across supply modes")
    add_common_arguments(parser)
    args = parser.parse_args()
    client: McpClient | None = None
    original_setting: bool | None = None
    failures = 0
    try:
        client = make_client(args.url)
        client.wait_ready(timeout=60)
        selected_world = ensure_in_world(client, args.world)
        print(f"World: {selected_world or 'already connected'}")
        original_setting = get_zero_tick_setting(client)
        print(
            "Tick grouping: each captured move_player_*, player_input, or client_tick_end packet "
            "closes a relative tick bucket; packetdebug reports no per-packet client tick number."
        )

        for mode, enabled in (("zero-tick", True), ("normal", False)):
            try:
                set_zero_tick_setting(client, enabled)
                if not run_mode(client, mode):
                    failures += 1
            except Exception as exc:
                print(f"FAIL {mode}: {exc}")
                failures += 1
    except Exception as exc:
        print(f"FAIL setup: {exc}")
        failures += 1
    finally:
        if client is not None and original_setting is not None:
            try:
                set_zero_tick_setting(client, original_setting)
                print(f"restored zero-tick-supply={original_setting}")
            except Exception as exc:
                print(f"FAIL restoring zero-tick-supply={original_setting}: {exc}")
                failures += 1
        if client is not None:
            cleanup_client(client)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
