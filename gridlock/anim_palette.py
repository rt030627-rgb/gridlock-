"""GridLock 3.0 Step 3 — set-wide palette (``shared_union``) and drift report (spec §3).

``shared_union`` builds one palette from every frame's opaque pixels (area
weighted) and locks all frames to it, so a colour that only shows up in a later
frame still has a slot and the per-frame colour jitter of AI-generated frames is
absorbed into one palette.

``--palette-file`` (an explicit palette) takes priority: the caller passes its
colours as ``palette_lock`` and this module is not consulted.

The drift report measures how far each frame's own colours sit from the set
palette: mean OKLab ΔE (0..1 scale, the scale this codebase uses) and the share
of opaque pixels whose nearest palette colour is more than
``DRIFT_PIXEL_DELTA_E`` away.  A frame over the threshold gets a
``palette_drift`` warning; it never stops the run by itself.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .anim_input import AnimSet
from .color_arr import rgb8_to_oklab_arr
from .palette import PaletteResult, build_palette

DEFAULT_PALETTE_SIZE = 16
MAX_UNION_SAMPLE_PIXELS = 400_000
DRIFT_MEAN_THRESHOLD = 0.05      # OKLab ΔE, 0..1 scale
DRIFT_PIXEL_DELTA_E = 0.10
DRIFT_PIXEL_RATIO = 0.02
_CHUNK = 16_384


def build_union_palette(
    anim: AnimSet,
    palette_size: int = DEFAULT_PALETTE_SIZE,
    seed: int = 42,
) -> PaletteResult | None:
    """One palette over every frame's opaque pixels (weights = pixel counts)."""
    total = sum(int((f.rgba[..., 3] > 0).sum()) for f in anim.frames)
    if total == 0:
        return None
    stride = max(1, int(np.ceil(total / float(MAX_UNION_SAMPLE_PIXELS))))
    labs = []
    weights = []
    for f in anim.frames:
        mask = f.rgba[..., 3] > 0
        n = int(mask.sum())
        if n == 0:
            continue
        rgb = f.rgba[..., :3][mask][::stride]
        if len(rgb) == 0:
            continue
        labs.append(rgb8_to_oklab_arr(rgb))
        weights.append(np.full(len(rgb), float(stride), dtype=np.float64))
    if not labs:
        return None
    pts = np.concatenate(labs, axis=0)
    w = np.concatenate(weights, axis=0)
    return build_palette(
        pts.reshape(-1, 1, 3),
        w.reshape(-1, 1),
        palette_size=int(palette_size),
        seed=seed,
    )


def _nearest_delta_e(lab: np.ndarray, pal_lab: np.ndarray) -> np.ndarray:
    out = np.empty(len(lab), dtype=np.float64)
    for s in range(0, len(lab), _CHUNK):
        block = lab[s : s + _CHUNK]
        d = np.sqrt(((block[:, None, :] - pal_lab[None, :, :]) ** 2).sum(axis=-1)).min(axis=1)
        out[s : s + _CHUNK] = d
    return out


def _unique_rgb_indices(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pack an (N,3) uint8 colour list into unique colours + inverse indices.

    Speed (2027-01-01): a 480x270 pixel-art frame has ~100k opaque pixels but only a
    handful of distinct colours.  The per-pixel nearest-palette search over all of
    them was half the runtime of ``animate --background remove``.  Computing the
    distance once per unique colour and mapping it back through ``inv`` gives the
    same per-pixel array (same values, same order), so mean and ratio are unchanged.
    """
    packed = (rgb[:, 0].astype(np.int32) << 16) | (rgb[:, 1].astype(np.int32) << 8) | rgb[:, 2].astype(np.int32)
    uniq, inv = np.unique(packed, return_inverse=True)
    urgb = np.empty((len(uniq), 3), dtype=np.uint8)
    urgb[:, 0] = (uniq >> 16) & 0xFF
    urgb[:, 1] = (uniq >> 8) & 0xFF
    urgb[:, 2] = uniq & 0xFF
    return urgb, inv


def drift_report(anim: AnimSet, palette: PaletteResult) -> list[dict[str, Any]]:
    """Per-frame distance of the frame's own colours to the set palette."""
    out: list[dict[str, Any]] = []
    pal_lab = np.asarray(palette.oklab, dtype=np.float64)
    for i, f in enumerate(anim.frames):
        mask = f.rgba[..., 3] > 0
        n = int(mask.sum())
        if n == 0 or len(pal_lab) == 0:
            out.append({"frame": i, "opaque_px": n, "mean_delta_e": 0.0,
                        "over_ratio": 0.0, "sampled_px": 0})
            continue
        rgb = f.rgba[..., :3][mask]
        stride = max(1, int(np.ceil(n / float(MAX_UNION_SAMPLE_PIXELS))))
        rgb = rgb[::stride]
        urgb, inv = _unique_rgb_indices(rgb)
        d = _nearest_delta_e(rgb8_to_oklab_arr(urgb), pal_lab)[inv]
        out.append({
            "frame": i,
            "opaque_px": n,
            "sampled_px": int(len(d)),
            "mean_delta_e": round(float(d.mean()), 4),
            "over_ratio": round(float((d > DRIFT_PIXEL_DELTA_E).mean()), 4),
        })
    return out


def drift_warnings(drift: list[dict[str, Any]]) -> list[str]:
    """``palette_drift`` warning per frame over the thresholds (spec §3)."""
    out: list[str] = []
    for d in drift:
        if d.get("opaque_px", 0) == 0:
            continue
        if d["mean_delta_e"] > DRIFT_MEAN_THRESHOLD or d["over_ratio"] > DRIFT_PIXEL_RATIO:
            out.append(
                f"frame {d['frame']}: palette_drift (mean ΔE {d['mean_delta_e']:.3f}, "
                f"{d['over_ratio'] * 100:.1f}% over ΔE {DRIFT_PIXEL_DELTA_E:.2f})"
            )
    return out
