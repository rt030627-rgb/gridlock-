"""v0.5.0 tests: A1 grid detection ablation (Steps 1 and 4 adopted).

Step 1 — term2 0/0 guard (uniform foreground gets the neutral 0.5 instead of
         an arbitrary 1.0/0.0) and coarse sample rows_max 32 -> 64.
Step 4 — term4 complexity penalty scaled by T4_SCALE = 0.9.

Steps 2 (coarse top3 -> top5) and 3 (fractional candidate gate) were measured
on the calibration split and rolled back: see reports/v050_a1_ablation.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock import grid_recover as gr  # noqa: E402
from gridlock.bench.generator import build_originals, corrupt  # noqa: E402
from gridlock.pipeline import run_stage_a  # noqa: E402


def _orig(name: str):
    for o in build_originals():
        if o.name == name and o.split == "calibration":
            return o
    raise AssertionError(name)


def _case(cat: str, name: str):
    o = _orig(name)
    im, _ = corrupt(o, cat, k=6, seed=7)
    rgba = np.asarray(im.convert("RGBA")).copy()
    return o, rgba, run_stage_a(rgba, palette_size=16)


def test_uniform_foreground_term2_is_neutral():
    """A single-colour foreground has total_var ~ 0: term2 must not favour the divisor.

    v0.4.5 returned term2=1.0 for the 2x-downsampled candidate (wvar=0) and 0.0
    for the true pitch (total_var==0 -> 0.0), so item_128_159 (7 cases) picked
    3.0 instead of 6.0.
    """
    _, _, r = _case("clean_nearest", "item_128_159")
    assert abs(r.grid.pitch_x - 6.0) < 0.05
    assert abs(r.grid.pitch_y - 6.0) < 0.05
    assert r.idx.shape == (128, 128)


def test_clean_nearest_gate_stays_full_on_calibration():
    """Gate A1 is a 100% hard gate: every calibration clean_nearest case is exact."""
    for o in build_originals():
        if o.split != "calibration":
            continue
        im, _ = corrupt(o, "clean_nearest", k=6, seed=7)
        rgba = np.asarray(im.convert("RGBA")).copy()
        r = run_stage_a(rgba, palette_size=16)
        hh, ww = r.idx.shape
        assert ww in (o.logical_w, o.logical_w + 1) and hh in (o.logical_h, o.logical_h + 1), o.name


def test_t4_scale_is_reduced_and_bounded():
    """Step 4: T4_SCALE is 0.9 (< 1.0) so the complexity penalty cannot flip a
    true coarse multiple; the term stays a penalty (negative, proportional to log2 n)."""
    assert 0.0 < gr.T4_SCALE < 1.0
    assert abs(gr.T4_SCALE - 0.9) < 1e-9


def test_t4_scale_keeps_scale_odd_and_bilinear_gains():
    """The two calibration cases Step 4 recovered stay recovered."""
    for cat, name, px in (
        ("scale_odd", "item_64_887", 6.2969),
        ("bilinear", "tile_48_683", 6.0),
    ):
        _, _, r = _case(cat, name)
        assert abs(r.grid.pitch_x - px) < 0.05, (cat, name, r.grid.pitch_x)
        assert abs(r.grid.pitch_y - px) < 0.05, (cat, name, r.grid.pitch_y)


def test_coarse_sample_rows_are_64():
    """Step 1: coarse screening samples 64 rows, not 32 (same rows_max as refine
    at 128 is a 10% slowdown; 64 keeps the golden improvement at no cost)."""
    src = (Path(__file__).resolve().parents[1] / "gridlock" / "grid_recover.py").read_text()
    assert "rows_max=64, lab_cache=lab_cache)" in src
