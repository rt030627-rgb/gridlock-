"""Gate A2 evaluation (v0.8 §10.3): grid_exact is the gate metric, aligned accuracy is secondary.

grid_exact: recovered logical grid matches truth; a partial edge cell is allowed
per §2 (n = ceil((W - x0)/k)), so cols/rows in {w, w+1} and {h, h+1} counts as exact.
aligned_accuracy: index accuracy after best ±1 offset alignment (secondary only —
colour-corrupting categories cannot match original colours even with a perfect grid).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.bench.generator import CORRUPTIONS, build_originals, corrupt  # noqa: E402
from gridlock.bench.metrics import index_accuracy  # noqa: E402
from gridlock.pipeline import run_stage_a  # noqa: E402


def _align_score(idx: np.ndarray, pal, truth: np.ndarray, o) -> float:
    hh, ww = idx.shape
    if hh not in (o.logical_h, o.logical_h + 1) or ww not in (o.logical_w, o.logical_w + 1):
        return 0.0
    rs = [slice(0, o.logical_h)] if hh == o.logical_h else [slice(0, o.logical_h), slice(1, o.logical_h + 1)]
    cs = [slice(0, o.logical_w)] if ww == o.logical_w else [slice(0, o.logical_w), slice(1, o.logical_w + 1)]
    best = 0.0
    for ry in rs:
        for cx in cs:
            sub = idx[ry, cx]
            if sub.shape == truth.shape:
                best = max(best, index_accuracy(sub, pal, truth, o.palette))
    return best


def evaluate(split: str = "evaluation", logical_max: int = 32, k: int = 6, seed: int = 7) -> dict:
    origs = [o for o in build_originals() if o.split == split and o.logical_w <= logical_max]
    out: dict = {}
    for cat in CORRUPTIONS:
        grid_exact = 0
        aligned = []
        for o in origs:
            im, _meta = corrupt(o, cat, k=k, seed=seed)
            rgba = np.asarray(im.convert("RGBA")).copy()
            r = run_stage_a(rgba, palette_size=16)
            hh, ww = r.idx.shape
            exact = ww in (o.logical_w, o.logical_w + 1) and hh in (o.logical_h, o.logical_h + 1)
            grid_exact += int(exact)
            truth = np.frombuffer(o.index_grid, dtype=np.uint8).reshape(o.logical_h, o.logical_w)
            pal = [tuple(int(v) for v in c) for c in r.palette.rgb]
            aligned.append(_align_score(r.idx, pal, truth, o))
        out[cat] = {
            "n": len(origs),
            "grid_exact_rate": round(grid_exact / len(origs), 4),
            "aligned_accuracy_mean": round(float(np.mean(aligned)), 4),
        }
    means = [out[c]["grid_exact_rate"] for c in CORRUPTIONS]
    out["_summary"] = {
        "metric": "grid_exact (v0.8 §10.3); aligned_accuracy is secondary",
        "n_categories": len(CORRUPTIONS),
        "grid_exact_mean": round(float(np.mean(means)), 4),
        "grid_exact_min": round(float(np.min(means)), 4),
        "aligned_accuracy_mean": round(
            float(np.mean([out[c]["aligned_accuracy_mean"] for c in CORRUPTIONS])), 4
        ),
    }
    out["_note"] = (
        f"split={split}, logical_w<={logical_max} originals ({len(origs)}), k={k}, seed={seed}; "
        "grid_exact allows one extra row/col per §2 partial-cell rule; aligned allows ±1 align"
    )
    return out


if __name__ == "__main__":
    res = evaluate()
    dest = Path(__file__).resolve().parents[1] / "reports" / "gate_a2_eval.json"
    dest.write_text(json.dumps(res, indent=2, ensure_ascii=False))
    for cat in CORRUPTIONS:
        print(f"{cat:22s} grid_exact={res[cat]['grid_exact_rate']:.3f}  aligned={res[cat]['aligned_accuracy_mean']:.3f}")
    print(json.dumps(res["_summary"], ensure_ascii=False))
