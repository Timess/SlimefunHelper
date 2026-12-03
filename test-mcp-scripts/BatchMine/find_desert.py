# Test helper: find unmined start points deep inside large deserts, for the BatchMine desert speed test.
#   Why: hand-picked starts were often small deserts, near the ocean or already mined by an earlier run.
#   Setup: a local world with cheats on and the controller-mcp client connected (CONTROLLER_MCP_URL).
#   Steps: 1. coarse: from every point of a grid with --grid-step (default 10000) around --center, run
#             `/execute positioned X 64 Z run locate biome minecraft:desert`; merge located points closer than
#             --merge blocks. /locate reads the biome source, so it works on unloaded, ungenerated terrain.
#          2. fine: flood-fill each located desert on a --scan-step (default 100) grid. A sample is desert when
#             /locate from it finds a desert within DESERT_HIT blocks. At most --max-cells desert samples per desert.
#          3. depth of a desert sample = grid distance (4-neighbourhood) to the nearest non-desert or unscanned
#             sample; the deepest samples are the desert's centre. Deserts are ranked by maximum depth, then size.
#   Output: ranked start candidates (deepest first, at least --spacing apart), cached by default in
#           test-mcp-scripts/logs/desert-cache.json together with the starts already used, so each test run can take a fresh spot.
#   Standalone: python find_desert.py [--center X Z] [--grid-radius N] [--desert-cache PATH]  (prints the ranking)
import argparse
import json
import re
import sys
import time
from collections import deque
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient  # noqa: E402

BIOME = "minecraft:desert"
FOUND = re.compile(r"The nearest (\S+) is at \[(-?\d+), (-?\d+|~), (-?\d+)\] \((\d+) blocks away\)")
NOT_FOUND = re.compile(r"Could not find a biome of type|Could not find")
DESERT_HIT = 32  # /locate samples biomes every 32 blocks: inside a desert it answers within one sample
DEFAULT_CACHE = LOG_DIR / "desert-cache.json"


def locate(c, x, z, timeout=60.0, biome=BIOME):
    """Nearest `biome` (x, z, distance) from (x, z), or None. /locate replies late when it has to search far."""
    sent = c.call("chat", text=f"/execute positioned {x} 64 {z} run locate biome {biome}", waitMillis=0)
    since = sent.get("feedbackFromSeq", 0)
    deadline = time.time() + timeout
    while time.time() < deadline:
        for line in c.call("chat_history", sinceSeq=since, limit=50).get("messages", []):
            text = line.get("text") or ""
            m = FOUND.search(text)
            if m and m.group(1) == biome:
                return int(m.group(2)), int(m.group(4)), int(m.group(5))
            if NOT_FOUND.search(text):
                return None
        time.sleep(0.1)
    raise TimeoutError(f"no /locate reply from {x} {z}")


def scan_desert(c, x0, z0, step, max_cells, log=print):
    """Flood-fill one desert on a step grid from (x0, z0); returns (desert cells, tested non-desert cells)."""
    origin = (round(x0 / step), round(z0 / step))
    desert, other, queue, seen = set(), set(), deque([origin]), {origin}
    while queue and len(desert) < max_cells:
        cell = queue.popleft()
        hit = locate(c, cell[0] * step, cell[1] * step)
        if hit is None or hit[2] > DESERT_HIT:
            other.add(cell)
            continue
        desert.add(cell)
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nxt = (cell[0] + dx, cell[1] + dz)
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    log(f"  desert at {x0},{z0}: {len(desert)} desert / {len(other)} other samples"
        + (" (cell cap reached)" if len(desert) >= max_cells else ""))
    return desert, other


def depths(desert):
    """Grid distance from every desert cell to the nearest cell outside the set (non-desert or unscanned)."""
    depth, queue = {}, deque()
    for cell in desert:
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if (cell[0] + dx, cell[1] + dz) not in desert:
                depth[cell] = 1
                queue.append(cell)
                break
    while queue:
        cell = queue.popleft()
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nxt = (cell[0] + dx, cell[1] + dz)
            if nxt in desert and nxt not in depth:
                depth[nxt] = depth[cell] + 1
                queue.append(nxt)
    return depth


def search(c, center, grid_step, grid_radius, scan_step, max_cells, merge, log=print):
    located = []
    for gx in range(-grid_radius, grid_radius + 1):
        for gz in range(-grid_radius, grid_radius + 1):
            x, z = center[0] + gx * grid_step, center[1] + gz * grid_step
            hit = locate(c, x, z)
            log(f"locate from {x},{z}: {hit}")
            if hit and all(abs(hit[0] - p[0]) > merge or abs(hit[1] - p[1]) > merge for p in located):
                located.append(hit[:2])
    deserts, scanned = [], set()
    for x, z in located:
        # two grid points can locate the same desert far apart: scan it once
        if (round(x / scan_step), round(z / scan_step)) in scanned:
            continue
        desert, _ = scan_desert(c, x, z, scan_step, max_cells, log)
        scanned |= desert
        if not desert:
            continue
        depth = depths(desert)
        cx = sum(p[0] for p in desert) / len(desert)
        cz = sum(p[1] for p in desert) / len(desert)
        cells = sorted(desert, key=lambda p: (-depth[p], (p[0] - cx) ** 2 + (p[1] - cz) ** 2))
        deserts.append({"located": [x, z], "cells": len(desert), "maxDepth": depth[cells[0]] * scan_step,
                        "ranked": [[p[0] * scan_step, p[1] * scan_step, depth[p] * scan_step] for p in cells]})
    deserts.sort(key=lambda d: (-d["maxDepth"], -d["cells"]))
    return deserts


def load_cache(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_cache(path, data):
    Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")


def far_from(c, x, z, biomes, distance, log=print):
    """True when no biome of `biomes` is within `distance` blocks of (x, z) (/locate, works on unloaded terrain)."""
    for biome in biomes:
        hit = locate(c, x, z, biome=biome)
        if hit is not None and hit[2] < distance:
            log(f"  skip {x},{z}: {biome} {hit[2]} blocks away")
            return False
    return True


def pick_start(c, cache_path=DEFAULT_CACHE, spacing=200, min_depth=200, refresh=False, log=print, accept=None,
               **search_args):
    """Next unused start (x, z): deepest desert sample at least `spacing` from every start used before.

    The search runs once and is cached in `cache_path`; the chosen start is appended to the cache's `used` list.
    `accept(x, z)` may reject a candidate; rejected candidates are marked used too, so they are not tried again.
    """
    data = None if refresh else load_cache(cache_path)
    if not data or "deserts" not in data:
        deserts = search(c, log=log, **search_args)
        data = {"search": search_args, "deserts": deserts, "used": (data or {}).get("used", [])}
        save_cache(cache_path, data)
    for desert in data["deserts"]:
        for x, z, depth in desert["ranked"]:
            if depth < min_depth:
                break
            if all((x - u[0]) ** 2 + (z - u[1]) ** 2 >= spacing ** 2 for u in data["used"]):
                data["used"].append([x, z])
                save_cache(cache_path, data)
                if accept is not None and not accept(x, z):
                    continue
                log(f"desert start {x},{z} (depth {depth}, desert of {desert['cells']} samples near "
                    f"{desert['located']})")
                return x, z
    raise RuntimeError("no unused desert start left; rerun with refresh / a larger grid")


def add_search_args(ap):
    ap.add_argument("--center", type=int, nargs=2, default=[0, 0], help="grid centre x z (default 0 0)")
    ap.add_argument("--grid-step", type=int, default=10000)
    ap.add_argument("--grid-radius", type=int, default=1, help="grid points per side from the centre (default 1: 3x3)")
    ap.add_argument("--scan-step", type=int, default=100)
    ap.add_argument("--max-cells", type=int, default=400, help="desert samples scanned per desert (default 400)")
    ap.add_argument("--merge", type=int, default=1000, help="merge located points closer than this (default 1000)")
    ap.add_argument("--desert-cache",
                    default=str(DEFAULT_CACHE),
                    help="cache file (default: test-mcp-scripts/logs/desert-cache.json)")


def search_args(args):
    return {"center": tuple(args.center), "grid_step": args.grid_step, "grid_radius": args.grid_radius,
            "scan_step": args.scan_step, "max_cells": args.max_cells, "merge": args.merge}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    add_kit_path_arg(ap)
    add_search_args(ap)
    ap.add_argument("--refresh", action="store_true", help="search again instead of reading the cache")
    a = ap.parse_args()
    client = McpClient()
    client.wait_ready(timeout=60)
    cached = None if a.refresh else load_cache(a.desert_cache)
    if not cached or "deserts" not in cached:
        cached = {"search": search_args(a), "deserts": search(client, **search_args(a)),
                  "used": (cached or {}).get("used", [])}
        save_cache(a.desert_cache, cached)
    for d in cached["deserts"]:
        print(json.dumps({k: d[k] for k in ("located", "cells", "maxDepth")}), "top:", d["ranked"][:3])
