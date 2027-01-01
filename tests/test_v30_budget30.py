"""2027-01-01: dense-grid Stage A budget raised 20 s -> 30 s, and the progress
overlay / cooperative cancel path verified to stay alive with the longer budget.
"""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest


def _dense_checker(n: int = 512) -> np.ndarray:
    """2x2 checkerboard whose Snap grid is n/2 x n/2 = 65,536 cells (dense)."""
    img = np.zeros((n, n, 4), dtype=np.uint8)
    img[..., 3] = 255
    yy, xx = np.mgrid[0:n, 0:n]
    m = ((yy // 2 + xx // 2) % 2)
    img[..., 0] = np.where(m == 0, 230, 30)
    img[..., 1] = np.where(m == 0, 60, 200)
    img[..., 2] = 90
    return img


def test_dense_stage_budget_default_is_30s():
    from gridlock.cancel import DENSE_STAGE_BUDGET_S, dense_stage_budget

    assert DENSE_STAGE_BUDGET_S == 30.0
    assert dense_stage_budget(256, 256) == 30.0
    assert dense_stage_budget(255, 256) is None
    assert dense_stage_budget(256, 256, budget_s=1.5) == 1.5


def test_dense_budget_progress_steps_recorded_before_timeout():
    from gridlock.cancel import BudgetExceeded
    from gridlock.pipeline import run_stage_a

    steps: list[str] = []
    with pytest.raises(BudgetExceeded) as ei:
        run_stage_a(_dense_checker(), mode="snap", dense_budget_s=0.01,
                    progress_cb=steps.append)
    det = ei.value.details()
    assert det["reason"] == "dense_grid_budget_exceeded"
    assert det["budget_s"] == 0.01
    assert det["grid"] == {"cols": 256, "rows": 256}
    # the overlay saw real steps before the cap tripped (not frozen / not silent)
    assert steps[:2] == ["a0", "a1"]
    assert "a2" in steps


def test_cancel_event_stops_dense_run_within_one_check():
    from gridlock.cancel import CancelledError
    from gridlock.pipeline import run_stage_a

    ev = threading.Event()
    threading.Timer(0.05, ev.set).start()
    t0 = time.perf_counter()
    with pytest.raises(CancelledError):
        run_stage_a(_dense_checker(), mode="snap", cancel_event=ev, dense_budget_s=30.0)
    assert time.perf_counter() - t0 < 5.0


def test_dense_job_cancel_through_compute_registry():
    from gridlock.server import compute as compute_mod
    from gridlock.cancel import CancelledError, check_cancel

    compute_mod.reset_for_tests()
    started = threading.Event()

    def fn(ev):
        started.set()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            check_cancel(ev)
            time.sleep(0.005)
        return "late"

    out: dict = {}
    th = threading.Thread(target=lambda: out.setdefault(
        "job", compute_mod.run("p30", "upload", fn, job_id="dense30-job")))
    th.start()
    assert started.wait(5)
    assert compute_mod.cancel_job("dense30-job") is True
    th.join(10)
    assert not th.is_alive()
    job = out["job"]
    assert job["status"] == "cancelled"
    compute_mod.reset_for_tests()


def test_progress_overlay_creeps_toward_next_step_for_dense_steps():
    from gridlock.server import progress as prog

    prog.reset_progress_for_tests()
    try:
        for step in ("a0", "a1", "a2", "a3", "a4"):
            prog.set_progress("p30", step)
            st = prog.get_progress("p30")
            assert st["label"] and 0 < st["pct"] <= 100
            assert st["active"] is True
        prog.set_progress("p30", "a3")           # 80% start, next step a4 = 90%
        # simulate 30 s of elapsed time: the bar creeps but never passes the next step
        with prog._LOCK:
            prog._STATE["p30"]["at"] = time.time() - 30.0
        st = prog.get_progress("p30")
        assert 80 <= st["pct"] < 90
    finally:
        prog.reset_progress_for_tests()


def test_view3d_dense_error_reports_the_same_budget(monkeypatch):
    """The view3d face-texture guard records the shared constant, not a stale 20."""
    import gridlock.grid_recover as gr
    import gridlock.view3d as v3

    monkeypatch.setattr(gr, "recover_grid", lambda *a, **k: type(
        "G", (), {"top_pairs": [], "score_dp": 0.0, "pitch_x": 1.0, "pitch_y": 1.0,
                  "phase_x": 0.0, "phase_y": 0.0, "cols": 1, "rows": 1})())
    monkeypatch.setattr(gr, "candidate_plan", lambda pairs, w, h: [])
    from gridlock.cancel import DENSE_STAGE_BUDGET_S, BudgetExceeded

    img = np.zeros((8, 8, 4), dtype=np.uint8)
    img[..., 3] = 255
    with pytest.raises(BudgetExceeded) as ei:
        v3.snap_face_texture(img)
    assert ei.value.details()["budget_s"] == DENSE_STAGE_BUDGET_S
