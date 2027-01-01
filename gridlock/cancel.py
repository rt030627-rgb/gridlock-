"""v0.4.1: cooperative cancellation primitive shared by the pipeline and server."""

from __future__ import annotations


class CancelledError(Exception):
    """Raised when a cooperative cancel event is set mid-computation."""


def check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("cancelled")


class BudgetExceeded(Exception):
    """Raised when a Stage A time budget runs out (v2.5: with a recorded reason).

    ``details()`` is the JSON-safe record written to the CLI ``--json`` error,
    the Studio job and (via the error message) the log — a timeout is never a
    silent failure (v2.5 item 3).
    """

    def __init__(self, reason: str = "snap_a1_budget_exceeded", *,
                 phase: str | None = None, budget_s: float | None = None,
                 elapsed_s: float | None = None,
                 grid: dict | None = None,
                 hint: str | None = None) -> None:
        super().__init__(reason)
        self.reason = str(reason)
        self.phase = phase
        self.budget_s = budget_s
        self.elapsed_s = elapsed_s
        self.grid = grid
        self.hint = hint

    def details(self) -> dict:
        out: dict = {"reason": self.reason}
        if self.phase is not None:
            out["phase"] = self.phase
        if self.budget_s is not None:
            out["budget_s"] = round(float(self.budget_s), 3)
        if self.elapsed_s is not None:
            out["elapsed_s"] = round(float(self.elapsed_s), 3)
        if self.grid is not None:
            out["grid"] = dict(self.grid)
        if self.hint:
            out["hint"] = self.hint
        return out


# v0.4.1: Snap A1 high-resolution guard.  Strictly greater than 1024 px only —
# every path with max(w, h) <= 1024 stays byte-identical to v0.4.0.
SNAP_HIGH_RES_MAX_SIDE = 1024


def is_high_res_snap(w: int, h: int) -> bool:
    return max(int(w), int(h)) > SNAP_HIGH_RES_MAX_SIDE


# v0.5.6: high-resolution uploads in Snap mode switch to Pixelize automatically;
# when the caller gives no target_size the Studio slider default (64) is used.
AUTO_PIXELIZE_DEFAULT_TARGET = 64


def snap_time_budget(w: int, h: int) -> float | None:
    """Seconds allowed for the A1 search; None (no budget) at <= 1024 px."""
    if not is_high_res_snap(w, h):
        return None
    return 6.0


# v2.5 item 3: dense-grid time cap (2027-01-01: 20 s -> 30 s, owner request).  Noise / periodic textures on a dense grid
# have no natural stopping point (measured on this VM: 512x512 noise+periodic
# Snap -> 257x257 cells, 15.1 s total, A3 11.0 s of it).  A Stage A run whose
# logical grid has at least DENSE_CELL_THRESHOLD cells gets a cooperative
# budget: the pipeline checks it at stage boundaries and inside the k-means
# loop, stops at the next check and records the reason (BudgetExceeded.details).
# This is a cap + record, not an optimisation — no speedup is claimed here.
DENSE_CELL_THRESHOLD = 65_536
DENSE_STAGE_BUDGET_S = 30.0

# v2.5 round 13 (owner direction): the auto-attempt cap for Studio candidate
# cards.  A candidate with at most this many cells is eligible to be rendered on
# the first screen (the best-scoring eligible one only); a denser candidate is
# left pending (pending_reason="dense_grid") until the user clicks it.  The
# 20 s dense-grid budget (DENSE_CELL_THRESHOLD) is unchanged — this is only the
# pre-judgment for auto rendering.
CANDIDATE_AUTO_MAX_CELLS = 150_000


def dense_stage_budget(cols: int, rows: int,
                       budget_s: float | None = None) -> float | None:
    """Seconds allowed for a dense Stage A (A2..A5); None for a normal grid."""
    if int(cols) * int(rows) < DENSE_CELL_THRESHOLD:
        return None
    return float(DENSE_STAGE_BUDGET_S if budget_s is None else budget_s)


# v0.5.9 hotfix: the Pyodide web demo runs single-threaded WASM (2-4x slower
# than native and a capped memory).  A Snap grid on a photo-sized image can
# come out very dense (e.g. 715x1024 -> 358x512 cells) and its A4 topology
# cleanup then takes minutes / runs out of WASM memory.  In the web demo a Snap
# upload above this pixel count switches to Pixelize at once, like the >1024 px
# high-res guard; the desktop/CLI paths never pass this limit and stay
# byte-identical.
WEB_SNAP_MAX_PIXELS = 400_000


def resolve_upload_mode(mode: str, w: int, h: int, target_size=None,
                        force_snap: bool = False,
                        snap_max_pixels: int | None = None):
    """v0.5.6: high-resolution uploads in Snap mode switch to Pixelize at once.

    Returns ``(mode, target_size, auto_pixelized)``.  A caller that passes
    ``force_snap=True`` (the Studio "Retry with Snap" button) gets the plain
    Snap path with its 6 s budget.  Anything with max(w, h) <= 1024 is
    untouched.

    v0.5.9 hotfix: ``snap_max_pixels`` (the web demo passes
    ``WEB_SNAP_MAX_PIXELS``) also switches Snap to Pixelize when
    ``w * h`` exceeds it.  ``None`` (desktop/CLI) keeps the old behaviour.
    """
    m = "pixelize" if str(mode) == "pixelize" else "snap"
    if m == "pixelize":
        return m, target_size, False
    if force_snap:
        return m, target_size, False
    over_pixels = (snap_max_pixels is not None
                   and int(w) * int(h) > int(snap_max_pixels))
    if not is_high_res_snap(w, h) and not over_pixels:
        return m, target_size, False
    ts = int(target_size) if target_size else AUTO_PIXELIZE_DEFAULT_TARGET
    return "pixelize", max(2, min(ts, 1024)), True
