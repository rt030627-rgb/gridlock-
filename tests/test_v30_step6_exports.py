"""GridLock 3.0 Step 6 — animation exports (spec §6)."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image

from gridlock.anim_export import (
    build_anim_aseprite,
    build_anim_sheet_zip,
    build_frames_zip,
    build_preview_gif,
    patch_sheet_animation,
    resolve_exports,
)
from gridlock.anim_input import AnimError
from gridlock.aseprite_io import compose_from_aseprite, parse_aseprite

PAL = ["#FF0000", "#00FF00", "#0000FF"]


def _frame(blocks, h: int = 6, w: int = 6) -> np.ndarray:
    a = np.zeros((h, w), dtype=np.uint8)
    for r0, r1, c0, c1, v in blocks:
        a[r0:r1, c0:c1] = v
    return a


def test_resolve_exports():
    assert resolve_exports("sheet") == ["sheet"]
    assert resolve_exports("frames") == ["frames"]
    assert resolve_exports("aseprite") == ["aseprite"]
    assert resolve_exports("all") == ["sheet", "frames", "aseprite"]
    assert resolve_exports(None) == ["sheet"]
    with pytest.raises(AnimError) as e:
        resolve_exports("bogus")
    assert e.value.code == "E_ANIM_EXPORT"


def test_frames_zip_has_1x_indexed_pngs_and_meta():
    f0 = _frame([(0, 2, 0, 2, 1)])
    f1 = _frame([(2, 4, 2, 4, 2)])
    z = build_frames_zip([f0, f1], PAL, durations_ms=[80, 120])
    zf = zipfile.ZipFile(io.BytesIO(z))
    names = zf.namelist()
    assert "frames/frame_00.png" in names and "frames/frame_01.png" in names
    assert "frames.json" in names
    im = Image.open(io.BytesIO(zf.read("frames/frame_00.png")))
    assert im.size == (6, 6)
    assert im.mode == "P"
    meta = json.loads(zf.read("frames.json"))
    assert [fr["duration"] for fr in meta["frames"]] == [80, 120]
    assert meta["palette"] == PAL


def test_frames_zip_scale_upscales_nearest():
    f0 = _frame([(0, 1, 0, 1, 1)], h=2, w=2)
    z = build_frames_zip([f0], PAL, scale=4)
    zf = zipfile.ZipFile(io.BytesIO(z))
    im = Image.open(io.BytesIO(zf.read("frames/frame_00.png")))
    assert im.size == (8, 8)


def test_multi_frame_aseprite_round_trips_frames_and_layers():
    f0 = _frame([(0, 2, 0, 2, 1), (4, 6, 4, 6, 2)])
    f1 = _frame([(0, 2, 1, 3, 1), (4, 6, 4, 6, 2)])
    m0 = np.zeros((6, 6), dtype=np.int32); m0[0:2, 0:2] = 1; m0[4:6, 4:6] = 2
    m1 = np.zeros((6, 6), dtype=np.int32); m1[0:2, 1:3] = 1; m1[4:6, 4:6] = 2
    data = build_anim_aseprite([f0, f1], PAL, part_maps=[m0, m1],
                               names=["Part 1", "Part 2"], durations_ms=[70, 90])
    parsed = parse_aseprite(data)
    assert parsed["frames"] == 2
    assert parsed["durations"] == [70, 90]
    assert [l["name"] for l in parsed["layers"]] == ["Part 1", "Part 2"]
    assert np.array_equal(compose_from_aseprite(parsed, frame=0), f0)
    assert np.array_equal(compose_from_aseprite(parsed, frame=1), f1)
    assert {c["frame"] for c in parsed["cels"]} == {0, 1}


def test_multi_frame_aseprite_unknown_layer_and_default_layer():
    f0 = _frame([(0, 2, 0, 2, 1)])
    m0 = np.full((6, 6), -1, dtype=np.int32)
    m0[0:2, 0:2] = 1
    data = build_anim_aseprite([f0], PAL, part_maps=[m0], names=["Part 1"])
    parsed = parse_aseprite(data)
    assert [l["name"] for l in parsed["layers"]] == ["Part 1", "unknown"]
    plain = build_anim_aseprite([f0], PAL)
    p2 = parse_aseprite(plain)
    assert [l["name"] for l in p2["layers"]] == ["Layer 1"]
    assert np.array_equal(compose_from_aseprite(p2, frame=0), f0)


def test_preview_gif():
    f0 = _frame([(0, 2, 0, 2, 1)])
    f1 = _frame([(2, 4, 2, 4, 2)])
    gif = build_preview_gif([f0, f1], PAL, durations_ms=[50, 60], scale=4)
    im = Image.open(io.BytesIO(gif))
    assert im.size == (24, 24)
    assert getattr(im, "n_frames", 1) == 2
    im.seek(1)
    assert im.info.get("duration") == 60
    # frame 0 opaque, frame 1 transparent: the cut must survive in the preview too
    f_op = np.ones((8, 8), np.uint8)          # frame 0 fully opaque (a flash)
    f_cut = np.zeros((8, 8), np.uint8)        # frame 1 fully cut away
    gif2 = build_preview_gif([f_op, f_cut], PAL, durations_ms=[50, 60], scale=4)
    im2 = Image.open(io.BytesIO(gif2))
    im2.seek(0)
    assert (np.array(im2.convert("RGBA"))[..., 3] == 0).mean() == 0.0
    im2.seek(1)
    assert (np.array(im2.convert("RGBA"))[..., 3] == 0).mean() == 1.0


def test_sheet_zip_gets_the_animation_block_and_durations():
    f0 = _frame([(0, 2, 0, 2, 1)])
    f1 = _frame([(2, 4, 2, 4, 2)])
    anim = {"ref_frame": 0, "loop": 0, "durations_ms": [80, 120],
            "airborne": [], "part_tracks": [{"id": 1, "name": "Part 1"}]}
    z = build_anim_sheet_zip([f0, f1], PAL, durations_ms=[80, 120],
                             pitch=(2.0, 2.0), pitch_source="ref", animation=anim)
    zf = zipfile.ZipFile(io.BytesIO(z))
    assert {"sheet.png", "sheet.json", "palette.gpl"} <= set(zf.namelist())
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["animation"]["ref_frame"] == 0
    assert js["meta"]["animation"]["part_tracks"][0]["name"] == "Part 1"
    assert [fr["duration"] for fr in js["frames"]] == [80, 120]


def test_patch_sheet_animation_keeps_other_members():
    f0 = _frame([(0, 2, 0, 2, 1)])
    z = build_anim_sheet_zip([f0], PAL)
    z2 = patch_sheet_animation(z, {"ref_frame": 0}, durations_ms=[33])
    zf = zipfile.ZipFile(io.BytesIO(z2))
    assert set(zf.namelist()) == set(zipfile.ZipFile(io.BytesIO(z)).namelist())
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["animation"] == {"ref_frame": 0}
    assert js["frames"][0]["duration"] == 33
