"""GridLock 3.0 Step 2 — set-level pitch/phase lock (spec §2).

One reference frame is picked (the frame with the most opaque pixels, or
``--ref-frame N``).  Its grid is recovered once; every other frame is then
sampled on that grid:

* default: pitch **and** phase are locked (``grid_override``) so an action set
  does not jitter by 1 px between frames;
* ``phase_per_frame=True`` (CLI ``--pitch-lock``): pitch is locked, each
  frame's phase is scanned again (for a shaking camera);
* ``pitch=(px, py)`` (CLI ``--pitch K``): the pitch is given, not detected.

Failures are raised as :class:`AnimError` with the spec §7 codes:
``E_AMBIGUOUS_GRID`` (with the candidate list), ``E_DENSE_GRID_BUDGET``
(with the frame index and the budget record), ``E_ANIM_REF_FRAME``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .anim_input import AnimError, AnimSet
from .cancel import BudgetExceeded
from .pipeline import StageAResult, run_stage_a
from .preprocess import InputError


@dataclass
class AnimFrameResult:
    index: int
    result: StageAResult
    is_ref: bool = False


@dataclass
class AnimSetResult:
    frames: list[AnimFrameResult]
    ref_frame: int
    pitch_locked: bool
    pitch_source: str                    # "ref" | "manual"
    pitch: tuple[float, float]
    locked_phase: tuple[float, float] | None
    phase_per_frame: bool = False
    warnings: list[str] = field(default_factory=list)


def pick_ref_frame(anim: AnimSet, override: int | None = None) -> int:
    """Reference frame = the frame with the most opaque pixels (ties: lowest index)."""
    n = anim.count
    if override is not None:
        if isinstance(override, bool) or not isinstance(override, (int, np.integer)):
            raise AnimError("E_ANIM_REF_FRAME", f"ref frame must be an integer (got {override!r})",
                            {"ref_frame": str(override), "frames": n})
        if not (0 <= int(override) < n):
            raise AnimError("E_ANIM_REF_FRAME",
                            f"ref frame {override} is out of range (0..{n - 1})",
                            {"ref_frame": int(override), "frames": n})
        return int(override)
    counts = [int((f.rgba[..., 3] > 0).sum()) for f in anim.frames]
    if not counts or max(counts) == 0:
        raise AnimError("E_ANIM_NO_FRAMES", "every frame is fully transparent",
                        {"frames": n})
    return int(np.argmax(counts))


def _run_frame(anim: AnimSet, i: int, *, manual_pitch=None, grid_override=None,
               palette_size=None, palette_lock=None) -> StageAResult:
    try:
        return run_stage_a(
            anim.frames[i].rgba,
            palette_size=palette_size,
            palette_lock=palette_lock,
            manual_pitch=manual_pitch,
            grid_override=grid_override,
        )
    except BudgetExceeded as e:
        det = e.details()
        det = dict(det) if isinstance(det, dict) else {"detail": str(det)}
        det["frame_index"] = int(i)
        raise AnimError("E_DENSE_GRID_BUDGET", f"frame {i}: {e}", det)
    except InputError as e:
        raise AnimError(getattr(e, "code", "E_ANIM_DECODE"), str(e), {"frame_index": int(i)})


def _is_ambiguous(res: StageAResult) -> bool:
    return bool(res.grid.ambiguous or res.report.warnings.count("bg_needs_hitl") > 0)


def run_anim_set(
    anim: AnimSet,
    *,
    ref_frame: int | None = None,
    pitch: tuple[float, float] | None = None,
    phase_per_frame: bool = False,
    palette_size: int | None = None,
    palette_lock: list[tuple[int, int, int]] | None = None,
) -> AnimSetResult:
    """Run Stage A over every frame on one locked grid (spec §2)."""
    if anim.count == 0:
        raise AnimError("E_ANIM_NO_FRAMES", "animation has no frames", {"frames": 0})
    ref = pick_ref_frame(anim, ref_frame)
    ref_res = _run_frame(anim, ref, manual_pitch=pitch, palette_size=palette_size,
                         palette_lock=palette_lock)
    if _is_ambiguous(ref_res):
        cands = list(ref_res.grid.top_pairs or ref_res.grid.candidates or [])[:8]
        raise AnimError(
            "E_AMBIGUOUS_GRID",
            f"grid is ambiguous on the reference frame {ref}; pass --pitch K or --ref-frame N",
            {"frame_index": ref, "candidates": cands,
             "pitch": [round(float(ref_res.grid.pitch_x), 4), round(float(ref_res.grid.pitch_y), 4)]},
        )
    grid = ref_res.grid
    locked = {
        "pitch_x": float(grid.pitch_x), "pitch_y": float(grid.pitch_y),
        "phase_x": float(grid.phase_x), "phase_y": float(grid.phase_y),
        "cols": int(grid.cols), "rows": int(grid.rows),
    }
    out: list[AnimFrameResult | None] = [None] * anim.count
    out[ref] = AnimFrameResult(index=ref, result=ref_res, is_ref=True)
    for i in range(anim.count):
        if i == ref:
            continue
        if phase_per_frame:
            res = _run_frame(anim, i, manual_pitch=(grid.pitch_x, grid.pitch_y),
                             palette_size=palette_size, palette_lock=palette_lock)
        else:
            res = _run_frame(anim, i, grid_override=locked,
                             palette_size=palette_size, palette_lock=palette_lock)
        out[i] = AnimFrameResult(index=i, result=res)

    frames = [f for f in out if f is not None]
    warnings: list[str] = []
    for f in frames:
        for w in f.result.report.warnings:
            warnings.append(f"frame {f.index}: {w}")
    return AnimSetResult(
        frames=frames,
        ref_frame=ref,
        pitch_locked=True,
        pitch_source="manual" if pitch is not None else "ref",
        pitch=(float(grid.pitch_x), float(grid.pitch_y)),
        locked_phase=None if phase_per_frame else (float(grid.phase_x), float(grid.phase_y)),
        phase_per_frame=bool(phase_per_frame),
        warnings=warnings,
    )
