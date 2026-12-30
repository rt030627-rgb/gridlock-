"""GridLock 3.0 Step 2 — set-level pitch/phase lock (spec §2)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from gridlock.anim_input import AnimError, AnimFrame, AnimSet
from gridlock.anim_set import pick_ref_frame, run_anim_set
from gridlock.cancel import BudgetExceeded

PAL = np.array([[200, 30, 30], [30, 180, 60], [40, 60, 220], [230, 220, 40], [20, 20, 20]], dtype=np.uint8)


def _art(seed: int, rows: int = 4, cols: int = 4, pitch: int = 8, opaque_rows: int | None = None) -> np.ndarray:
    rng = np.random.default_rng(seed)
    grid = rng.integers(0, len(PAL), size=(rows, cols))
    img = np.zeros((rows * pitch, cols * pitch, 4), dtype=np.uint8)
    for r in range(rows):
        for c in range(cols):
            img[r * pitch : (r + 1) * pitch, c * pitch : (c + 1) * pitch, :3] = PAL[grid[r, c]]
            img[r * pitch : (r + 1) * pitch, c * pitch : (c + 1) * pitch, 3] = 255
    if opaque_rows is not None:
        img[opaque_rows * pitch :, :, 3] = 0
    return img


def _set(frames: list[np.ndarray]) -> AnimSet:
    h, w = frames[0].shape[0], frames[0].shape[1]
    return AnimSet(
        frames=[AnimFrame(index=i, rgba=f, duration_ms=100) for i, f in enumerate(frames)],
        source_kind="folder", width=w, height=h, durations_ms=[100] * len(frames),
    )


def test_pick_ref_frame_prefers_the_most_opaque_frame():
    f0 = _art(1, opaque_rows=2)      # half transparent
    f1 = _art(4)                     # full
    f2 = _art(5)                     # full
    anim = _set([f0, f1, f2])
    assert pick_ref_frame(anim) == 1  # tie between 1 and 2 → lowest index


def test_ref_frame_override_and_range():
    anim = _set([_art(1), _art(4), _art(5)])
    assert pick_ref_frame(anim, 2) == 2
    with pytest.raises(AnimError) as e:
        pick_ref_frame(anim, 5)
    assert e.value.code == "E_ANIM_REF_FRAME"
    with pytest.raises(AnimError) as e2:
        pick_ref_frame(anim, -1)
    assert e2.value.code == "E_ANIM_REF_FRAME"


def test_all_transparent_frames_have_no_reference():
    blank = np.zeros((16, 16, 4), dtype=np.uint8)
    anim = _set([blank, blank])
    with pytest.raises(AnimError) as e:
        pick_ref_frame(anim)
    assert e.value.code == "E_ANIM_NO_FRAMES"


def test_run_anim_set_locks_pitch_and_phase_to_the_reference():
    anim = _set([_art(1, opaque_rows=2), _art(4), _art(5)])
    res = run_anim_set(anim)
    assert res.ref_frame == 1
    assert res.pitch_locked is True and res.pitch_source == "ref"
    assert res.pitch == (8.0, 8.0)
    assert res.locked_phase == (0.0, 0.0)
    assert res.phase_per_frame is False
    assert len(res.frames) == 3
    assert res.frames[1].is_ref is True and res.frames[0].is_ref is False
    for f in res.frames:
        assert (f.result.grid.pitch_x, f.result.grid.pitch_y) == (8.0, 8.0)
        assert (f.result.grid.phase_x, f.result.grid.phase_y) == (0.0, 0.0)
        assert (f.result.grid.cols, f.result.grid.rows) == (4, 4)


def test_phase_per_frame_keeps_pitch_but_scans_each_phase():
    anim = _set([_art(1), _art(4), _art(5)])
    res = run_anim_set(anim, phase_per_frame=True)
    assert res.phase_per_frame is True
    assert res.locked_phase is None
    assert res.pitch == (8.0, 8.0)
    for f in res.frames:
        assert (f.result.grid.pitch_x, f.result.grid.pitch_y) == (8.0, 8.0)


def test_manual_pitch_overrides_detection():
    anim = _set([_art(1), _art(4)])
    res = run_anim_set(anim, pitch=(8.0, 8.0))
    assert res.pitch_source == "manual"
    assert res.pitch == (8.0, 8.0)
    for f in res.frames:
        assert (f.result.grid.pitch_x, f.result.grid.pitch_y) == (8.0, 8.0)


def _fake_result(*, ambiguous: bool):
    grid = SimpleNamespace(
        pitch_x=8.0, pitch_y=8.0, phase_x=0.0, phase_y=0.0, cols=4, rows=4,
        ambiguous=ambiguous,
        candidates=[{"pitch_x": 8.0, "pitch_y": 8.0}],
        top_pairs=[{"pitch_x": 8.0, "pitch_y": 8.0, "score": 0.9},
                   {"pitch_x": 4.0, "pitch_y": 4.0, "score": 0.89}],
        warnings=[],
    )
    report = SimpleNamespace(warnings=[])
    return SimpleNamespace(grid=grid, report=report, idx=np.zeros((4, 4), dtype=np.uint8))


def test_ambiguous_grid_raises_with_candidates(monkeypatch):
    import gridlock.anim_set as mod

    monkeypatch.setattr(mod, "run_stage_a", lambda *a, **k: _fake_result(ambiguous=True))
    anim = _set([_art(1), _art(4)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim)
    assert e.value.code == "E_AMBIGUOUS_GRID"
    assert e.value.details["frame_index"] == 0
    assert len(e.value.details["candidates"]) == 2


def test_dense_grid_budget_raises_with_frame_index(monkeypatch):
    import gridlock.anim_set as mod

    def boom(*a, **k):
        raise BudgetExceeded("dense_grid_budget_exceeded", phase="a2", budget_s=20.0,
                             elapsed_s=20.4, grid={"cols": 64, "rows": 64}, hint="pitch를 키워")

    monkeypatch.setattr(mod, "run_stage_a", boom)
    anim = _set([_art(1), _art(4)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim)
    assert e.value.code == "E_DENSE_GRID_BUDGET"
    assert e.value.details["frame_index"] == 0
    assert e.value.details["budget_s"] == 20.0


def test_other_frame_budget_error_reports_its_index(monkeypatch):
    import gridlock.anim_set as mod

    calls = {"n": 0}
    real = mod.run_stage_a

    def wrapped(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return real(*a, **k)
        raise BudgetExceeded("dense_grid_budget_exceeded", phase="a3", budget_s=20.0,
                             elapsed_s=20.2, grid={"cols": 64, "rows": 64})

    monkeypatch.setattr(mod, "run_stage_a", wrapped)
    anim = _set([_art(1), _art(4)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim)
    assert e.value.code == "E_DENSE_GRID_BUDGET"
    assert e.value.details["frame_index"] == 1
