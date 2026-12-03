# Diagnostic: why BatchMine lanes 1+ ended at once in speed-schedule-13 (start 401,89,-14601, direction EAST,
#   half-width 2, mine-height 4, max-dig-down 3, max-dig-up 1).
#   Setup: the client from that run, still in world "batchmine-test2" near the start.
#   Steps: 1. fetch the chunks under lanes 0..4, rows 0..20 (x 401..421, z -14603..-14577) with world mode=chunk
#          2. print each lane's centre-column profile y 84..106 per row (. air, s sand, S sandstone, ? other)
#          3. per lane and floor 86..90: obstacle and target counts of the 4-high plane over rows 8..18, and the
#             ratio BatchMine compares with max-obstacle-ratio (0.15)
#   Pass: a diagnosis only - shows which floors exceed the ratio and where the ground is.
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit_path import add_kit_path_arg, bootstrap_kit_path  # noqa: E402

bootstrap_kit_path(__file__)
from mcp_client import McpClient  # noqa: E402
from decode_chunk import decode_chunk  # noqa: E402

_ap = argparse.ArgumentParser()
add_kit_path_arg(_ap)
_ap.parse_args()

X0, Y0, Z0 = 401, 89, -14601
HALF, HEIGHT, WIDTH = 2, 4, 5
c = McpClient()
c.wait_ready(timeout=30)
chunks = {}


def state(x, y, z):
    key = (x >> 4, z >> 4)
    if key not in chunks:
        r = c.call("world", mode="chunk", chunkX=key[0], chunkZ=key[1], ySections=[5, 6])
        chunks[key] = (decode_chunk(r), r.get("blockStates", {}))
    secs, names = chunks[key]
    sec = secs.get(y >> 4)
    if sec is None:
        return "?"
    return names.get(str(sec["blocks"][((y & 15) * 16 + (z & 15)) * 16 + (x & 15)]), "?")


def ch(s):
    s = s.split("[")[0].replace("minecraft:", "")
    return {"air": ".", "sand": "s", "sandstone": "S", "cave_air": "."}.get(s, s[:1].upper() if s else "?")


for lane in range(5):
    zc = Z0 + lane * WIDTH
    print(f"lane {lane}: centre z={zc}, rows x={X0}+along; profile y 84..106 bottom->top")
    for along in range(0, 21):
        x = X0 + along
        prof = "".join(ch(state(x, y, zc)) for y in range(84, 107))
        print(f"  row {along:2d} x={x}: {prof}")
    for floor in range(86, 91):
        cnt = Counter()
        for along in range(8, 19):
            for side in range(-HALF, HALF + 1):
                for y in range(floor, floor + HEIGHT):
                    s = state(X0 + along, y, zc + side).split("[")[0].replace("minecraft:", "")
                    cnt["target" if s == "sand" else "air" if s.endswith("air") else "obstacle:" + s] += 1
        obstacles = sum(v for k, v in cnt.items() if k.startswith("obstacle"))
        cols = 11 * WIDTH
        print(f"  floor {floor}: ratio={obstacles / (cols * HEIGHT):.2f} {dict(cnt)}")
