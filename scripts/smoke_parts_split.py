#!/usr/bin/env python3
"""v2.0 Step 4: smoke test for the semi-automatic parts split (no Studio UI needed).

Takes a 1x Indexed PNG (mode P, tRNS=0 — a GridLock result) or any image
(GridLock Snap is run first), proposes parts, prints the part table, and
writes ``parts.aseprite`` + ``parts.zip`` into ``--out`` so the owner can open
them in Aseprite / Pixelorama and check layers and pixel alignment.

Usage::

    python scripts/smoke_parts_split.py IMAGE [--out DIR] [--max-parts 24]
        [--min-part-px 16] [--snap MODE] [--pitch X,Y] [--grid W,H]
        [--no-export] [--json]

Exit code 0 when the proposal is valid (partition integrity holds) and both
exports were written.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load_indexed_or_snap(path: Path, *, snap_mode: str = "auto",
                         pitch: tuple[float, float] | None = None,
                         grid: tuple[int, int] | None = None):
    """Return (idx, palette_hex, source) for a GridLock result or any image."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        if im.mode == "P":
            idx = np.array(im, dtype=np.uint8)
            pal = im.getpalette() or []
            n = len(pal) // 3
            hexes = ["#%02X%02X%02X" % (pal[i * 3], pal[i * 3 + 1], pal[i * 3 + 2])
                     for i in range(1, min(n, 256))]
            return idx, hexes, "indexed-png"

    from gridlock.pipeline import run_stage_a
    from gridlock.preprocess import load_rgba

    rgba = load_rgba(path)
    if grid is not None:
        res = run_stage_a(rgba, manual_grid=grid, mode="snap")
    elif pitch is not None:
        res = run_stage_a(rgba, manual_pitch=pitch, mode="snap")
    else:
        res = run_stage_a(rgba, mode=snap_mode)
    hexes = list(res.report.palette_hex)
    return res.idx, hexes, f"snap:{snap_mode}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("image")
    ap.add_argument("--out", default=None, help="output directory (default: <image stem>_parts)")
    ap.add_argument("--max-parts", type=int, default=24)
    ap.add_argument("--min-part-px", type=int, default=16)
    ap.add_argument("--target-parts", type=int, default=8,
                    help="scale-adaptive watershed: how many pieces a large island is split into (2..16)")
    ap.add_argument("--split-min-island-px", type=int, default=400)
    ap.add_argument("--color-split-delta-e", type=float, default=0.16)
    ap.add_argument("--no-split-large", action="store_true")
    ap.add_argument("--snap", default="auto", choices=["auto", "snap", "pixelize"])
    ap.add_argument("--pitch", default=None, help="X,Y manual pitch for non-indexed input")
    ap.add_argument("--grid", default=None, help="W,H manual grid for non-indexed input")
    ap.add_argument("--no-export", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    src = Path(args.image)
    if not src.exists():
        print(f"error: no such file: {src}", file=sys.stderr)
        return 2
    pitch = tuple(float(v) for v in args.pitch.split(",")) if args.pitch else None
    grid = tuple(int(v) for v in args.grid.split(",")) if args.grid else None

    t0 = time.perf_counter()
    idx, pal_hex, kind = load_indexed_or_snap(src, snap_mode=args.snap, pitch=pitch, grid=grid)
    t_load = time.perf_counter() - t0

    from gridlock import parts as parts_mod

    t1 = time.perf_counter()
    res = parts_mod.propose_parts(
        idx, pal_hex, max_parts=args.max_parts, min_part_px=args.min_part_px,
        split_large=not args.no_split_large,
        split_min_island_px=args.split_min_island_px,
        color_split_delta_e=args.color_split_delta_e,
        target_parts=args.target_parts)
    t_prop = time.perf_counter() - t1
    pm = res["part_map"]
    parts_mod.check_partition(idx, pm)
    parts = res["parts"]
    opaque = int((idx > 0).sum())
    sizes = sorted((p["pixel_count"] for p in parts), reverse=True) or [0]
    summary = {
        "image": str(src), "source": kind, "size": [int(idx.shape[1]), int(idx.shape[0])],
        "opaque_px": opaque, "part_count": len(parts),
        "largest_px": sizes[0], "smallest_px": sizes[-1],
        "largest_ratio": round(sizes[0] / max(1, opaque), 3), "target_parts": args.target_parts,
        "boundary": res.get("boundary") or {},
        "proposal_ms": round(t_prop * 1000, 1), "load_ms": round(t_load * 1000, 1),
        "parts": [{"id": p["id"], "name": p["name"], "pixel_count": p["pixel_count"],
                   "bbox": p["bbox"], "dominant_color": p["dominant_color"],
                   "source": p["source"]} for p in parts],
    }

    out_dir = Path(args.out) if args.out else src.with_name(src.stem + "_parts")
    if not args.no_export:
        from gridlock.aseprite_io import build_aseprite, parse_aseprite, compose_from_aseprite

        out_dir.mkdir(parents=True, exist_ok=True)
        names = [p["name"] for p in parts]
        ase = build_aseprite(idx, pal_hex, pm, names)
        (out_dir / "parts.aseprite").write_bytes(ase)
        # round-trip check: the .aseprite must rebuild the exact 1x grid
        parsed = parse_aseprite(ase)
        rebuilt = compose_from_aseprite(parsed)
        summary["aseprite_bytes"] = len(ase)
        summary["aseprite_layers"] = len(parsed["layers"])
        summary["aseprite_roundtrip"] = bool((rebuilt == idx).all())

        # Parts ZIP through the same serializer the Studio uses
        import io
        import zipfile
        from gridlock.png_io import encode_indexed_png

        pal_rgb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in pal_hex]
        rows, cols = idx.shape
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in parts:
                layer = (idx * (pm == p["id"]).astype("uint8")).astype("uint8")
                png = encode_indexed_png(cols, rows, pal_rgb, layer.tobytes(), deterministic=True)
                zf.writestr(f"layers/{p['id']:02d}_{p['name']}.png", png)
            zf.writestr("parts.json", json.dumps(summary, ensure_ascii=False, indent=1))
        (out_dir / "parts.zip").write_bytes(buf.getvalue())
        summary["zip_bytes"] = len(buf.getvalue())
        summary["out"] = str(out_dir)

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(f"{src.name}: {summary['size'][0]}×{summary['size'][1]} ({kind}), "
              f"opaque {opaque} px → {len(parts)} parts in {summary['proposal_ms']} ms")
        for p in parts:
            print(f"  #{p['id']:>2}  {p['pixel_count']:>6} px  {p['source']:<9} "
                  f"bbox={p['bbox']}  {p['dominant_color']}  {p['name']}")
        if not args.no_export:
            print(f"wrote {out_dir / 'parts.aseprite'} ({summary['aseprite_bytes']} B, "
                  f"roundtrip={'OK' if summary['aseprite_roundtrip'] else 'FAIL'}) "
                  f"and {out_dir / 'parts.zip'} ({summary['zip_bytes']} B)")
    return 0 if (args.no_export or summary.get("aseprite_roundtrip")) else 1


if __name__ == "__main__":
    sys.exit(main())
