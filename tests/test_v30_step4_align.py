"""GridLock 3.0 Step 4 — baseline / canvas alignment (spec §4)."""

from __future__ import annotations

import numpy as np
import pytest

from gridlock.anim_align import (
    ALIGN_MODES,
    align_frames,
    parse_airborne,
    resolve_align_mode,
)
from gridlock.anim_input import AnimError


def _frame(h: int, w: int, rows: tuple[int, int] | None = None, cols: tuple[int, int] | None = None) -> np.ndarray:
    """A 1× index grid with an opaque block on the given rows/cols."""
    a = np.zeros((h, w), dtype=np.uint8)
    if rows is not None:
        r0, r1 = rows
        c0, c1 = cols if cols is not None else (0, w)
        a[r0:r1, c0:c1] = 1
    return a


def test_resolve_align_mode_auto_by_source_kind():
    assert resolve_align_mode("auto", "gif") == "none"
    assert resolve_align_mode("auto", "apng") == "none"
    assert resolve_align_mode("auto", "webp") == "none"
    assert resolve_align_mode("auto", "sheet") == "none"
    assert resolve_align_mode("auto", "folder") == "baseline"
    assert resolve_align_mode("center", "gif") == "center"
    assert resolve_align_mode(None, "folder") == "baseline"
    with pytest.raises(AnimError) as e:
        resolve_align_mode("bogus", "gif")
    assert e.value.code == "E_ANIM_ALIGN"


def test_parse_airborne():
    assert parse_airborne(None) == []
    assert parse_airborne("3,4") == [3, 4]
    assert parse_airborne("4, 3,3") == [3, 4]
    assert parse_airborne([2, 0]) == [0, 2]
    with pytest.raises(AnimError) as e:
        parse_airborne("3,x")
    assert e.value.code == "E_ANIM_ALIGN"


def test_baseline_puts_every_grounded_frame_on_one_line():
    a0 = _frame(6, 4, rows=(0, 3))    # ground = 3
    a1 = _frame(6, 4, rows=(0, 5))    # ground = 5
    res = align_frames([a0, a1], "baseline", source_kind="folder")
    assert res.mode == "baseline" and res.baseline == 5
    assert res.shifts == [2, 0]
    for a in res.idx:
        ys = np.nonzero(a.any(axis=1))[0]
        assert int(ys.max() + 1) == 5
    assert res.canvas == (8, 4)       # max(baseline 5, 2+6=8, 0+6=6)


def test_airborne_frames_are_not_shifted_and_do_not_set_the_baseline():
    a0 = _frame(6, 4, rows=(0, 3))    # ground 3
    a1 = _frame(6, 4, rows=(0, 5))    # ground 5 — but airborne
    a2 = _frame(6, 4, rows=(0, 4))    # ground 4
    res = align_frames([a0, a1, a2], "baseline", source_kind="folder", airborne="1")
    assert res.airborne == [1]
    assert res.baseline == 4          # frame 1 excluded
    assert res.shifts == [1, 0, 0]
    # airborne frame content is not shifted (it is only padded to the common canvas)
    assert np.array_equal(res.idx[1][: a1.shape[0]], a1)
    assert res.shifts[1] == 0


def test_none_mode_does_not_move_frames():
    a0 = _frame(6, 4, rows=(0, 3))
    a1 = _frame(6, 4, rows=(2, 5))
    res = align_frames([a0, a1], "none", source_kind="gif")
    assert res.mode == "none" and res.shifts == [0, 0]
    assert np.array_equal(res.idx[0], a0) and np.array_equal(res.idx[1], a1)


def test_auto_uses_baseline_for_a_folder_and_none_for_a_gif():
    a0 = _frame(6, 4, rows=(0, 3))
    a1 = _frame(6, 4, rows=(0, 5))
    f = align_frames([a0, a1], "auto", source_kind="folder")
    assert f.mode == "baseline" and f.shifts == [2, 0]
    g = align_frames([a0, a1], "auto", source_kind="gif")
    assert g.mode == "none" and g.shifts == [0, 0]


def test_center_aligns_the_horizontal_bounding_box_centre():
    a0 = _frame(4, 8, rows=(0, 2), cols=(0, 2))   # centre 1.0
    a1 = _frame(4, 8, rows=(0, 2), cols=(5, 8))   # centre 6.5
    res = align_frames([a0, a1], "center", source_kind="folder")
    centres = []
    for a in res.idx:
        xs = np.nonzero(a.any(axis=0))[0]
        centres.append((xs.min() + xs.max() + 1) / 2.0)
    assert abs(centres[0] - centres[1]) <= 1.0
    assert any(s != 0 for s in res.shifts_x)


def test_airborne_out_of_range_is_an_error():
    a0 = _frame(4, 4, rows=(0, 2))
    with pytest.raises(AnimError) as e:
        align_frames([a0], "baseline", source_kind="folder", airborne="5")
    assert e.value.code == "E_ANIM_ALIGN"


def test_meta_records_the_spec_fields():
    a0 = _frame(6, 4, rows=(0, 3))
    a1 = _frame(6, 4, rows=(0, 5))
    res = align_frames([a0, a1], "baseline", source_kind="folder")
    m = res.meta()
    assert m["baseline_aligned"] is True
    assert m["baseline"] == 5
    assert m["baseline_shifts"] == [2, 0]
    assert m["airborne"] == []
    res_air = align_frames([a0, a1], "baseline", source_kind="folder", airborne="1")
    assert res_air.meta()["baseline"] == 3 and res_air.meta()["airborne"] == [1]
    none = align_frames([a0, a1], "none", source_kind="gif").meta()
    assert "baseline_aligned" not in none
    assert ALIGN_MODES == ("auto", "baseline", "none", "center")
