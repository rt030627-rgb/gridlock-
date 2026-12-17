"""Step 3 experiment harness — calibration split ONLY (never split=evaluation).

Usage: python3 scripts/calib_exp.py <variant>
Variants patch gridlock modules in-process, then measure selected categories.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gridlock.bench.generator import CORRUPTIONS, build_originals, corrupt  # noqa: E402
from gridlock.pipeline import run_stage_a  # noqa: E402


def _cases(cats, split="calibration"):
    origs = [o for o in build_originals() if o.split == split and o.logical_w <= 32]
    out = []
    for cat in cats:
        for o in origs:
            im, _meta = corrupt(o, cat, k=6, seed=7)
            rgba = np.asarray(im.convert("RGBA")).copy()
            out.append((cat, o, rgba))
    return out


def evaluate(cats, transform=None, seed=7):
    res = {}
    cases = _cases(cats)
    for cat, o, rgba in cases:
        if cat not in res:
            res[cat] = {"n": 0, "ok": 0}
        res[cat]["n"] += 1
        r_in = transform(rgba) if transform is not None else rgba
        r = run_stage_a(r_in, palette_size=16)
        hh, ww = r.idx.shape
        res[cat]["ok"] += int(ww in (o.logical_w, o.logical_w + 1) and hh in (o.logical_h, o.logical_h + 1))
    return {c: round(v["ok"] / v["n"], 3) for c, v in res.items()}


if __name__ == "__main__":
    variant = sys.argv[1] if len(sys.argv) > 1 else "base"
    cats = ["clean_nearest", "bilinear", "bicubic", "scale_odd", "gaussian_noise", "salt_pepper"]
    if variant == "base":
        print(json.dumps(evaluate(cats)))
