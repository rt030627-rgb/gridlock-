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
    # phase preview: shift indices by 1 px
    out["phase_preview"] = _bench(lambda: np.roll(frames[0], 1, axis=1), n=30)
    # repack: 8 frames of 64x64 into a grid
    def repack():
        cols = 4
        sheet = np.zeros((2 * 64, cols * 64), dtype=np.uint8)
        for i, f in enumerate(frames):
            y = (i // cols) * 64
            x = (i % cols) * 64
            sheet[y:y + 64, x:x + 64] = f
        return sheet

    out["repack"] = _bench(repack, n=30)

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
