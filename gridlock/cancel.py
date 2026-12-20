"""v0.4.1: cooperative cancellation primitive shared by the pipeline and server."""

from __future__ import annotations


class CancelledError(Exception):
    """Raised when a cooperative cancel event is set mid-computation."""


def check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("cancelled")


class BudgetExceeded(Exception):
    """Raised when a high-resolution snap search exceeds its time budget."""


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


def resolve_upload_mode(mode: str, w: int, h: int, target_size=None,
                        force_snap: bool = False):
    """v0.5.6: high-resolution uploads in Snap mode switch to Pixelize at once.

    Returns ``(mode, target_size, auto_pixelized)``.  A caller that passes
    ``force_snap=True`` (the Studio "Retry with Snap" button) gets the plain
    Snap path with its 6 s budget.  Anything with max(w, h) <= 1024 is
    untouched.
    """
    m = "pixelize" if str(mode) == "pixelize" else "snap"
    if m == "pixelize":
        return m, target_size, False
    if force_snap or not is_high_res_snap(w, h):
        return m, target_size, False
    ts = int(target_size) if target_size else AUTO_PIXELIZE_DEFAULT_TARGET
    return "pixelize", max(2, min(ts, 1024)), True
