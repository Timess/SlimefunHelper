# Test flow: diagnostic - find worldgen sand / gravel hanging over air or liquid (it falls on the first block update).
#   Why: in the desert speed test the player started at a ravine rim and dropped from y 71 to y 38 within 15 s; the
#        suspicion is that BatchMine stood on / mined next to floating sand, which then fell into the ravine.
#   Setup: client in the world, area already loaded. Box given by --box x1 y1 z1 x2 y2 z2.
#   Steps: 1. scan sand / gravel / red sand in the box  2. scan air / cave_air / water in the box (one block lower)
#          3. print every falling block whose block below is air or liquid, grouped by column.
#   Pass:  none - it reports what is there.
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient  # noqa: E402

FALLING = ["minecraft:sand", "minecraft:red_sand", "minecraft:gravel"]
EMPTY = ["minecraft:air", "minecraft:cave_air", "minecraft:water", "minecraft:lava"]


def scan_all(c, ids, box):
    out, cursor = [], None
    while True:
        args = dict(mode="scan", blocks=ids, pageSize=2000, **box)
        if cursor:
            args["cursor"] = cursor
        r = c.call("world", **args)
        out += [(m["x"], m["y"], m["z"], m["id"]) for m in r.get("matches", [])]
        cursor = r.get("nextCursor")
        if not cursor:
            return out


def main():
    ap = argparse.ArgumentParser()
    add_kit_path_arg(ap)
    ap.add_argument("--box", type=int, nargs=6, required=True)
    a = ap.parse_args()
    x1, y1, z1, x2, y2, z2 = a.box
    c = McpClient()
    falling = scan_all(c, FALLING, dict(x1=x1, y1=y1, z1=z1, x2=x2, y2=y2, z2=z2))
    empty = {(x, y, z): i for x, y, z, i in scan_all(c, EMPTY, dict(x1=x1, y1=y1 - 1, z1=z1, x2=x2, y2=y2, z2=z2))}
    floating = [(x, y, z, i, empty[(x, y - 1, z)]) for x, y, z, i in falling if (x, y - 1, z) in empty]
    print("falling blocks", len(falling), "floating", len(floating))
    for f in sorted(floating, key=lambda t: (t[0], t[2], t[1])):
        print(f)


if __name__ == "__main__":
    main()
