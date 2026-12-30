"""GridLock 3.0 Step 3 — set-wide palette (shared_union) and drift report (spec §3)."""

from __future__ import annotations

import numpy as np
import pytest

from gridlock.anim_input import AnimError, AnimFrame, AnimSet
from gridlock.anim_palette import (
    DRIFT_MEAN_THRESHOLD,
    DRIFT_PIXEL_DELTA_E,
    build_union_palette,
    drift_report,
    drift_warnings,
)
from gridlock.anim_set import run_anim_set
from gridlock.color_arr import rgb8_to_oklab_arr
from gridlock.palette import palette_from_rgb

PAL = np.array([[200, 30, 30], [30, 180, 60], [40, 60, 220], [230, 220, 40], [20, 20, 20]], dtype=np.uint8)


def _art(seed: int, rows: int = 4, cols: int = 4, pitch: int = 8, palette: np.ndarray | None = None) -> np.ndarray:
    rng = np.random.default_rng(seed)
    pal = PAL if palette is None else palette
    grid = rng.integers(0, len(pal), size=(rows, cols))
    img = np.zeros((rows * pitch, cols * pitch, 4), dtype=np.uint8)
    for r in range(rows):
        for c in range(cols):
            img[r * pitch : (r + 1) * pitch, c * pitch : (c + 1) * pitch, :3] = pal[grid[r, c]]
            img[r * pitch : (r + 1) * pitch, c * pitch : (c + 1) * pitch, 3] = 255
    return img


def _set(frames: list[np.ndarray]) -> AnimSet:
    h, w = frames[0].shape[0], frames[0].shape[1]
    return AnimSet(
        frames=[AnimFrame(index=i, rgba=f, duration_ms=100) for i, f in enumerate(frames)],
        source_kind="folder", width=w, height=h, durations_ms=[100] * len(frames),
    )


def test_union_palette_takes_colours_from_every_frame():
    # frame 0 has red/green only, frame 1 adds blue/yellow
    pal0 = np.array([[200, 30, 30], [30, 180, 60]], dtype=np.uint8)
    pal1 = np.array([[40, 60, 220], [230, 220, 40]], dtype=np.uint8)
    anim = _set([_art(1, palette=pal0), _art(2, palette=pal1)])
    up = build_union_palette(anim, palette_size=8)
    assert up is not None
    # every colour of both frames is within a small distance of the union palette
    for f in anim.frames:
        rgb = f.rgba[..., :3][f.rgba[..., 3] > 0]
        lab = rgb8_to_oklab_arr(rgb)
        d = np.sqrt(((lab[:, None, :] - up.oklab[None, :, :]) ** 2).sum(-1)).min(axis=1)
        assert float(d.mean()) < 0.01


def test_run_anim_set_defaults_to_shared_union_palette():
    anim = _set([_art(1), _art(4), _art(5)])
    res = run_anim_set(anim)
    assert res.palette_source == "union"
    assert len(res.palette_hexes) >= 1
    assert len(res.drift) == 3
    for fr in res.frames:
        assert list(fr.result.palette.hexes) == res.palette_hexes


def test_palette_file_takes_priority_over_union():
    anim = _set([_art(1), _art(4)])
    lock = [(1, 2, 3), (250, 250, 250)]
    res = run_anim_set(anim, palette_lock=lock)
    assert res.palette_source == "file"
    assert res.palette_hexes == ["#010203", "#FAFAFA"]
    for fr in res.frames:
        assert list(fr.result.palette.hexes) == ["#010203", "#FAFAFA"]


def test_per_frame_mode_keeps_own_palettes():
    anim = _set([_art(1), _art(4)])
    res = run_anim_set(anim, palette_mode="per_frame")
    assert res.palette_source == "per_frame"
    assert res.palette_hexes == []
    assert res.drift == []


def test_bad_palette_mode_is_an_error():
    anim = _set([_art(1)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim, palette_mode="nope")
    assert e.value.code == "E_ANIM_PALETTE_MODE"


def test_drift_report_and_warning_for_a_frame_far_from_the_palette():
    # a 1-colour palette cannot cover a frame with 5 very different colours
    anim = _set([_art(1), _art(4)])
    res = run_anim_set(anim, palette_size=1)
    assert res.palette_source == "union"
    assert len(res.drift) == 2
    assert any(d["mean_delta_e"] > DRIFT_MEAN_THRESHOLD for d in res.drift)
    assert any("palette_drift" in w for w in res.warnings)


def test_drift_report_values_on_a_known_colour():
    # palette = exact red; a frame that is pure red → zero drift
    f = np.zeros((4, 4, 4), dtype=np.uint8)
    f[..., 0] = 255
    f[..., 3] = 255
    anim = _set([f])
    pal = palette_from_rgb([(255, 0, 0)])
    rep = drift_report(anim, pal)
    assert rep[0]["mean_delta_e"] < 0.01
    assert rep[0]["over_ratio"] == 0.0
    assert drift_warnings(rep) == []


def test_drift_report_flags_pixels_over_the_delta_e_cut():
    f = np.zeros((4, 4, 4), dtype=np.uint8)
    f[..., 0] = 255
    f[..., 3] = 255
    anim = _set([f])
    pal = palette_from_rgb([(0, 0, 255)])     # blue palette vs red pixels
    rep = drift_report(anim, pal)
    assert rep[0]["over_ratio"] == 1.0
    assert rep[0]["mean_delta_e"] > DRIFT_PIXEL_DELTA_E
    w = drift_warnings(rep)
    assert len(w) == 1 and "palette_drift" in w[0]


def test_transparent_frame_has_zero_drift():
    blank = np.zeros((8, 8, 4), dtype=np.uint8)
    anim = _set([blank, _art(1)])
    res = run_anim_set(anim)
    assert res.drift[0]["opaque_px"] == 0
    assert res.drift[0]["mean_delta_e"] == 0.0
