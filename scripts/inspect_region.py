#!/usr/bin/env python3
"""Inspect real foreground pixels against the active background model.

Zero-dep helper (numpy + Pillow only) so the owner can measure the *actual*
image: why a gray patch between legs is still foreground, whether it is
neutral/darker/adjacent to the background, etc.

Usage::

    python scripts/inspect_region.py IMAGE [--bg-model gradient|corner]
        [--bg-tolerance 0.06] [--bbox x0,y0,x1,y1] [--top 5]

With ``--bbox`` it prints the statistics of the pixels inside that box.
Without it, it auto-lists the largest low-chroma foreground patches that look
gray (candidate shadows / enclosed holes) so you can pick a box to inspect.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_rgba(path: Path) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as im:
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            arr = np.asarray(im.convert("RGBA"), dtype=np.uint8)
        else:
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
            arr = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
    return arr


def _stats(v: np.ndarray) -> dict:
    if v.size == 0:
        return {"min": None, "p50": None, "p90": None, "max": None}
    return {"min": round(float(v.min()), 4),
            "p50": round(float(np.percentile(v, 50)), 4),
            "p90": round(float(np.percentile(v, 90)), 4),
            "max": round(float(v.max()), 4)}


def _region_report(rgba, a0, bg_model, x0, y0, x1, y1, d, chroma, lum_delta):
    from gridlock.topology import label_components

    h, w = a0.fg.shape
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    box = np.zeros((h, w), bool)
    box[y0:y1, x0:x1] = True
    fg_sel = box & a0.fg
    bg_sel = box & ~a0.fg
    outer_bg = ~a0.fg
    nb = np.zeros_like(fg_sel)
    nb[1:, :] |= fg_sel[:-1, :]; nb[:-1, :] |= fg_sel[1:, :]
    nb[:, 1:] |= fg_sel[:, :-1]; nb[:, :-1] |= fg_sel[:, 1:]
    touches_border = (y0 == 0 or x0 == 0 or y1 == h or x1 == w)
    lab, n = label_components(a0.fg, conn8=True)
    main = int(np.argmax(np.bincount(lab.reshape(-1), minlength=n + 1)[1:])) + 1
    connected_main = bool((lab[fg_sel] == main).any()) if fg_sel.any() else False
    rgb_med = np.median(rgba[:, :, :3][fg_sel], axis=0) if fg_sel.any() else None
    bg_rgb_med = np.median(rgba[:, :, :3][bg_sel], axis=0) if bg_sel.any() else None
    out = {
        "bbox": [x0, y0, x1, y1],
        "fg_pixels": int(fg_sel.sum()),
        "bg_pixels": int(bg_sel.sum()),
        "chroma": _stats(chroma[fg_sel]),
        "lum_delta_vs_bg": _stats(lum_delta[fg_sel]),
        "d_bg": _stats(d[fg_sel]),
        "median_rgb": None if rgb_med is None else [int(round(float(v))) for v in rgb_med],
        "median_bg_rgb": None if bg_rgb_med is None else [int(round(float(v))) for v in bg_rgb_med],
        "touches_outer_bg": bool((nb & outer_bg).any()) or bool(touches_border),
        "connected_to_main_fg": connected_main,
    }
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inspect foreground pixels vs background model")
    ap.add_argument("image")
    ap.add_argument("--bg-model", default="gradient", choices=["corner", "gradient"])
    ap.add_argument("--bg-tolerance", type=float, default=0.06)
    ap.add_argument("--bbox", default=None, help="x0,y0,x1,y1 (pixels)")
    ap.add_argument("--top", type=int, default=5,
                    help="auto mode: number of largest low-chroma fg patches to list")
    args = ap.parse_args(argv)

    from gridlock.preprocess import (A0Result, _shadow_fields, step_a0,
                                     step_a0_gradient)
    from gridlock.topology import label_components

    rgba = _load_rgba(Path(args.image))
    warns: list[str] = []
    if args.bg_model == "gradient":
        a0 = step_a0_gradient(rgba, tau_bg=args.bg_tolerance, warnings_out=warns)
    else:
        a0 = step_a0(rgba, tau_bg=args.bg_tolerance, warnings_out=warns)
    d, chroma, lum_delta = _shadow_fields(rgba, a0, args.bg_model)
    summary = {
        "image": str(args.image), "shape": list(rgba.shape[:2]),
        "bg_model": args.bg_model, "bg_mode": a0.bg_mode,
        "effective_tau": None if a0.effective_tau is None else round(float(a0.effective_tau), 4),
        "effective_tau_reason": a0.effective_tau_reason,
        "fg_pixels": int(a0.fg.sum()),
    }
    if args.bbox:
        x0, y0, x1, y1 = [int(v) for v in args.bbox.split(",")]
        summary["region"] = _region_report(rgba, a0, args.bg_model, x0, y0, x1, y1,
                                           d, chroma, lum_delta)
    else:
        neutral = a0.fg & (chroma <= 0.02)
        lab, n = label_components(neutral, conn8=True)
        areas = np.bincount(lab.reshape(-1), minlength=n + 1)
        order = sorted(range(1, n + 1), key=lambda i: -int(areas[i]))[:args.top]
        patches = []
        for i in order:
            sel = lab == i
            ys, xs = np.nonzero(sel)
            patches.append({
                "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                "pixels": int(areas[i]),
                "area_ratio": round(float(areas[i]) / max(1.0, float(a0.fg.sum())), 4),
                "d_p50": round(float(np.percentile(d[sel], 50)), 4),
                "d_p90": round(float(np.percentile(d[sel], 90)), 4),
                "lum_delta_p50": round(float(np.median(lum_delta[sel])), 4),
                "chroma_p90": round(float(np.percentile(chroma[sel], 90)), 4),
            })
        summary["neutral_fg_patches"] = patches
        summary["neutral_fg_pixels"] = int(neutral.sum())
        summary["chroma_all_fg"] = _stats(chroma[a0.fg])
        summary["lum_delta_all_fg"] = _stats(lum_delta[a0.fg])
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
