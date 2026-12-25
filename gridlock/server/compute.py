"""v0.4.1: cooperative-cancellation registry for studio compute requests.

Every heavy compute request (upload, preview, frame add) registers a job id and
a ``threading.Event`` here.  The endpoint runs the blocking pipeline in a worker
thread (``asyncio.to_thread``) so the event loop stays free to accept
``POST /api/projects/{pid}/jobs/{job_id}/cancel``; the pipeline checks the event
at every stage boundary and inside the A1 search loops.  The final state commit
happens under a short per-project commit lock that re-checks the cancel flag
right before writing.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

from ..cancel import BudgetExceeded, CancelledError

_JOBS: dict[str, dict[str, Any]] = {}
_EVENTS: dict[str, threading.Event] = {}
_PENDING_CANCEL: set[str] = set()
_LOCK = threading.Lock()
_COMMIT_LOCKS: dict[str, threading.RLock] = {}

MAX_JOBS = 128


def commit_lock(pid: str) -> threading.RLock:
    with _LOCK:
        lk = _COMMIT_LOCKS.get(pid)
        if lk is None:
            lk = threading.RLock()
            _COMMIT_LOCKS[pid] = lk
        return lk


def _prune_locked() -> None:
    finished = [(j.get("finished_at") or 0.0, k) for k, j in _JOBS.items()
                if j.get("status") != "running"]
    if len(finished) > MAX_JOBS:
        for _ts, k in sorted(finished)[: len(finished) - MAX_JOBS]:
            _JOBS.pop(k, None)
            _EVENTS.pop(k, None)


def _job_id(job_id: str | None) -> str:
    if isinstance(job_id, str) and 8 <= len(job_id) <= 64 and job_id.replace("-", "").isalnum():
        return job_id
    return uuid.uuid4().hex[:12]


def run(pid: str, kind: str, fn: Callable[[threading.Event], Any],
        job_id: str | None = None, recheck_commit: Callable[[], bool] | None = None,
        scope: str | None = None) -> dict[str, Any]:
    """Run ``fn(cancel_event)`` synchronously and return a job record.

    Inside the commit lock the cancel flag is re-checked (and ``recheck_commit``
    if given); a cancelled job never reports the result.

    v0.4.2: ``scope`` (the frame id for preview jobs) enables preemptive
    cancel — a new preview for the SAME frame sets the cancel event of that
    frame's previous, still-running preview job.  Only ``kind == "preview"``
    jobs with the same (pid, scope) are touched: a palette-lock job (a
    different registry) or another frame's preview keeps running.
    """
    with _LOCK:
        _prune_locked()
        jid = _job_id(job_id)
        if jid in _JOBS and _JOBS[jid].get("status") == "running":
            jid = uuid.uuid4().hex[:12]
        ev = threading.Event()
        if jid in _PENDING_CANCEL:
            _PENDING_CANCEL.discard(jid)
            ev.set()   # cancel arrived before the job registered
        _EVENTS[jid] = ev
        job: dict[str, Any] = {"job_id": jid, "project_id": pid, "kind": kind,
                               "status": "running", "result": None, "error": None,
                               "error_code": None, "started_at": time.time(),
                               "finished_at": None, "scope": scope}
        _JOBS[jid] = job
        if kind == "preview" and scope is not None:
            for ok_id, oj in _JOBS.items():
                if ok_id == jid:
                    continue
                if (oj.get("status") == "running" and oj.get("kind") == "preview"
                        and oj.get("project_id") == pid and oj.get("scope") == scope):
                    prev = _EVENTS.get(ok_id)
                    if prev is not None:
                        prev.set()   # supersede this frame's older preview only
    try:
        res = fn(ev)
        with commit_lock(pid):
            if ev.is_set():
                job.update(status="cancelled", finished_at=time.time())
                return dict(job)
        job.update(status="done", result=res, finished_at=time.time())
    except CancelledError:
        job.update(status="cancelled", finished_at=time.time())
    except BudgetExceeded as e:
        # v2.5 item 3: a timeout is recorded with its reason, never silent.
        det = e.details() if hasattr(e, "details") else {"reason": str(e)}
        code = ("E_DENSE_GRID_BUDGET" if det.get("reason") == "dense_grid_budget_exceeded"
                else "E_HIGH_RES_SNAP")
        job.update(status="failed", error_code=code, error=str(e),
                   budget=det, finished_at=time.time())
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "code", None)
        if not code and isinstance(e, ValueError):
            code = str(e)[:60] or None      # legacy ValueError("E_SHEET_FULL") style
        job.update(status="failed", error_code=code,
                   error=str(e)[:300], finished_at=time.time())
    return dict(job)


def get_job(job_id: str) -> dict[str, Any] | None:
    j = _JOBS.get(job_id)
    return dict(j) if j is not None else None


def cancel_job(job_id: str) -> bool:
    with _LOCK:
        ev = _EVENTS.get(job_id)
        j = _JOBS.get(job_id)
        if ev is None or j is None:
            if isinstance(job_id, str) and job_id:
                _PENDING_CANCEL.add(job_id)   # cancel before the job was registered
            return False
        if j.get("status") != "running":
            return False
        ev.set()
        return True


def reset_for_tests() -> None:
    with _LOCK:
        _JOBS.clear()
        _EVENTS.clear()
        _PENDING_CANCEL.clear()
