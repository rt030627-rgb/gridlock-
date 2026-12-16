"""M2 performance budget measurements (§9.2), 64x64 8-frame server operations."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.palette import assign_indices, build_palette  # noqa: E402


def _bench(fn, n=20):
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t) * 1000)
    ts.sort()
    p95 = ts[int(len(ts) * 0.95) - 1]
    return {"mean_ms": round(sum(ts) / len(ts), 2), "p95_ms": round(p95, 2)}


def main() -> int:
    rng = np.random.default_rng(1)
    h = w = 64
    frames = [rng.integers(1, 6, size=(h, w), dtype=np.uint8) for _ in range(8)]
    lab = rng.random((h, w, 3))
    weights = np.ones((h, w))
    opaque = np.ones((h, w), dtype=bool)
    pal = build_palette(lab, weights, palette_size=8, seed=42)

    out = {}
    # palette swap: reassign indices for one 64x64 frame
    out["palette_swap"] = _bench(lambda: assign_indices(lab, opaque, pal), n=30)

    # phase preview (A-11): real re-run of A2..A5 on a 64x64 frame whose cell
    # grid is pitch 4 (16 cells) shifted by 1px — same work a UI phase nudge does.
    from gridlock.sampler import sample_cells
    from gridlock.topology import clean_topology

    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgb5 = [(220, 60, 60), (60, 220, 90), (60, 110, 220), (220, 200, 60), (140, 70, 200)]
    for v in range(1, 6):
        rgba[..., :3][frames[0] == v] = rgb5[v - 1]
    rgba[..., 3] = 255
    fg = np.ones((h, w), dtype=bool)

    def phase_preview():
        edges_x = [0] + [min(w, 1 + 4 * i) for i in range(1, 16)] + [w]
        edges_y = [0] + [min(h, 4 * i) for i in range(1, 16)] + [h]
        smp = sample_cells(rgba, fg, edges_x, edges_y)
        wts = np.where(smp.opaque, smp.alpha_ratio, 0.0)
        pl = build_palette(smp.ok, wts, palette_size=8, seed=42)
        idx = assign_indices(smp.ok, smp.opaque, pl)
        return clean_topology(idx, pl.oklab, max_rounds=3)

    out["phase_preview"] = _bench(phase_preview, n=15)

    # repack (A-11): real stage_b packer (padding=2, margin=1, extrude=1) + indexed PNG encode
    from gridlock.png_io import encode_indexed_png
    from gridlock.stage_b import pack_frames

    pal_hex = [tuple(int(v) for v in c) for c in pal.rgb]
    idx_frames = [f.astype(np.uint8) for f in frames]

    def repack():
        pk = pack_frames(idx_frames, padding=2, margin=1, extrude=1)
        sheet = np.zeros((pk["height"], pk["width"]), dtype=np.uint8)
        for f, pl in zip(idx_frames, pk["placements"]):
            sheet[pl["y"]:pl["y"] + pl["h"], pl["x"]:pl["x"] + pl["w"]] = f
        encode_indexed_png(pk["width"], pk["height"], pal_hex, sheet.tobytes())

    out["repack"] = _bench(repack, n=15)

    # Stage A on a 1024px image (scaled from a 64x64 grid)
    from gridlock.pipeline import run_stage_a

    big = np.kron(frames[0], np.ones((16, 16), dtype=np.uint8))
    rgba = np.zeros((1024, 1024, 4), dtype=np.uint8)
    palette_rgb = [(220, 60, 60), (60, 220, 90), (60, 110, 220), (220, 200, 60), (140, 70, 200)]
    for v in range(1, 6):
        rgba[..., :3][big == v] = palette_rgb[v - 1]
    rgba[..., 3] = 255
    t = time.perf_counter()
    run_stage_a(rgba, palette_size=16)
    out["stage_a_1024"] = {"once_ms": round((time.perf_counter() - t) * 1000, 1)}

    budgets = {"palette_swap": 20, "phase_preview": 50, "repack": 200, "stage_a_1024": 2000}
    ok = True
    for k, budget in budgets.items():
        v = out[k].get("p95_ms", out[k].get("once_ms"))
        status = "PASS" if v <= budget else "FAIL"
        if status == "FAIL":
            ok = False
        out[k]["budget_ms"] = budget
        out[k]["status"] = status
    Path(__file__).resolve().parents[1].joinpath("reports").mkdir(exist_ok=True)
    Path(__file__).resolve().parents[1].joinpath("reports", "m2_perf.json").write_text(
        json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))
    return 0 if ok else 4


if __name__ == "__main__":
    sys.exit(main())
