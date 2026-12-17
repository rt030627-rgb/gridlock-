"""Step 3 helper: candidate recall on split=calibration (never evaluation).

For each failing category and each calibration original, checks whether the
true pitch (k for bilinear/bicubic/noise, k+0.3 for scale_odd) is present in
the merged candidate list of each axis, and what candidates_for returns.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.bench.generator import build_originals, corrupt  # noqa: E402
from gridlock.grid_recover import (  # noqa: E402
    _autocorr_candidates, _fft_peaks, _normalise, _profiles, _run_length_candidates,
)
from gridlock.pipeline import run_stage_a  # noqa: E402
from gridlock.preprocess import step_a0  # noqa: E402


def candidates_for(profile, rgba, axis, length, top_candidates=12):
    quota = max(1, top_candidates // 3)
    ff_int, ff_flt = _fft_peaks(profile, length)
    ff = ff_int[:quota]
    ac = _autocorr_candidates(profile, max_lag=max(2, min(length // 2, 512)), top=quota)
    rl = _run_length_candidates(rgba, axis=axis, top=quota)

    def _push(dst, kk):
        if 2 <= kk < length and all(abs(kk - m) > 1 for m in dst):
            dst.append(float(kk)); return True
        return False

    def _push_float(dst, kk):
        if 2 <= kk < length and all(abs(kk - m) >= 0.15 for m in dst):
            dst.append(float(kk)); return True
        return False

    merged = []
    for group in (ff, ac, rl):
        for kk in group:
            _push(merged, kk)
    seeds = list(merged)
    for p in seeds[:6]:
        for div in (2, 3, 4):
            if p % div == 0:
                _push(merged, p // div)
    for kk in ff_flt[:1]:
        if any(abs(kk - m) <= 0.35 for m in merged):
            _push_float(merged, kk)
    return merged[: top_candidates + 6], (ff, ac, rl, ff_flt)


def main():
    origs = [o for o in build_originals() if o.split == "calibration" and o.logical_w <= 32]
    cats = ["scale_odd", "bilinear", "bicubic", "gaussian_noise", "salt_pepper"]
    for cat in cats:
        hits = axes_total = 0
        print("==", cat)
        for o in origs:
            im, meta = corrupt(o, cat, k=6, seed=7)
            rgba = np.asarray(im.convert("RGBA")).copy()
            a0 = step_a0(rgba)
            P_x, R_x, P_y, R_y = _profiles(rgba, a0.fg)
            rows_has = a0.fg.any(axis=1); cols_has = a0.fg.any(axis=0)
            y_lo = int(np.argmax(rows_has)); y_hi = int(rgba.shape[0]-1-int(np.argmax(rows_has[::-1])))
            x_lo = int(np.argmax(cols_has)); x_hi = int(rgba.shape[1]-1-int(np.argmax(cols_has[::-1])))
            Pn_x = _normalise(P_x, R_x, float(y_hi-y_lo+1)); Pn_y = _normalise(P_y, R_y, float(x_hi-x_lo+1))
            truth = meta["scale"] if cat == "scale_odd" else 6.0
            ok_axes = []
            for axis, Pn, length in ((1, Pn_x, rgba.shape[1]), (0, Pn_y, rgba.shape[0])):
                cands, _ = candidates_for(Pn, rgba, axis, length)
                hit = any(abs(c - truth) <= 0.35 for c in cands)
                ok_axes.append((hit, [round(c,2) for c in cands]))
                axes_total += 1; hits += int(hit)
            r = run_stage_a(rgba, palette_size=16)
            print(f"  {o.name:22s} truth={truth} hit={ [h for h,_ in ok_axes] } grid={r.idx.shape} "
                  f"cands_x={ok_axes[0][1][:8]}")
        print(f"  recall = {hits}/{axes_total}")


if __name__ == "__main__":
    main()
