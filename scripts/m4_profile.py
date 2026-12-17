"""v0.2.5 Step 0: A1 internal profile (reports/m4_profile.json).

Times, on a 1024px image and on the 16MP (4000x4000) image used by
scripts/mem_budget.py:

  * A1 total (recover_grid) and its parts:
      - profiles        (_profiles: OKLab gradient profiles)
      - candidates      (_fft_peaks / _autocorr_candidates / _run_length_candidates)
      - phase_scan      (_phase_scan incl. the DP; count of calls by phase step)
      - dp_phase        (_dp_phase direct calls: coarse screen + 0.25px refine)
      - score terms     (the rest of score_candidate: comb contrast, purity, dE)
  * A2 (sample_cells) and A4 (clean_topology) from the pipeline's own timings.
  * cProfile top-10 functions of recover_grid for cross-checking.

Usage: python3 scripts/m4_profile.py
"""

from __future__ import annotations

import cProfile
import io
import json
import pstats
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import gridlock.grid_recover as gr  # noqa: E402
from gridlock.pipeline import run_stage_a  # noqa: E402


def _image(side: int) -> np.ndarray:
    """Same synthetic sprite pattern as mem_budget.make_16mp, scaled to `side`."""
    n = side // 8 if side % 80 else 80
    k = side // n
    small = np.random.default_rng(7).integers(1, 6, size=(n, n), dtype=np.uint8)
    big = np.kron(small, np.ones((k, k), dtype=np.uint8))
    pal = np.array([[0, 0, 0], [220, 60, 60], [60, 220, 90], [60, 110, 220],
                    [220, 200, 60], [140, 70, 200]], np.uint8)
    rgba = np.zeros((side, side, 4), np.uint8)
    rgba[..., :3] = pal[big]
    rgba[..., 3] = 255
    return rgba


class _Timer:
    def __init__(self):
        self.acc: dict[str, float] = {}
        self.calls: dict[str, int] = {}

    def wrap(self, name: str, fn):
        def inner(*a, **kw):
            t = time.perf_counter()
            try:
                return fn(*a, **kw)
            finally:
                self.acc[name] = self.acc.get(name, 0.0) + (time.perf_counter() - t) * 1000
                self.calls[name] = self.calls.get(name, 0) + 1
        return inner


def _profile_one(side: int) -> dict:
    rgba = _image(side)
    fg = np.ones(rgba.shape[:2], dtype=bool)

    tmr = _Timer()
    orig = {n: getattr(gr, n) for n in (
        "_profiles", "_fft_peaks", "_autocorr_candidates", "_run_length_candidates",
        "_phase_scan", "_dp_phase")}
    for n in orig:
        setattr(gr, n, tmr.wrap(n, orig[n]))
    try:
        t0 = time.perf_counter()
        res = gr.recover_grid(rgba, fg)
        total = (time.perf_counter() - t0) * 1000
    finally:
        for n, fn in orig.items():
            setattr(gr, n, fn)

    # cProfile cross-check on the same input
    pr = cProfile.Profile()
    pr.enable()
    gr.recover_grid(rgba, fg)
    pr.disable()
    s = io.StringIO()
    pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(12)
    top = []
    for line in s.getvalue().splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[0].isdigit() and parts[0].replace("/", "").isdigit():
            try:
                top.append({"func": parts[5].split("/")[-1],
                            "calls": int(parts[0].split("/")[0]),
                            "cum_ms": round(float(parts[3]) * 1000, 1)})
            except (ValueError, IndexError):
                pass

    # A2 / A4 timings from the real pipeline on the same image
    t0 = time.perf_counter()
    out = run_stage_a(rgba, palette_size=16)
    tim = out.report.timings_ms
    total_a = (time.perf_counter() - t0) * 1000

    a1 = {k: round(tmr.acc.get(k, 0.0), 1) for k in (
        "_profiles", "_fft_peaks", "_autocorr_candidates", "_run_length_candidates",
        "_phase_scan", "_dp_phase")}
    cand = a1["_fft_peaks"] + a1["_autocorr_candidates"] + a1["_run_length_candidates"]
    scan = a1["_phase_scan"]
    terms = max(0.0, total - a1["_profiles"] - cand - scan)
    return {
        "side": side, "pitch": [res.pitch_x, res.pitch_y], "grid": [res.cols, res.rows],
        "recover_grid_ms": round(total, 1),
        "a1_breakdown_ms": {
            "profiles": a1["_profiles"],
            "candidates": round(cand, 1),
            "phase_scan": round(scan, 1),
            "dp_phase_inside_scan": a1["_dp_phase"],
            "score_terms_rest": round(terms, 1),
        },
        "a1_calls": {k: tmr.calls.get(k, 0) for k in (
            "_fft_peaks", "_autocorr_candidates", "_run_length_candidates",
            "_phase_scan", "_dp_phase")},
        "pipeline_timings_ms": {k: round(v, 1) for k, v in tim.items()},
        "pipeline_total_ms": round(total_a, 1),
        "cprofile_top": top[:10],
    }


def main() -> int:
    rep = {"generated_for": "v0.2.5 Step 0 (m4_profile)", "cases": []}
    for side in (1024, 4000):
        rep["cases"].append(_profile_one(side))
    dest = ROOT / "reports" / "m4_profile.json"
    dest.write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for c in rep["cases"]:
        print(json.dumps({k: c[k] for k in ("side", "pitch", "grid", "recover_grid_ms",
                                            "a1_breakdown_ms", "pipeline_timings_ms")},
                         ensure_ascii=False))
    print(f"wrote {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
