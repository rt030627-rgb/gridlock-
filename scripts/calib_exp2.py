"""v0.3.0 Step 4 Stretch experiment — second-derivative boundary signal.

Calibration split ONLY (never split=evaluation). Variants:
  base          — current engine
  d2_a0.2       — add w2*|second derivative| profile to the gradient profile
  d2_a0.5
Usage: python3 scripts/calib_exp2.py <variant>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def patch_profiles(w2: float):
    import gridlock.grid_recover as gr
    from gridlock.color_arr import rgb8_to_oklab_arr

    def _profiles2(rgba, fg, w_alpha=0.5, chunk_rows=64):
        h, w = rgba.shape[:2]
        P_x = np.zeros(w, dtype=np.float64)
        R_x = np.zeros(w, dtype=np.float64)
        P_y = np.zeros(h, dtype=np.float64)
        R_y = np.zeros(h, dtype=np.float64)
        chunk = max(1, int(chunk_rows))
        prev_lab = prev_a = prev_fg = None
        for y0 in range(0, h, chunk):
            y1 = min(h, y0 + chunk)
            strip = rgba[y0:y1]
            lab = rgb8_to_oklab_arr(strip[:, :, :3])
            a = strip[:, :, 3].astype(np.float64)
            f = fg[y0:y1]

            # first difference (existing)
            d_lab_x = np.sqrt(((lab[:, 1:] - lab[:, :-1]) ** 2).sum(axis=-1))
            d_a_x = np.abs(a[:, 1:] - a[:, :-1]) / 255.0
            mask_x = f[:, 1:] | f[:, :-1]
            gx = np.where(mask_x, d_lab_x + w_alpha * d_a_x, 0.0)
            P_x[1:] += gx.sum(axis=0)
            R_x[1:] += mask_x.sum(axis=0)

            # second difference along x (v0.3.0 Stretch): |lab[i-1]-2lab[i]+lab[i+1]|
            if w >= 3:
                sd = np.sqrt(((lab[:, :-2] - 2 * lab[:, 1:-1] + lab[:, 2:]) ** 2).sum(axis=-1))
                sd_a = np.abs(a[:, :-2] - 2 * a[:, 1:-1] + a[:, 2:]) / 255.0
                m2 = f[:, :-2] | f[:, 1:-1] | f[:, 2:]
                g2 = np.where(m2, sd + w_alpha * sd_a, 0.0)
                P_x[1:-1] += w2 * g2.sum(axis=0)

            if y1 - y0 > 1:
                d_lab_y = np.sqrt(((lab[1:] - lab[:-1]) ** 2).sum(axis=-1))
                d_a_y = np.abs(a[1:] - a[:-1]) / 255.0
                mask_y = f[1:] | f[:-1]
                gy = np.where(mask_y, d_lab_y + w_alpha * d_a_y, 0.0)
                P_y[y0 + 1:y1] += gy.sum(axis=1)
                R_y[y0 + 1:y1] += mask_y.sum(axis=1)

            if prev_lab is not None:
                d_lab_s = np.sqrt(((lab[0] - prev_lab) ** 2).sum(axis=-1))
                d_a_s = np.abs(a[0] - prev_a) / 255.0
                mask_s = f[0] | prev_fg
                gy = np.where(mask_s, d_lab_s + w_alpha * d_a_s, 0.0)
                P_y[y0] += gy.sum()
                R_y[y0] += mask_s.sum()

            prev_lab = lab[-1]
            prev_a = a[-1]
            prev_fg = f[-1]
        return P_x, R_x, P_y, R_y

    gr._profiles = _profiles2


def evaluate(cats, split="calibration"):
    from gridlock.bench.generator import build_originals, corrupt
    from gridlock.pipeline import run_stage_a

    origs = [o for o in build_originals() if o.split == split and o.logical_w <= 32]
    out = {}
    for cat in cats:
        ok = 0
        for o in origs:
            im, _ = corrupt(o, cat, k=6, seed=7)
            rgba = np.asarray(im.convert("RGBA")).copy()
            r = run_stage_a(rgba, palette_size=16)
            hh, ww = r.idx.shape
            ok += int(ww in (o.logical_w, o.logical_w + 1) and hh in (o.logical_h, o.logical_h + 1))
        out[cat] = round(ok / len(origs), 4)
    return out


if __name__ == "__main__":
    variant = sys.argv[1] if len(sys.argv) > 1 else "base"
    cats = ["clean_nearest", "bilinear", "bicubic", "scale_odd", "gaussian_noise",
            "salt_pepper", "gaussian_blur", "jpeg_q60"]
    if variant.startswith("d2_"):
        patch_profiles(float(variant.split("_")[1]))
    print(json.dumps(evaluate(cats)))
