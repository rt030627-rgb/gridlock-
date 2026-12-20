"""v0.4.0: lightweight per-project Stage A progress (for the studio % overlay).

The studio sets a step label/percent at stage boundaries while a request runs;
the browser polls ``GET /api/projects/{pid}/progress`` every ~120 ms to show the
real step name and a 0→100 % bar.  In-memory only (one process, local server).
"""

from __future__ import annotations

import threading
import time
from typing import Any

_LOCK = threading.Lock()
_STATE: dict[str, dict[str, Any]] = {}

# Order matters only for display; the values are the % reached when a step STARTS.
STEPS: list[tuple[str, str, int]] = [
    ("upload", "업로드", 3),
    ("a0", "A0 배경 분리", 15),
    ("a1", "A1 격자 복원", 45),
    ("candidates", "격자 후보 계산", 60),
    ("a2", "A2 샘플링", 70),
    ("a3", "A3 팔레트", 80),
    ("a4", "A4 정리", 90),
    ("done", "완료", 100),
]
STEP_LABELS = {k: (label, pct) for k, label, pct in STEPS}
# v0.5.6: the next step's % — a long step (A1 search, candidate loop) creeps
# toward it by elapsed time so the overlay never looks frozen at 60 %.
_NEXT_PCT = {}
for _i, (_k, _l, _p) in enumerate(STEPS):
    _NEXT_PCT[_k] = STEPS[_i + 1][2] if _i + 1 < len(STEPS) else _p
CREEP_PER_SEC = 6.0


def set_progress(pid: str, step: str) -> None:
    label, pct = STEP_LABELS.get(step, (step, 0))
    with _LOCK:
        _STATE[pid] = {"pid": pid, "step": step, "label": label, "pct": pct,
                       "active": step not in ("done", "idle"), "at": time.time()}


def get_progress(pid: str) -> dict[str, Any]:
    with _LOCK:
        st = _STATE.get(pid)
    if st is None:
        return {"pid": pid, "step": "idle", "label": "", "pct": 0, "active": False}
    out = dict(st)
    if out.get("active"):
        gap = _NEXT_PCT.get(out["step"], out["pct"]) - out["pct"]
        if gap > 1:
            elapsed = max(0.0, time.time() - float(out.get("at", time.time())))
            out["pct"] = min(out["pct"] + gap - 1, out["pct"] + int(elapsed * CREEP_PER_SEC))
    return out


def clear_progress(pid: str) -> None:
    with _LOCK:
        _STATE.pop(pid, None)


def reset_progress_for_tests() -> None:
    with _LOCK:
        _STATE.clear()
