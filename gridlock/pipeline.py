"""Stage A pipeline: A0 -> A1 -> A2 -> A3 -> A4 -> A5, deterministic end to end."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from . import TOOL_VERSION
from .cancel import check_cancel
from .grid_recover import cell_edges, recover_grid
from .palette import PaletteResult, assign_indices, build_palette, palette_from_rgb
from .png_io import semantic_digest
from .preprocess import A0Result, InputError, step_a0
from .sampler import CellSample, mixel_warning, sample_cells
from .schemas import DEFAULT_PARAMS, DiagnosticReport
from .topology import apply_outline, apply_outline_to_grid, clean_topology


def pixelize_dims(w_im: int, h_im: int, target_size: int) -> tuple[int, int]:
    """v0.4.5: Pixelize output size that keeps the source aspect ratio.

    The long edge is ``min(target_size, long_in)`` and the short edge follows
    the source ratio (``max(1, round(short_in * long_out / long_in))``), so the
    cells stay square (pitch_x ~= pitch_y) for non-square inputs.  Square
    inputs (w == h) give the same square grid as before (bit-identical golden).
    Each side is clamped to the source size so pitch is always >= 1.0.
    """
    w_im, h_im = max(1, int(w_im)), max(1, int(h_im))
    ts = max(1, int(target_size))
    long_in, short_in = (w_im, h_im) if w_im >= h_im else (h_im, w_im)
    long_out = min(ts, long_in)
    short_out = max(1, int(round(short_in * long_out / float(long_in))))
    if w_im >= h_im:
        cols_pz, rows_pz = long_out, short_out
    else:
        cols_pz, rows_pz = short_out, long_out
    return max(1, min(cols_pz, w_im)), max(1, min(rows_pz, h_im))


@dataclass
class StageAResult:
    idx: np.ndarray              # (rows, cols) uint8, 0 = transparent
    palette: PaletteResult
    report: DiagnosticReport
    a0: A0Result | None = None
    grid: Any = None
    sample: CellSample | None = None


def _config_hash(params: dict) -> str:
    import json

    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]


def run_stage_a(
    rgba: np.ndarray,
    params: dict[str, Any] | None = None,
    *,
    mode: str = "snap",
    target_size: int | None = None,
    outline_mode: str = "none",
    outline_index: int | None = None,
    dither: bool = False,
    palette_size: int | None = None,
    palette_lock: list[tuple[int, int, int]] | None = None,
    orphan_max_delta_e: float = 0.15,
    grid_override: dict[str, Any] | None = None,
    a0_result: A0Result | None = None,
    protected: np.ndarray | None = None,
    manual_grid: tuple[int, int] | None = None,
    manual_pitch: tuple[float, float] | None = None,
    progress_cb=None,
    cancel_event=None,
    time_budget_s: float | None = None,
    dense_budget_s: float | None = None,
) -> StageAResult:
    """Run Stage A.

    A-17 studio hooks (all optional, defaults keep the CLI path byte-identical):
    * ``orphan_max_delta_e`` — A4 orphan-contrast threshold (studio slider).
    * ``grid_override`` — {"pitch_x","pitch_y","phase_x","phase_y","cols","rows"} to
      skip A1's chosen grid and render another candidate.
    * ``a0_result`` — a cached A0Result (A0 is skipped).
    * ``protected`` — boolean cell mask (rows x cols); protected cells are kept
      untouched by ``clean_topology`` (studio protection brush, A-18).
    * ``manual_grid`` — (cols, rows) from a user/CLI override: skip A1 and run only
      the phase scan for pitch = size / count (v0.3.0 Step 1).
    * ``manual_pitch`` — (pitch_x, pitch_y) from a user/CLI override: phase scan only.
    """
    p = dict(DEFAULT_PARAMS)
    if params:
        p.update(params)
    if palette_size is not None:
        p["palette_size"] = palette_size
    # v2.5 weekend check 7: an out-of-range palette_size used to crash deep in
    # A3 (0 / negative -> "index 0 is out of bounds", >255 -> the 8-bit indexed
    # PNG writer raises) and surfaced as E_INTERNAL exit 5.  A palette holds at
    # most 255 colours (index 0 is transparency), so reject it up front as an
    # input error.
    ps_val = p.get("palette_size")
    if ps_val is not None:
        if (isinstance(ps_val, bool) or not isinstance(ps_val, (int, np.integer))
                or int(ps_val) < 1 or int(ps_val) > 255):
            raise InputError("E_BAD_PALETTE_SIZE",
                             f"palette_size must be 1..255 (got {ps_val!r})")
        p["palette_size"] = int(ps_val)
        if palette_size is not None:
            palette_size = int(ps_val)
    timings: dict[str, float] = {}
    warnings: list[str] = []
    t0 = time.perf_counter()
    _dense_deadline = None

    def _dense_hint() -> str:
        # v2.5 weekend check 8: tell the user how to get under the cap instead of
        # only saying it timed out.  The cap applies to cols*rows >= 65,536, so a
        # larger pitch (smaller grid) or a smaller Pixelize size clears it.
        import math

        from .cancel import DENSE_CELL_THRESHOLD

        h_im, w_im = rgba.shape[:2]
        need = math.sqrt((w_im * h_im) / float(DENSE_CELL_THRESHOLD))
        min_pitch = int(math.floor(need)) + 1
        pz_side = int(math.isqrt(DENSE_CELL_THRESHOLD - 1))
        return (f"격자 {int(grid.cols)}x{int(grid.rows)}칸이 빽빽해 분석 시간 상한"
                f"({dense_budget_s:g}초)을 넘었어요. pitch를 키워 칸 수를 65,536 미만으로"
                f"(이 이미지는 pitch {min_pitch} 이상) 줄이거나, Pixelize 크기를"
                f" {pz_side} 이하로 낮춰 보세요.")

    def _dense(check_phase: str) -> None:
        # v2.5 item 3: dense-grid time cap.  Dense noise/periodic textures have no
        # natural stopping point; when the grid is dense enough
        # (cancel.dense_stage_budget) the run stops at the next check and the
        # reason is recorded (BudgetExceeded.details), never a silent failure.
        if _dense_deadline is not None and time.monotonic() > _dense_deadline:
            from .cancel import BudgetExceeded

            raise BudgetExceeded(
                "dense_grid_budget_exceeded", phase=check_phase,
                budget_s=dense_budget_s, elapsed_s=time.perf_counter() - t0,
                grid={"cols": int(grid.cols), "rows": int(grid.rows)},
                hint=_dense_hint(),
            )

    def _tick(step: str) -> None:
        # v0.4.0: optional progress callback (studio % overlay); no-op by default
        # v0.4.1: cooperative cancel is checked at every stage boundary
        check_cancel(cancel_event)
        if progress_cb is not None:
            try:
                progress_cb(step)
            except Exception:  # noqa: BLE001 - progress never breaks a run
                pass

    _tick("a0")
    # A0
    if a0_result is not None:
        a0 = a0_result
        warnings.extend(getattr(a0, "warnings", []) or [])
    else:
        a0 = step_a0(rgba, tau_bg=p["tau_bg"], alpha_threshold=p["alpha_threshold"], warnings_out=warnings)
    timings["a0_ms"] = (time.perf_counter() - t0) * 1000
    # v0.2.5 Step 3: A0 may have denoised the input (conditional median); everything
    # downstream (A1..A4) must use the same array A0 judged.
    rgba = a0.rgba

    if a0.bg_mode == "needs_hitl" and mode == "snap":
        warnings.append("bg_needs_hitl")
    # A-16: the old "fg.mean() > 0.6 -> needs_hitl" hard cut was removed. A0 now
    # judges a solid key by corner consistency + 1px border band (preprocess.step_a0).

    _tick("a1")
    # A1
    t1 = time.perf_counter()
    if manual_grid is not None or manual_pitch is not None:
        from .grid_recover import recover_grid_manual

        grid = recover_grid_manual(
            rgba, a0.fg,
            pitch_x=manual_pitch[0] if manual_pitch is not None else None,
            pitch_y=manual_pitch[1] if manual_pitch is not None else None,
            cols=int(manual_grid[0]) if manual_grid is not None else None,
            rows=int(manual_grid[1]) if manual_grid is not None else None,
            w_alpha=p["w_alpha"], w_e=p["w_e"], w_w=p["w_w"],
            lambda_cell=p["lambda_cell"],
        )
        # v2.5 weekend check 8: grid.warnings is appended once at report time
        # (warnings + grid.warnings); extending it here duplicated "manual_grid".
    elif grid_override:
        # A-17 studio: render an explicit candidate grid (A1 skipped)
        from .grid_recover import GridResult

        px_ = float(grid_override["pitch_x"])
        py_ = float(grid_override["pitch_y"])
        grid = GridResult(
            pitch_x=px_, pitch_y=py_,
            phase_x=float(grid_override.get("phase_x", 0.0)),
            phase_y=float(grid_override.get("phase_y", 0.0)),
            cols=int(grid_override.get("cols", max(1, int(round(rgba.shape[1] / px_))))),
            rows=int(grid_override.get("rows", max(1, int(round(rgba.shape[0] / py_))))),
            score_dp=float(grid_override.get("score", 0.0)),
            score_uniform=0.0,
        )
    elif mode == "pixelize" and target_size:
        # v0.5.6: pixelize overwrites the grid with the target dimensions right
        # below, so the full A1 search (phase DP over every candidate pitch) is
        # pure waste — 0.9 s on 1344x756, 2.4 s on 2688x1512.  Build the exact
        # grid the old code ended up with (aspect-kept dims, phase 0).
        from .grid_recover import GridResult

        h_im, w_im = rgba.shape[:2]
        cols_pz, rows_pz = pixelize_dims(w_im, h_im, target_size)
        grid = GridResult(
            pitch_x=w_im / float(cols_pz), pitch_y=h_im / float(rows_pz),
            phase_x=0.0, phase_y=0.0, cols=cols_pz, rows=rows_pz,
            score_dp=0.0, score_uniform=0.0,
        )
    else:
        grid = recover_grid(
            rgba, a0.fg, w_alpha=p["w_alpha"], w_e=p["w_e"], w_w=p["w_w"],
            lambda_cell=p["lambda_cell"], cancel_event=cancel_event,
            time_budget_s=time_budget_s,
        )
    timings["a1_ms"] = (time.perf_counter() - t1) * 1000

    if mode == "pixelize" and target_size:
        # v0.4.0: a target larger than the source gave pitch < 1.0 and zero-width
        # edge cells (transparent cross-lines).  Clamp each axis to the image size
        # so pitch is always >= 1.0.
        # v0.4.5: keep the source aspect ratio (long edge = target, short edge
        # scaled) so 16:9 inputs are no longer squashed into a square grid.
        h_im, w_im = rgba.shape[:2]
        cols_pz, rows_pz = pixelize_dims(w_im, h_im, target_size)
        grid.pitch_x = w_im / float(cols_pz)
        grid.pitch_y = h_im / float(rows_pz)
        grid.cols = cols_pz
        grid.rows = rows_pz
        grid.phase_x = grid.phase_y = 0.0

    # v2.5 item 3: dense grid (>= DENSE_CELL_THRESHOLD cells) gets a hard cap
    # for the remainder of Stage A.  A caller-supplied dense_budget_s overrides
    # the default; the grid's own size decides whether the cap exists at all.
    if dense_budget_s is None:
        from .cancel import dense_stage_budget

        dense_budget_s = dense_stage_budget(grid.cols, grid.rows)
    if dense_budget_s is not None:
        _dense_deadline = time.monotonic() + float(dense_budget_s)
    _dense("a2")

    _tick("a2")
    edges_x = cell_edges(grid.phase_x, grid.pitch_x, grid.cols, rgba.shape[1])
    edges_y = cell_edges(grid.phase_y, grid.pitch_y, grid.rows, rgba.shape[0])

    # A2
    t2 = time.perf_counter()
    sample = sample_cells(
        rgba, a0.fg, edges_x, edges_y,
        alpha_core=p["alpha_core_ratio"], alpha_bg=p["alpha_bg_ratio"],
        # v0.5.5: spec §5.2 minority-feature preservation (was declared in
        # schemas but never read by the sampler).
        minority_ratio=p.get("minority_ratio"),
        minority_delta_e=float(p.get("minority_delta_e", 0.25)),
    )
    timings["a2_ms"] = (time.perf_counter() - t2) * 1000

    check_cancel(cancel_event)
    _dense("a3")
    # A3
    _tick("a3")
    t3 = time.perf_counter()
    weights = np.where(sample.opaque, sample.alpha_ratio, 0.0)
    if palette_lock:
        # §7.2: Stage A re-run keeps the logical size and the locked palette
        pal = palette_from_rgb(palette_lock)
    else:
        pal = build_palette(
            sample.ok, weights,
            palette_size=p["palette_size"], seed=p["k_seed"],
            merge_delta_e=p["merge_delta_e"],
            budget_check=((lambda: _dense("a3_kmeans")) if _dense_deadline is not None else None),
        )
    idx = assign_indices(sample.ok, sample.opaque, pal)
    timings["a3_ms"] = (time.perf_counter() - t3) * 1000

    if dither:
        from .palette import apply_bayer_dither

        idx = apply_bayer_dither(idx, sample.ok, pal)
    if palette_size is not None and pal.k > palette_size:
        warnings.append("palette_over_limit")

    # A4
    _dense("a4")
    _tick("a4")
    t4 = time.perf_counter()
    fixes: list = []
    prot = protected
    if prot is not None and (prot.shape != idx.shape or not prot.any()):
        prot = None
    idx = clean_topology(idx, pal.oklab, protected=prot, max_rounds=3, fixes_log=fixes,
                         orphan_max_delta_e=orphan_max_delta_e,
                         budget_check=((lambda: _dense("a4")) if _dense_deadline is not None else None))
    _dense("a4")
    timings["a4_ms"] = (time.perf_counter() - t4) * 1000

    # A5
    t5 = time.perf_counter()
    if outline_mode != "none":
        mapping, _st = apply_outline(
            idx, pal.oklab, mode=("preset" if outline_index else "auto"),
            outline_index=outline_index, warnings=warnings,
        )
        idx = apply_outline_to_grid(idx, mapping, outline_mode)
    timings["a5_ms"] = (time.perf_counter() - t5) * 1000
    _dense("a5")

    # v0.6.5: diagnostic only — mixed-pixel-size (mixel) warning; never alters idx
    try:
        mxw = mixel_warning(rgba, a0.fg, edges_x, edges_y, sample.opaque, sample.var,
                             mode=("pixelize" if (mode == "pixelize" and target_size) else "snap"))
    except Exception as exc:  # noqa: BLE001 - a diagnostic must never fail a run
        # v0.6.6: the swallow is recorded, not silent — the report says why the
        # diagnostic is missing (mixel_warning["reason"] = "exception: ...").
        mxw = {"warn": False, "mixed_cells": 0, "fg_cells": int(sample.opaque.sum()),
               "ratio": 0.0, "reason": f"exception: {type(exc).__name__}: {exc}",
               "error": True}
        warnings.append("mixel_warning_failed")

    # v2.5 (2.0 Step 6): deterministic quality lint — pass/fail only, advisory
    # until the human-evaluation validation passes (gridlock/lint.py).  A lint
    # failure never fails the run; it is recorded in the report.
    try:
        from .lint import run_lint

        lint_res = run_lint(
            idx, palette_size=len(pal.hexes),
            # v2.5 weekend check 5: the effective limit is always known (the
            # default palette_size, or the locked palette file's colour count),
            # so the palette_overflow check is always part of the 7 checks the
            # checklist promises instead of only appearing with --palette-size.
            palette_limit=(len(palette_lock) if palette_lock is not None
                           else int(p["palette_size"])),
            topology_fixes=len(fixes), warnings=warnings,
            mixel_warning=mxw, cell_var=getattr(sample, "var", None),
        )
        if lint_res.get("failed"):
            warnings.append("quality_lint_failed")
    except Exception as exc:  # noqa: BLE001 - a diagnostic must never fail a run
        lint_res = {"lint_version": 1, "checks": [], "failed": ["lint_error"],
                    "pass": False, "advisory": True,
                    "error": f"{type(exc).__name__}: {exc}"}
        warnings.append("quality_lint_failed")

    # digest over the logical grid
    pal_rgb = [(int(r), int(g), int(b)) for r, g, b in pal.rgb]
    digest = semantic_digest(idx.shape[1], idx.shape[0], pal_rgb, idx.tobytes())

    report = DiagnosticReport(
        tool_version=TOOL_VERSION,
        revision=1,
        config_hash=_config_hash(p),
        bg_mode=a0.bg_mode,
        bg_confidence=a0.bg_confidence,
        grid_candidates=grid.candidates,
        grid_score_uniform=grid.score_uniform,
        grid_score_dp=grid.score_dp,
        grid_chosen={"pitch_x": grid.pitch_x, "pitch_y": grid.pitch_y,
                     "cols": grid.cols, "rows": grid.rows},
        phase_x=grid.phase_x,
        phase_y=grid.phase_y,
        palette_hex=pal.hexes,
        semantic_digest=digest,
        warnings=warnings + grid.warnings,
        topology_fixes=fixes[:200],
        timings_ms={k: round(v, 2) for k, v in timings.items()},
        mixel_warning=mxw,
        quality_lint=lint_res,
    )
    return StageAResult(idx, pal, report, a0, grid, sample)
