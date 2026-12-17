"""M3 tests: Mode A-Sheet, blueprint, 6-stage gates, height correction, packer, export."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.stage_b import (  # noqa: E402
    Blueprint,
    align_sheet_phase,
    aseprite_json,
    correct_height,
    gate_alpha_binary,
    gate_center_drift,
    gate_flicker,
    gate_ground_align,
    gate_height_drift,
    gate_loop_seam,
    gate_outline,
    gate_palette,
    gate_width_drift,
    pack_frames,
    split_sheet,
    un_premultiply,
    validate_blueprint,
)


def _frame(v=1, h=16, w=16):
    a = np.zeros((h, w), dtype=np.uint8)
    a[4:12, 4:12] = v
    return a


# --- Mode A-Sheet -----------------------------------------------------------

def test_split_sheet_horizontal():
    sheet = np.zeros((16, 64), dtype=np.uint8)
    sheet[4:12, 4:12] = 1
    sheet[4:12, 20:28] = 1
    parts = split_sheet(sheet, 4, "horizontal")
    assert len(parts) == 4
    assert parts[0] == (0, 0, 16, 16) and parts[3] == (48, 0, 16, 16)


def test_align_sheet_phase_finds_offset():
    ref = _frame()
    shifted = np.roll(ref, 1, axis=1)
    dx, dy = align_sheet_phase(shifted, ref)
    assert (dx, dy) == (-1, 0)


# --- glossary & blueprint ---------------------------------------------------

def test_blueprint_validate():
    bp = Blueprint(source_size=(16, 16), pitch=1.0, palette_hex=["#000000"], ground_y=12, center_x=8)
    assert validate_blueprint(bp, _frame()) == []
    bp2 = Blueprint(source_size=(16, 16), pitch=0.0, palette_hex=[], ground_y=-1, center_x=99)
    assert "blueprint_pitch_nonpositive" in validate_blueprint(bp2, _frame())


# --- gates -------------------------------------------------------------------

def test_gate_palette_ok_and_fail():
    assert gate_palette(np.array([[0, 1, 2]], dtype=np.uint8), np.zeros((2, 3))).ok
    assert not gate_palette(np.array([[0, 3]], dtype=np.uint8), np.zeros((2, 3))).ok


def test_gate_alpha_binary():
    assert gate_alpha_binary(np.array([[0, 1], [1, 0]])).ok
    assert not gate_alpha_binary(np.array([[0, 2]])).ok


def test_gate_height_ground_center_width():
    f = _frame()  # rows 4..11, cols 4..11
    assert gate_height_drift(f, 8, 0).ok
    assert not gate_height_drift(f, 12, 1).ok
    assert gate_ground_align(f, 12).ok
    assert not gate_ground_align(f, 16).ok
    assert gate_center_drift(f, 8, 1).ok
    assert gate_width_drift(f, 8, 0).ok


def test_gate_outline():
    # a square whose border ring is the reserved outline index 9
    f = np.zeros((16, 16), dtype=np.uint8)
    f[4:12, 4:12] = 1
    f[4, 4:12] = 9
    f[11, 4:12] = 9
    f[4:12, 4] = 9
    f[4:12, 11] = 9
    assert gate_outline(f, {9}).ok
    assert not gate_outline(f, set()).ok


def test_gate_flicker_and_seam():
    a = _frame(1)
    b = _frame(2)
    static = np.zeros_like(a, dtype=bool)
    assert gate_flicker([a, a], static).ok
    assert not gate_flicker([a, b], np.ones_like(a, dtype=bool)).ok
    dash = [a, a, a]
    assert gate_loop_seam(dash).ok


# --- height correction -------------------------------------------------------

def test_un_premultiply_floor():
    rgba = np.zeros((2, 2, 4), dtype=np.uint8)
    rgba[0, 0] = [100, 100, 100, 255]
    rgba[0, 1] = [50, 50, 50, 128]
    rgba[1, 0] = [10, 10, 10, 5]
    out = un_premultiply(rgba, 13)
    assert out[0, 0, 0] == 100
    assert out[0, 1, 0] >= 99  # restored upward
    assert out[1, 0, 3] == 0 and out[1, 0, 0] == 0


def test_correct_height_runs():
    # v0.2.5 Step 2: the legacy logical-nearest path is gone; frames_raw is required.
    f = _frame()  # height 8
    raw = np.zeros((16, 16, 4), dtype=np.uint8)
    raw[4:12, 4:12] = (255, 0, 0, 255)
    out, log = correct_height(f, 16, ["#000000", "#FF0000"], max_iters=1, frames_raw=raw)
    assert log["attempts"][0]["height"] == 8
    assert log["mode"] == "rgba"
    with pytest.raises(ValueError):
        correct_height(f, 16, ["#000000"], max_iters=2)


# --- packer ------------------------------------------------------------------

def test_packer_padding_margin_invariant():
    frames = [_frame() for _ in range(8)]
    with pytest.raises(ValueError):
        pack_frames(frames, padding=1, margin=1, extrude=1)
    with pytest.raises(ValueError):
        pack_frames(frames, padding=4, margin=0, extrude=1)


def test_packer_8_frames_layout():
    frames = [_frame() for _ in range(8)]
    p = pack_frames(frames)
    assert len(p["placements"]) == 8
    assert p["width"] > 0 and p["width"] <= 4096


def test_packer_multisheet():
    big = [np.zeros((1024, 1024), dtype=np.uint8) for _ in range(30)]
    p = pack_frames(big, max_size=4096)
    assert len(p["sheets"]) > 1


def test_aseprite_json_has_pivot_and_tag():
    frames = [_frame() for _ in range(8)]
    p = pack_frames(frames)
    j = aseprite_json(frames, p["placements"], ["#000000"], pivot=(8, 12), source_size=(16, 16))
    assert j["meta"]["frameTags"][0]["name"] == "default"
    assert j["meta"]["slices"][0]["keys"][0]["pivot"] == {"x": 8, "y": 12}
    assert len(j["frames"]) == 8


# --- A-10: zero-pad shift (no wrap-around) ----------------------------------

def test_shift_zero_pad_does_not_wrap():
    from gridlock.stage_b import shift_zero_pad

    a = np.zeros((4, 4), dtype=np.uint8)
    a[0, 0] = 1
    a[3, 3] = 2
    s = shift_zero_pad(a, 1, 0)
    assert s[0, 1] == 1 and s[0, 0] == 0      # right shift: last column wraps only with np.roll
    assert s[3, 0] == 0                        # right-edge pixel (3,3)=2 must fall off, not wrap
    s2 = shift_zero_pad(a, 0, 1)
    assert s2[1, 0] == 1 and s2[0, 3] == 0 and s2[0, 0] == 0


def test_align_sheet_phase_ignores_wrapped_border():
    from gridlock.stage_b import shift_zero_pad

    ref = np.zeros((8, 8), dtype=np.uint8)
    ref[2:6, 2:6] = 1
    # shift by +1 without wrap; np.roll would have put a stray column at x=0
    moved = shift_zero_pad(ref, 1, 0)
    dx, dy = align_sheet_phase(moved, ref)
    assert (dx, dy) == (-1, 0)


# --- A-09/A-10: RGBA height correction path ---------------------------------

def test_correct_height_rgba_path_runs_stage_a_locked():
    from gridlock.pipeline import run_stage_a

    o = [x for x in __import__("gridlock.bench.generator", fromlist=["build_originals"]).build_originals()
         if x.split == "evaluation"][0]
    from gridlock.bench.generator import corrupt

    im, _ = corrupt(o, "clean_nearest", k=6, seed=7)
    raw = np.asarray(im.convert("RGBA")).copy()
    r = run_stage_a(raw, palette_size=16)
    # ask for a different height: the loop must re-run Stage A on the RGBA path
    out, log = correct_height(r.idx, 10, r.palette.hexes, max_iters=2, frames_raw=raw)
    assert log["mode"] == "rgba"
    if not log["ok"]:
        assert len(log["attempts"]) == 2
        assert all("bbox" in a for a in log["attempts"])
    else:
        assert log["attempts"][0]["iter"] == 0


def test_palette_lock_assignment_uses_given_colours():
    from gridlock.palette import palette_from_rgb

    p = palette_from_rgb([(255, 0, 0), (0, 0, 255)])
    assert p.k == 2 and p.hexes == ["#FF0000", "#0000FF"]
