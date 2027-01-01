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

from .anim_bg import (BG_EDGE_MODES, BG_MODES, BgPlan, fill_auto_plan, keep_a0,
                      plan_background)
from .anim_input import AnimError, AnimSet
from .cancel import BudgetExceeded
from .pipeline import StageAResult, run_stage_a
from .preprocess import A0Result, InputError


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
    palette_source: str = "per_frame"    # "union" | "file" | "per_frame"
    palette_hexes: list[str] = field(default_factory=list)
    drift: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    frame_errors: list[dict[str, Any]] = field(default_factory=list)
    partial: bool = False
    background: dict[str, Any] = field(default_factory=dict)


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
               palette_size=None, palette_lock=None, a0_result=None) -> StageAResult:
    try:
        return run_stage_a(
            anim.frames[i].rgba,
            palette_size=palette_size,
            palette_lock=palette_lock,
            manual_pitch=manual_pitch,
            grid_override=grid_override,
            a0_result=a0_result,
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


def _a0_for(anim: AnimSet, i: int, plan: BgPlan, background: str):
    """A0 override for ``--background keep|remove`` (``auto`` keeps Stage A's own A0)."""
    if background == "auto":
        return None
    oc = plan.prepared[i] if i < len(plan.prepared) else None
    if plan.chosen == "remove" and oc is not None and oc.rgba is not None:
        return A0Result(rgba=oc.rgba, fg=oc.fg, bg_mode=plan.model.kind,
                        bg_confidence=plan.model.confidence, warnings=[])
    return keep_a0(anim.frames[i].rgba)


def run_anim_set(
    anim: AnimSet,
    *,
    ref_frame: int | None = None,
    pitch: tuple[float, float] | None = None,
    phase_per_frame: bool = False,
    palette_size: int | None = None,
    palette_lock: list[tuple[int, int, int]] | None = None,
    palette_mode: str = "shared_union",
    continue_on_error: bool = False,
    background: str = "auto",
    background_edge: str = "hard",
) -> AnimSetResult:
    """Run Stage A over every frame on one locked grid (spec §2) and one palette (spec §3)."""
    if background not in BG_MODES:
        raise AnimError("E_ANIM_BG_MODE",
                        f"background must be one of {', '.join(BG_MODES)} (got {background!r})",
                        {"background": str(background)})
    if background_edge not in BG_EDGE_MODES:
        raise AnimError("E_ANIM_BG_EDGE",
                        f"background_edge must be one of {', '.join(BG_EDGE_MODES)} "
                        f"(got {background_edge!r})",
                        {"background_edge": str(background_edge)})
    if palette_size is not None:
        # Safety sweep 2027-01-01: --palette-size 0 / -5 crashed deep in
        # build_union_palette with IndexError and surfaced as E_INTERNAL exit 5.
        # Stage A already rejects an out-of-range palette size (E_BAD_PALETTE_SIZE,
        # exit 2); the set palette must fail the same way before it is built.
        if (isinstance(palette_size, bool) or not isinstance(palette_size, (int, np.integer))
                or int(palette_size) < 1 or int(palette_size) > 255):
            raise AnimError("E_BAD_PALETTE_SIZE",
                            f"palette_size must be 1..255 (got {palette_size!r})",
                            {"palette_size": str(palette_size)})
        palette_size = int(palette_size)
    if anim.count == 0:
        raise AnimError("E_ANIM_NO_FRAMES", "animation has no frames", {"frames": 0})
    if palette_mode not in ("shared_union", "per_frame"):
        raise AnimError("E_ANIM_PALETTE_MODE",
                        f"palette mode must be shared_union or per_frame (got {palette_mode!r})")
    palette_source = "per_frame"
    set_lock = palette_lock
    if palette_lock is not None:
        palette_source = "file"          # --palette-file takes priority (spec §3)
    elif palette_mode == "shared_union":
        from .anim_palette import DEFAULT_PALETTE_SIZE, build_union_palette

        k = int(palette_size) if palette_size is not None else DEFAULT_PALETTE_SIZE
        up = build_union_palette(anim, palette_size=k)
        if up is not None and up.k > 0:
            set_lock = [(int(r), int(g), int(b)) for r, g, b in up.rgb]
            palette_source = "union"
    palette_lock = set_lock
    ref = pick_ref_frame(anim, ref_frame)
    plan = plan_background(anim, ref, background, edge_mode=background_edge)
    ref_res = _run_frame(anim, ref, manual_pitch=pitch, palette_size=palette_size,
                         palette_lock=palette_lock,
                         a0_result=_a0_for(anim, ref, plan, background))
    # An explicit --pitch is the user's answer to the ambiguity question: the grid
    # is no longer guessed, so the ambiguity gate is skipped (owner re-check
    # 2026-12-31: --pitch 4 + --pitch-lock still raised E_AMBIGUOUS_GRID because the
    # gate also fired on bg_needs_hitl).
    if pitch is None and _is_ambiguous(ref_res):
        cands = list(ref_res.grid.top_pairs or ref_res.grid.candidates or [])[:8]
        cause = "background" if ref_res.report.warnings.count("bg_needs_hitl") else "grid"
        hints: list[str] = []
        if pitch is None:
            hints.append("--pitch K")
        if ref_frame is None:
            hints.append("--ref-frame N")
        msg = f"grid is ambiguous on the reference frame {ref}"
        if cause == "background":
            msg += " (background unclear: bg_needs_hitl)"
            hints.append("--background remove|keep")
        if hints:
            msg += "; pass " + " or ".join(hints)
        raise AnimError(
            "E_AMBIGUOUS_GRID", msg,
            {"frame_index": ref, "candidates": cands, "cause": cause,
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
    frame_errors: list[dict[str, Any]] = []
    for i in range(anim.count):
        if i == ref:
            continue
        try:
            if phase_per_frame:
                res = _run_frame(anim, i, manual_pitch=(grid.pitch_x, grid.pitch_y),
                                 palette_size=palette_size, palette_lock=palette_lock,
                                 a0_result=_a0_for(anim, i, plan, background))
            else:
                res = _run_frame(anim, i, grid_override=locked,
                                 palette_size=palette_size, palette_lock=palette_lock,
                                 a0_result=_a0_for(anim, i, plan, background))
        except AnimError as e:
            if not continue_on_error:
                raise
            frame_errors.append({"frame_index": int(i), "code": e.code,
                                 "message": e.message, "details": e.details})
            continue
        out[i] = AnimFrameResult(index=i, result=res)

    frames = [f for f in out if f is not None]
    if background == "auto":
        modes: dict[str, int] = {}
        for f in frames:
            m = str(getattr(f.result.report, "bg_mode", "unknown"))
            modes[m] = modes.get(m, 0) + 1
        fill_auto_plan(plan, str(getattr(ref_res.report, "bg_mode", "unknown")), modes)
    warnings: list[str] = list(plan.warnings)
    if palette_lock is not None and palette_mode == "per_frame":
        # Safety sweep 2027-01-01: --palette-file takes priority over the mode (spec §3),
        # which used to leave --palette-mode per_frame silently ignored.
        warnings.append("palette: --palette-file takes priority over --palette-mode per_frame "
                        "(every frame uses the palette file)")
    for f in frames:
        for w in f.result.report.warnings:
            warnings.append(f"frame {f.index}: {w}")
    palette_hexes: list[str] = []
    drift: list[dict[str, Any]] = []
    if palette_lock:
        from .anim_palette import drift_report, drift_warnings
        from .palette import palette_from_rgb

        pal = palette_from_rgb(palette_lock)
        palette_hexes = list(pal.hexes)
        drift = drift_report(anim, pal)
        warnings.extend(drift_warnings(drift))
    return AnimSetResult(
        frames=frames,
        ref_frame=ref,
        pitch_locked=True,
        pitch_source="manual" if pitch is not None else "ref",
        pitch=(float(grid.pitch_x), float(grid.pitch_y)),
        locked_phase=None if phase_per_frame else (float(grid.phase_x), float(grid.phase_y)),
        phase_per_frame=bool(phase_per_frame),
        palette_source=palette_source,
        palette_hexes=palette_hexes,
        drift=drift,
        warnings=warnings,
        frame_errors=frame_errors,
        partial=bool(frame_errors),
        background=plan.to_dict(),
    )
