"""GridLock 3.0 Step 5 — part identity across frames (spec §5)."""

from __future__ import annotations

import numpy as np
import pytest

from gridlock.anim_input import AnimError
from gridlock.anim_parts import UNKNOWN, track_parts

PAL = ["#FF0000", "#00FF00", "#0000FF", "#FFFF00"]
PROPOSE = {"min_part_px": 4}


def _grid(blocks, h: int = 10, w: int = 10) -> np.ndarray:
    a = np.zeros((h, w), dtype=np.uint8)
    for r0, r1, c0, c1, col in blocks:
        a[r0:r1, c0:c1] = col
    return a


def test_identical_frames_keep_the_same_parts():
    f = _grid([(0, 3, 0, 3, 1), (6, 9, 6, 9, 2)])
    res = track_parts([f, f], PAL, propose_kwargs=PROPOSE)
    assert len(res.names) == 2
    assert np.array_equal(res.part_maps[0], res.part_maps[1])
    assert [t["frames"] for t in res.tracks] == [[0, 1], [0, 1]]
    assert res.review == [] and res.unknown_px == [0, 0]


def test_a_small_move_keeps_the_part_id():
    f0 = _grid([(0, 4, 0, 4, 1)])           # 4x4 block
    f1 = _grid([(0, 4, 1, 5, 1)])           # shifted 1 col right → overlap 12/16 = 0.75
    res = track_parts([f0, f1], PAL, propose_kwargs=PROPOSE)
    assert len(res.names) == 1
    m1 = res.part_maps[1]
    assert int((m1 == 1).sum()) == 16       # moved cells + adjacent leftover cells stay part 1
    assert (m1 < 0).sum() == 0


def test_part_missing_in_a_frame_is_recorded():
    f0 = _grid([(0, 3, 0, 3, 1), (6, 9, 6, 9, 2)])
    f1 = _grid([(0, 3, 0, 3, 1)])
    res = track_parts([f0, f1], PAL, propose_kwargs=PROPOSE)
    t2 = [t for t in res.tracks if t["id"] == 2][0]
    assert t2["missing"] == [1]
    assert any("missing" in w for w in res.warnings)


def test_a_new_part_gets_a_frame_tagged_name():
    f0 = _grid([(0, 4, 0, 4, 1)])
    f1 = _grid([(0, 4, 0, 4, 1), (5, 9, 5, 9, 3)])
    res = track_parts([f0, f1], PAL, propose_kwargs=PROPOSE)
    assert len(res.names) == 2
    assert res.names[1] == "Part 2 (frame 1+)"
    t2 = res.tracks[1]
    assert t2["new_from"] == 1 and t2["frames"] == [1]


def test_tiny_unmatched_leftover_goes_to_unknown():
    f0 = _grid([(0, 4, 0, 4, 1)])
    f1 = f0.copy()
    f1[9, 9] = 3                            # 1 px, different colour → unknown bucket
    res = track_parts([f0, f1], PAL, propose_kwargs=PROPOSE, min_part_px=4)
    assert int(res.part_maps[1][9, 9]) == UNKNOWN
    assert res.unknown_px == [0, 1]
    assert any("unknown" in w for w in res.warnings)


def test_partial_overlap_is_flagged_for_review():
    f0 = _grid([(0, 4, 0, 4, 1)])
    f1 = _grid([(0, 4, 3, 7, 1)])           # overlap 4/16 = 0.25 → review band
    res = track_parts([f0, f1], PAL, propose_kwargs=PROPOSE)
    assert res.review == [{"frame": 1, "part": 1, "ratio": 0.25}]
    assert res.tracks[0]["review_frames"] == [1]


def test_a_far_away_same_colour_part_matches_by_colour():
    f0 = _grid([(0, 4, 0, 4, 1)])
    f1 = _grid([(6, 10, 6, 10, 1)])         # no overlap, no adjacency, same colour
    res = track_parts([f0, f1], PAL, propose_kwargs=PROPOSE)
    assert len(res.names) == 1
    assert int((res.part_maps[1] == 1).sum()) == 16


def test_backward_frames_from_a_mid_reference_are_tracked():
    f0 = _grid([(0, 4, 0, 4, 1)])
    f1 = _grid([(0, 4, 0, 4, 1)])
    f2 = _grid([(0, 4, 0, 4, 1)])
    res = track_parts([f0, f1, f2], PAL, ref_frame=1, propose_kwargs=PROPOSE)
    assert res.ref_frame == 1
    assert all(int((m == 1).sum()) == 16 for m in res.part_maps)
    assert res.tracks[0]["frames"] == [0, 1, 2]


def test_shape_mismatch_and_blank_reference_are_errors():
    a = _grid([(0, 4, 0, 4, 1)])
    b = np.zeros((5, 5), dtype=np.uint8)
    with pytest.raises(AnimError) as e:
        track_parts([a, b], PAL, propose_kwargs=PROPOSE)
    assert e.value.code == "E_ANIM_PART_TRACK"
    with pytest.raises(AnimError) as e2:
        track_parts([np.zeros((4, 4), dtype=np.uint8)], PAL)
    assert e2.value.code == "E_ANIM_PART_TRACK"
