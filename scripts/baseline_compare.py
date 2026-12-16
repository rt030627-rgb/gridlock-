#!/usr/bin/env python3
"""P0.2 baseline comparison: proper-pixel-art 2.0.0 vs GridLock Stage A on the evaluation split."""
from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.bench.generator import build_originals, corrupt  # noqa: E402
from gridlock.bench.metrics import index_accuracy  # noqa: E402
from gridlock.pipeline import run_stage_a  # noqa: E402

CATS = ["clean_nearest", "phase_offset", "bilinear", "jpeg_q90", "gaussian_noise"]
N_ORIG = 8


def baseline_ppa(im: Image.Image, timeout_s: float = 60.0):
    """Run proper-pixel-art with defaults; returns (logical_w, logical_h, elapsed)."""
    from proper_pixel_art import PixelateConfig, pixelate

    t = time.time()
    res = pixelate(im.convert("RGBA"), PixelateConfig())
    return res.image.size[0], res.image.size[1], time.time() - t


def main() -> int:
    originals = [o for o in build_originals() if o.split == "evaluation"][:N_ORIG]
    rows = []
    for o in originals:
        for cat in CATS:
            im, meta = corrupt(o, cat, k=6, seed=7)
            rgba = np.asarray(im.convert("RGBA")).copy()

            t = time.time()
            r = run_stage_a(rgba, palette_size=16)
            ours_s = time.time() - t
            ours_size_exact = (r.idx.shape[1] == o.logical_w and r.idx.shape[0] == o.logical_h)
            truth = np.frombuffer(o.index_grid, dtype=np.uint8).reshape(o.logical_h, o.logical_w)
            ours_acc = index_accuracy(
                r.idx, [tuple(int(v) for v in c) for c in r.palette.rgb], truth, o.palette
            )

            try:
                bw, bh, b_s = baseline_ppa(im)
                b_size = f"{bw}x{bh}"
                b_exact = (bw == o.logical_w and bh == o.logical_h)
            except Exception as e:  # report and continue
                b_size, b_exact, b_s = f"error:{type(e).__name__}", False, 0.0

            rows.append({
                "name": o.name, "category": cat, "truth": f"{o.logical_w}x{o.logical_h}",
                "ours_size": f"{r.idx.shape[1]}x{r.idx.shape[0]}", "ours_exact": bool(ours_size_exact),
                "ours_acc": round(float(ours_acc), 4), "ours_s": round(ours_s, 2),
                "ppa_size": b_size, "ppa_exact": bool(b_exact), "ppa_s": round(b_s, 2),
            })
            print(rows[-1], flush=True)

    n = len(rows)
    summary = {
        "n": n,
        "ours_exact_rate": round(sum(r["ours_exact"] for r in rows) / n, 3),
        "ours_acc_mean": round(float(np.mean([r["ours_acc"] for r in rows])), 4),
        "ppa_exact_rate": round(sum(r["ppa_exact"] for r in rows) / n, 3),
        "ours_s_mean": round(float(np.mean([r["ours_s"] for r in rows])), 2),
        "ppa_s_mean": round(float(np.mean([r["ppa_s"] for r in rows])), 2),
        "by_category": {},
    }
    for cat in CATS:
        sub = [r for r in rows if r["category"] == cat]
        summary["by_category"][cat] = {
            "ours_exact_rate": round(sum(r["ours_exact"] for r in sub) / len(sub), 3),
            "ours_acc_mean": round(float(np.mean([r["ours_acc"] for r in sub])), 4),
            "ppa_exact_rate": round(sum(r["ppa_exact"] for r in sub) / len(sub), 3),
        }

    out = Path(__file__).resolve().parents[1] / "reports" / "m0_baseline.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
