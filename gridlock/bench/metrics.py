"""Benchmark metrics (spec §10): accuracy of the recovered logical grid against truth."""

from __future__ import annotations

from typing import Any

import numpy as np

from ..color_space import delta_e_ok, srgb8_to_oklab


def _to_hex(rgb) -> str:
    return "%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def index_accuracy(
    pred_idx: np.ndarray,
    pred_palette: list[tuple[int, int, int]],
    truth_idx: np.ndarray,
    truth_palette: list[tuple[int, int, int]],
) -> float:
    """Fraction of logical cells whose colour matches truth (alpha agreement or dE<=0.02)."""
    if pred_idx.shape != truth_idx.shape:
        return 0.0
    tpal = np.array([[0, 0, 0]] + list(truth_palette), dtype=np.uint8)
    ppal = np.array([[0, 0, 0]] + list(pred_palette), dtype=np.uint8)
    ok = 0
    total = pred_idx.size
    for py in range(pred_idx.shape[0]):
        for px in range(pred_idx.shape[1]):
            ti, pi = int(truth_idx[py, px]), int(pred_idx[py, px])
            if ti == 0 and pi == 0:
                ok += 1
                continue
            if (ti == 0) != (pi == 0):
                continue
            ct = tuple(int(v) for v in tpal[ti])
            cp = tuple(int(v) for v in ppal[min(pi, len(ppal) - 1)])
            if delta_e_ok(srgb8_to_oklab(ct), srgb8_to_oklab(cp)) <= 0.02:
                ok += 1
    return ok / max(1, total)


def grid_exact(pred: dict[str, Any], truth: dict[str, Any]) -> bool:
    """Grid recovery is exact when the logical size and pitch match."""
    return (
        pred.get("logical_w") == truth.get("logical_w")
        and pred.get("logical_h") == truth.get("logical_h")
        and abs(float(pred.get("pitch_x", -1)) - float(truth.get("scale", -2))) < 0.34
    )


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        by_cat.setdefault(r["category"], []).append(r)
    out: dict[str, Any] = {}
    for cat, rows in sorted(by_cat.items()):
        accs = [r["accuracy"] for r in rows]
        grids = [1.0 if r["grid_exact"] else 0.0 for r in rows]
        out[cat] = {
            "n": len(rows),
            "accuracy_mean": round(float(np.mean(accs)), 4),
            "accuracy_min": round(float(np.min(accs)), 4),
            "grid_exact_rate": round(float(np.mean(grids)), 4),
        }
    out["overall"] = {
        "n": len(results),
        "accuracy_mean": round(float(np.mean([r["accuracy"] for r in results])), 4),
        "grid_exact_rate": round(float(np.mean([1.0 if r["grid_exact"] else 0.0 for r in results])), 4),
    }
    return out
