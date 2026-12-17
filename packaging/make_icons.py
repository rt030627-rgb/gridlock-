"""Generate the GridLock app icons deterministically (A-19).

Draws the ``◧`` pixel logo (a half-filled square on a dark tile) on a 32x32
logical pixel grid and writes:
  * ``icon.ico``  — 16/32/48/64/128/256 px
  * ``icon.icns`` — 16/32/64/128/256/512/1024 px (PNG-based ICNS via Pillow)

Run: ``python packaging/make_icons.py [--out packaging]``
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

BG = (16, 18, 22, 255)        # #101216
EDGE = (42, 47, 57, 255)      # #2a2f39
ACCENT = (91, 157, 217, 255)  # #5b9dd9
ACCENT2 = (127, 192, 255, 255)
TEXT = (232, 234, 237, 255)   # #e8eaed
EMPTY = (24, 27, 33, 255)     # #181b21

ICO_SIZES = (16, 32, 48, 64, 128, 256)
ICNS_SIZES = (16, 32, 64, 128, 256, 512, 1024)


def _logo_grid() -> list[list[int]]:
    """32x32 logical grid; 0 transparent, 1 bg, 2 edge, 3 accent, 4 accent2, 5 text, 6 empty pane."""
    g = [[0] * 32 for _ in range(32)]

    # rounded square tile (radius 6)
    def inside(x: int, y: int) -> bool:
        cx = min(max(x, 5), 26)
        cy = min(max(y, 5), 26)
        return (x - cx) ** 2 + (y - cy) ** 2 <= 5 * 5 + 4

    for y in range(32):
        for x in range(32):
            if inside(x, y):
                g[y][x] = 2
    for y in range(1, 31):
        for x in range(1, 31):
            if inside(x, y):
                g[y][x] = 1
    # 2px inner border highlight
    for y in range(32):
        for x in range(32):
            if g[y][x] == 2 and inside(x + 1, y + 1) and inside(x - 1, y - 1):
                g[y][x] = 1

    # ◧ symbol: box 8..23 (16x16)
    x0, x1, y0, y1 = 8, 23, 8, 23
    for x in range(x0, x1 + 1):
        g[y0][x] = 4
        g[y1][x] = 4
    for y in range(y0, y1 + 1):
        g[y][x0] = 4
        g[y][x1] = 4
    mid = (x0 + x1) // 2
    for y in range(y0 + 2, y1 - 1):
        for x in range(x0 + 2, mid + 1):
            g[y][x] = 3
    for y in range(y0 + 2, y1 - 1):
        for x in range(mid + 2, x1 - 1):
            g[y][x] = 6
    return g


def render(size: int) -> Image.Image:
    """Nearest-neighbour render of the 32x32 logo tile at ``size`` px."""
    grid = _logo_grid()
    colors = {0: (0, 0, 0, 0), 1: BG, 2: EDGE, 3: ACCENT, 4: ACCENT2, 5: TEXT, 6: EMPTY}
    base = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    px = base.load()
    for y in range(32):
        for x in range(32):
            px[x, y] = colors[grid[y][x]]
    return base.resize((size, size), Image.Resampling.NEAREST)


def write_icons(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    master = render(1024)
    ico_path = out_dir / "icon.ico"
    master.save(ico_path, format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    icns_path = out_dir / "icon.icns"
    master.save(icns_path, format="ICNS", append_images=[render(s) for s in ICNS_SIZES])
    return [ico_path, icns_path]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent))
    args = ap.parse_args()
    paths = write_icons(Path(args.out))
    for p in paths:
        print(f"wrote {p} ({p.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
