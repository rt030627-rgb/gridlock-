"""v2.5: tile seam check — do a tile's opposite edges meet without a seam?

A tileable image wraps: its left edge column meets its right edge column and its
top row meets its bottom row.  ``check_tile_seam`` measures, for both pairs, how
many edge pixels differ (index or RGBA), the mismatch ratio and the largest
OKLab colour distance on a mismatched pair.  Nothing is modified — this is a
check and report only.
"""

from __future__ import annotations

from typing import Any

import numpy as np


def _edge_delta_e(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Per-pixel OKLab distance between two RGBA uint8 edge arrays (N, 4)."""
    from .color_arr import rgb8_to_oklab_arr

    la = rgb8_to_oklab_arr(a[:, :3])
    lb = rgb8_to_oklab_arr(b[:, :3])
    d = np.sqrt(((la - lb) ** 2).sum(axis=-1))
    # a fully transparent pixel carries no colour: treat transparent pairs as 0
    both_transparent = (a[:, 3] == 0) & (b[:, 3] == 0)
    d = np.where(both_transparent, 0.0, d)
    return d


def _pair_report(a: np.ndarray, b: np.ndarray, tol: float) -> dict[str, Any]:
    """Compare two edge strips (N, 4).  A pixel matches when all RGBA are equal
    (or both transparent); ``tol`` allows a small colour distance instead."""
    # v2.5 weekend check 5: both-transparent pixels carry no colour — they match
    # whatever RGB sits under alpha 0 (the docstring above always said so, but
    # only the tol>0 path honoured it: at tol=0 a transparent edge with a stray
    # RGB value was reported as a seam).  A tolerance is a colour tolerance, so
    # it only applies when the alpha is equal too: an opaque pixel next to a
    # transparent one is a seam no matter how close their RGB values are.
    both_transparent = (a[:, 3] == 0) & (b[:, 3] == 0)
    same = np.all(a == b, axis=1) | both_transparent
    d = _edge_delta_e(a, b)
    if tol > 0.0:
        same = same | ((a[:, 3] == b[:, 3]) & (d <= tol))
    mismatch = ~same
    n = int(a.shape[0])
    m = int(mismatch.sum())
    return {
        "compared": n,
        "mismatch": m,
        "mismatch_ratio": round(m / n, 6) if n else 0.0,
        "max_delta_e": round(float(d.max()), 4) if n else 0.0,
        "positions": [int(i) for i in np.nonzero(mismatch)[0][:64]],
    }


def check_tile_seam(rgba: np.ndarray, *, tol: float = 0.0) -> dict[str, Any]:
    """Check one tile (RGBA uint8, rows x cols x 4) for left/right and top/bottom seams.

    Returns a JSON-serialisable report.  ``seamless`` is True when both edge
    pairs have no mismatching pixel (within ``tol`` OKLab distance).
    """
    if rgba.ndim != 3 or rgba.shape[2] != 4:
        raise ValueError("expected an RGBA image")
    h, w = int(rgba.shape[0]), int(rgba.shape[1])
    left_right = _pair_report(rgba[:, 0, :], rgba[:, -1, :], tol)
    top_bottom = _pair_report(rgba[0, :, :], rgba[-1, :, :], tol)
    lr_ok = left_right["mismatch"] == 0
    tb_ok = top_bottom["mismatch"] == 0
    return {
        "width": w,
        "height": h,
        "tol": float(tol),
        "left_right": left_right,
        "top_bottom": top_bottom,
        "seamless": bool(lr_ok and tb_ok),
    }


def check_files(paths: list[str], *, tol: float = 0.0) -> dict[str, Any]:
    """Check several tile files; returns a combined report with a tile list."""
    from .preprocess import load_rgba

    tiles: list[dict[str, Any]] = []
    for p in paths:
        rgba = load_rgba(p)
        rep = check_tile_seam(rgba, tol=tol)
        rep["input"] = str(p)
        tiles.append(rep)
    seamless = all(t["seamless"] for t in tiles) if tiles else True
    return {
        "tiles": tiles,
        "total": len(tiles),
        "seamless_count": sum(1 for t in tiles if t["seamless"]),
        "seam_count": sum(1 for t in tiles if not t["seamless"]),
        "seamless": bool(seamless),
    }
