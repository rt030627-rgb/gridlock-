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
    f = _frame()  # height 8
    out, log = correct_height(f, 16, ["#000000"], max_iters=2)
    assert log["attempts"][0]["height"] == 8
    assert out.shape[0] >= f.shape[0]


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
