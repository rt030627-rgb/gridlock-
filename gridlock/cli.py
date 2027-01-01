"""gridlock CLI: snap, pixelize, bench, batch, sheet, serve, app.

Exit codes (documented in the README "CLI exit codes" section):

====  =================  ===========================================================
code  name               meaning
====  =================  ===========================================================
0     EXIT_OK            success
1     (serve/app only)   the app window or local server failed to start
2     EXIT_INPUT         bad arguments/options, or an input that cannot be converted
3     EXIT_GRID          grid is ambiguous (snap) / batch had failed or ambiguous frames
4     EXIT_GATE          a gate check failed (seam: tile seam found)
5     EXIT_INTERNAL      unexpected internal error
6     EXIT_NOT_FOUND     input file or folder does not exist
7     EXIT_CONVERT       conversion failed (Stage A error, snap time budget exceeded)
8     EXIT_OUTPUT        an output file could not be written
====  =================  ===========================================================

Every subcommand accepts ``--json``: one JSON object on stdout with ``ok``,
``command``, ``exit_code``, ``input``, ``outputs``, ``pitch``, ``palette_count``,
``warnings`` (and ``error`` on failure) so scripts can read the result.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_INPUT = 2
EXIT_GRID = 3
EXIT_GATE = 4          # a gate check failed (seam: tile seam found)
EXIT_INTERNAL = 5
EXIT_NOT_FOUND = 6
EXIT_CONVERT = 7
EXIT_OUTPUT = 8


def _emit_report(report: dict, out: str | None) -> str | None:
    """Write a report JSON. Returns an error string when ``out`` cannot be written."""
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if out:
        try:
            Path(out).write_text(text + "\n", encoding="utf-8")
        except OSError as e:
            return str(e)
    else:
        print(text)
    return None


def _json_out(payload: dict) -> None:
    """Machine-readable result on stdout (``--json``)."""
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _wants_json(args) -> bool:
    return bool(getattr(args, "json", False))


def _fail(args, code: str, message, exit_code: int, **extra) -> int:
    """Report one CLI error: plain ``error: CODE: msg`` on stderr, or JSON."""
    if _wants_json(args):
        payload = {
            "ok": False,
            "command": getattr(args, "cmd", None),
            "exit_code": exit_code,
            "error": {"code": code, "message": str(message)},
            "warnings": [],
        }
        payload.update(extra)
        _json_out(payload)
    else:
        print(f"error: {code}: {message}", file=sys.stderr)
    return exit_code


def _parse_pitch(text: str) -> tuple[float, float]:
    """Parse ``K`` or ``KX,KY`` into (pitch_x, pitch_y).

    v0.3.5: non-finite (``nan``/``inf``) and ``< 1.0`` values are rejected here
    with a clean error instead of reaching the phase scan (which would divide
    by zero or produce a 0-cell grid).
    """
    import math

    s = str(text).strip()
    parts = [p.strip() for p in s.replace("x", ",").replace("X", ",").split(",")]
    if "" in parts:
        raise ValueError(f"bad pitch: {text!r}")
    try:
        vals = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"bad pitch: {text!r}")
    if len(vals) == 1:
        vals = [vals[0], vals[0]]
    if len(vals) != 2:
        raise ValueError(f"bad pitch: {text!r}")
    if not all(math.isfinite(v) for v in vals) or any(v < 1.0 for v in vals):
        raise ValueError(f"pitch must be finite and >= 1.0 (got {text!r})")
    return vals[0], vals[1]


def _parse_grid(text: str) -> tuple[int, int]:
    """Parse ``WxH`` (``x``, ``X`` or ``×``) into (cols, rows). 1..1024 each."""
    import re

    parts = re.split(r"[xX×]", str(text).strip())
    if len(parts) != 2:
        raise ValueError(f"bad grid: {text!r}")
    try:
        cols, rows = int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError(f"bad grid: {text!r}")
    if not (1 <= cols <= 1024 and 1 <= rows <= 1024):
        raise ValueError(f"grid must be 1..1024 each (got {text!r})")
    return cols, rows


def _load_palette_file(path: str):
    """Parse a palette file (.gpl / .hex / .pal) for a locked palette.

    Returns ``(colors, warnings)`` or raises ``ValueError`` with a short reason.
    """
    from .palette import parse_palette_file

    p = Path(path)
    if not p.exists():
        raise ValueError(f"palette file not found: {path}")
    if not p.is_file():
        raise ValueError(f"palette path is not a file: {path}")
    colors, warns = parse_palette_file(p)
    if not colors:
        raise ValueError(f"empty palette file: {path}")
    if len(colors) > 255:
        raise ValueError(f"palette file has {len(colors)} colours (>255): {path}")
    return colors, warns


def _stage_result_json(res, *, command: str, input_path: str, output_path: str,
                       report_path: str | None, extra: dict | None = None) -> dict:
    """Common ``--json`` payload for a Stage A result (snap / pixelize)."""
    grid = res.grid
    payload = {
        "ok": True,
        "command": command,
        "exit_code": EXIT_OK,
        "input": str(input_path),
        "output": str(output_path),
        "outputs": [str(output_path)],
        "width": int(res.idx.shape[1]),
        "height": int(res.idx.shape[0]),
        "pitch": {"x": round(float(grid.pitch_x), 6), "y": round(float(grid.pitch_y), 6)},
        "phase": {"x": round(float(grid.phase_x), 6), "y": round(float(grid.phase_y), 6)},
        "palette_count": int(len(res.palette.hexes)),
        "warnings": list(res.report.warnings),
        "mixel_warning": res.report.mixel_warning,
        "quality_lint": getattr(res.report, "quality_lint", None),
        "digest": res.report.semantic_digest,
        "report": str(report_path) if report_path else None,
    }
    if extra:
        payload.update(extra)
    return payload


def _write_bytes(path: str, data: bytes) -> str | None:
    """Write an output file; return the error text instead of raising (code 8).

    2027-01-01: this used to be defined twice (once returning OSError, once str);
    the second definition shadowed the first.  One definition now, returning str.
    """
    try:
        Path(path).write_bytes(data)
        return None
    except OSError as e:
        return str(e)


def cmd_snap(args) -> int:
    from .cancel import BudgetExceeded
    from .preprocess import InputError, load_rgba
    from .pipeline import run_stage_a
    from .png_io import encode_indexed_png

    manual_grid = None
    manual_pitch = None
    if args.grid:
        try:
            manual_grid = _parse_grid(args.grid)
        except ValueError as e:
            return _fail(args, "E_BAD_GRID_OVERRIDE", e, EXIT_INPUT)
    if args.pitch:
        try:
            manual_pitch = _parse_pitch(args.pitch)
        except ValueError as e:
            return _fail(args, "E_BAD_GRID_OVERRIDE", e, EXIT_INPUT)

    engine_name = getattr(args, "engine", None) or None
    engine_fps = float(getattr(args, "engine_fps", 5.0))
    if engine_name and (not math.isfinite(engine_fps) or engine_fps <= 0):
        return _fail(args, "E_BAD_SHEET_OPTION",
                     f"--engine-fps must be a finite number > 0 (got {args.engine_fps!r})",
                     EXIT_INPUT, input=str(args.input[0]) if args.input else None)
    palette_lock = None
    palette_warnings: list[str] = []
    if getattr(args, "palette_file", None):
        try:
            palette_lock, palette_warnings = _load_palette_file(args.palette_file)
        except ValueError as e:
            return _fail(args, "E_PALETTE_FILE", e, EXIT_INPUT,
                         input=str(args.input))

    if not Path(args.input).exists():
        return _fail(args, "E_INPUT_NOT_FOUND", args.input, EXIT_NOT_FOUND,
                     input=str(args.input))
    try:
        rgba = load_rgba(args.input)
    except InputError as e:
        return _fail(args, e.code, e, EXIT_INPUT, input=str(args.input))
    except Exception as e:  # unreadable file
        return _fail(args, "E_INPUT_FORMAT", e, EXIT_INPUT, input=str(args.input))

    params = {}
    if args.w_e is not None:
        params["w_e"] = args.w_e
    if args.w_w is not None:
        params["w_w"] = args.w_w
    if args.lambda_cell is not None:
        params["lambda_cell"] = args.lambda_cell
    try:
        res = run_stage_a(
            rgba, params, mode="snap",
            outline_mode=args.outline or "none",
            outline_index=args.outline_index,
            dither=bool(args.dither),
            palette_size=args.palette_size,
            palette_lock=palette_lock,
            manual_grid=manual_grid,
            manual_pitch=manual_pitch,
        )
    except InputError as e:
        return _fail(args, e.code, e, EXIT_INPUT, input=str(args.input))
    except BudgetExceeded as e:
        det = e.details()
        msg = f"{e} — {det['hint']}" if det.get("hint") else str(e)
        return _fail(args, "E_SNAP_BUDGET", msg, EXIT_CONVERT, input=str(args.input),
                     budget=det)

    ambiguous = bool(res.grid.ambiguous or res.report.warnings.count("bg_needs_hitl") > 0)
    # still produce output but signal low confidence
    rc = EXIT_GRID if ambiguous else EXIT_OK
    out_png = args.output or (str(Path(args.input).with_suffix("")) + ".snap.png")
    data = encode_indexed_png(
        res.idx.shape[1], res.idx.shape[0],
        [tuple(int(v) for v in c) for c in res.palette.rgb],
        res.idx.tobytes(), deterministic=bool(args.deterministic_png),
    )
    err = _write_bytes(out_png, data)
    if err is not None:
        return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT, input=str(args.input))
    if args.report:
        err = _emit_report(res.report.to_dict(), args.report)
        if err is not None:
            return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT, input=str(args.input))
    if _wants_json(args):
        extra = {"ambiguous": ambiguous, "exit_code": rc, "ok": rc == EXIT_OK}
        if palette_lock is not None:
            extra["palette_source"] = "file"
            extra["palette_file"] = str(args.palette_file)
            extra["palette"] = list(res.palette.hexes)
            if palette_warnings:
                extra["palette_warnings"] = list(palette_warnings)
        payload = _stage_result_json(res, command="snap", input_path=args.input,
                                     output_path=out_png, report_path=args.report,
                                     extra=extra)
        _json_out(payload)
    return rc


def cmd_pixelize(args) -> int:
    from .cancel import BudgetExceeded
    from .preprocess import InputError, load_rgba
    from .pipeline import run_stage_a
    from .png_io import encode_indexed_png

    # Safety sweep 2027-01-01: --size 0 used to fall through the truthiness test
    # `mode == "pixelize" and target_size` and silently run Snap instead, and a
    # negative size produced a 1x1 "pixelize".  Reject it with a cause.
    if args.size is None or int(args.size) < 1:
        return _fail(args, "E_BAD_SIZE", f"--size must be >= 1 (got {args.size!r})",
                     EXIT_INPUT, input=str(args.input))
    engine_name = getattr(args, "engine", None) or None
    engine_fps = float(getattr(args, "engine_fps", 5.0))
    if engine_name and (not math.isfinite(engine_fps) or engine_fps <= 0):
        return _fail(args, "E_BAD_SHEET_OPTION",
                     f"--engine-fps must be a finite number > 0 (got {args.engine_fps!r})",
                     EXIT_INPUT, input=str(args.input[0]) if args.input else None)
    palette_lock = None
    palette_warnings: list[str] = []
    if getattr(args, "palette_file", None):
        try:
            palette_lock, palette_warnings = _load_palette_file(args.palette_file)
        except ValueError as e:
            return _fail(args, "E_PALETTE_FILE", e, EXIT_INPUT,
                         input=str(args.input))
    if not Path(args.input).exists():
        return _fail(args, "E_INPUT_NOT_FOUND", args.input, EXIT_NOT_FOUND,
                     input=str(args.input))
    try:
        rgba = load_rgba(args.input)
    except InputError as e:
        return _fail(args, e.code, e, EXIT_INPUT, input=str(args.input))
    except Exception as e:  # unreadable / unsupported file → input error (like snap)
        return _fail(args, "E_INPUT_FORMAT", e, EXIT_INPUT, input=str(args.input))
    try:
        res = run_stage_a(
            rgba, mode="pixelize", target_size=args.size,
            palette_size=args.palette_size,
            palette_lock=palette_lock,
            outline_mode=args.outline or "none",
        )
    except InputError as e:
        return _fail(args, e.code, e, EXIT_INPUT, input=str(args.input))
    except BudgetExceeded as e:
        det = e.details()
        msg = f"{e} — {det['hint']}" if det.get("hint") else str(e)
        return _fail(args, "E_SNAP_BUDGET", msg, EXIT_CONVERT, input=str(args.input),
                     budget=det)
    out_png = args.output or (str(Path(args.input).with_suffix("")) + ".pixelize.png")
    data = encode_indexed_png(
        res.idx.shape[1], res.idx.shape[0],
        [tuple(int(v) for v in c) for c in res.palette.rgb],
        res.idx.tobytes(), deterministic=bool(args.deterministic_png),
    )
    err = _write_bytes(out_png, data)
    if err is not None:
        return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT, input=str(args.input))
    if args.report:
        err = _emit_report(res.report.to_dict(), args.report)
        if err is not None:
            return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT, input=str(args.input))
    if _wants_json(args):
        extra = {"target_size": int(args.size)}
        if palette_lock is not None:
            extra["palette_source"] = "file"
            extra["palette_file"] = str(args.palette_file)
            extra["palette"] = list(res.palette.hexes)
            if palette_warnings:
                extra["palette_warnings"] = list(palette_warnings)
        _json_out(_stage_result_json(
            res, command="pixelize", input_path=args.input, output_path=out_png,
            report_path=args.report, extra=extra))
    return EXIT_OK


def cmd_bench(args) -> int:
    import numpy as np

    from .bench.generator import CORRUPTIONS, build_originals, corrupt
    from .bench.metrics import index_accuracy, grid_exact, summarize
    from .pipeline import run_stage_a

    originals = build_originals()
    if args.split:
        originals = [o for o in originals if o.split == args.split]
    cats = [c for c in CORRUPTIONS if (args.corruption is None or c in args.corruption)]
    results = []
    for o in originals:
        for cat in cats:
            im, meta = corrupt(o, cat, k=args.scale, seed=args.seed)
            rgba = np.asarray(im.convert("RGBA")).copy()
            try:
                r = run_stage_a(rgba, palette_size=args.palette_size)
            except Exception as e:  # record and continue
                results.append({"name": o.name, "category": cat, "accuracy": 0.0,
                                "grid_exact": False, "error": str(e)})
                continue
            truth = np.frombuffer(o.index_grid, dtype="uint8").reshape(o.logical_h, o.logical_w)
            acc = index_accuracy(r.idx, [tuple(int(v) for v in c) for c in r.palette.rgb], truth, o.palette)
            results.append({
                "name": o.name, "category": cat, "accuracy": round(float(acc), 4),
                "grid_exact": bool(grid_exact(
                    {"logical_w": r.idx.shape[1], "logical_h": r.idx.shape[0], "pitch_x": r.grid.pitch_x},
                    {"logical_w": o.logical_w, "logical_h": o.logical_h, "scale": meta["scale"]},
                )),
            })
    summary = summarize(results)
    payload = {"split": args.split or "all", "n": len(results), "summary": summary, "results": results}
    out = args.out or "reports/bench.json"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if _wants_json(args):
        _json_out({
            "ok": True,
            "command": "bench",
            "exit_code": EXIT_OK,
            "input": "bench:" + (args.split or "all"),
            "output": str(out),
            "outputs": [str(out)],
            "n": len(results),
            "summary": summary,
            "warnings": [],
        })
    else:
        print(json.dumps(summary["overall"], ensure_ascii=False))
    return EXIT_OK


def cmd_batch(args) -> int:
    """v0.3.0 Step 2: folder batch with relative-path preservation & skip/overwrite."""
    from .batch import run_batch, write_report

    inp = Path(args.input)
    if not inp.exists():
        return _fail(args, "E_INPUT_NOT_FOUND", inp, EXIT_NOT_FOUND, input=str(inp))
    if not inp.is_dir():
        return _fail(args, "E_INPUT_NOT_DIR", inp, EXIT_INPUT, input=str(inp))
    pitch: tuple[float, float] | None = None
    if args.pitch is not None:
        try:
            pitch = _parse_pitch(args.pitch)
        except ValueError as e:
            return _fail(args, "E_BAD_GRID_OVERRIDE", e, EXIT_INPUT, input=str(inp))
    try:
        report = run_batch(
            inp, args.output, recursive=bool(args.recursive),
            overwrite=bool(args.overwrite),
            palette_lock=bool(args.palette_lock),
            palette_file=args.palette_file, scale=int(args.scale),
            strict=bool(args.strict), palette_size=args.palette_size,
            orphan_max_delta_e=float(args.orphan_max_delta_e),
            pitch_lock=bool(args.pitch_lock), pitch=pitch,
        )
    except ValueError as e:
        return _fail(args, "E_BAD_BATCH_OPTION", e, EXIT_INPUT, input=str(inp))
    if args.report:
        write_report(report, args.report)
    elif not _wants_json(args):
        write_report(report, None)
    counts = {k: report[k] for k in
              ("total", "processed", "ok", "skipped", "ambiguous", "failed")}
    succeeded = report["ok"] + report["ambiguous"]
    if report["failed"] and succeeded:
        outcome = "partial_failure"
    elif report["failed"]:
        outcome = "failed"
    elif report["ambiguous"]:
        outcome = "ambiguous"
    else:
        outcome = "ok"
    rc = EXIT_GRID if (report["failed"] or report["ambiguous"]) else EXIT_OK
    if _wants_json(args):
        _json_out({
            "ok": rc == EXIT_OK,
            "command": "batch",
            "exit_code": rc,
            "outcome": outcome,
            "input": str(inp),
            "output": str(args.output),
            "outputs": [str(args.output)],
            "counts": counts,
            "summary": {
                "total": report["total"], "processed": report["processed"],
                "succeeded": succeeded, "ok": report["ok"],
                "skipped": report["skipped"], "ambiguous": report["ambiguous"],
                "failed": report["failed"],
                "partial_failure": bool(report["partial_failure"]),
                "all_failed": bool(report["all_failed"]),
                "stopped_early": bool(report["stopped_early"]),
            },
            "files": report["files"],
            "pitch_lock": bool(report["pitch_lock"]),
            "pitch": report["pitch"],
            "pitch_source": report["pitch_source"],
            "palette_lock": bool(report["palette_lock"]),
            "warnings": [],
            "report": str(args.report) if args.report else None,
        })
    elif args.report:
        print(json.dumps(counts, ensure_ascii=False))
    return rc


def cmd_sheet(args) -> int:
    """v2.0 Step 2: build a Sheet ZIP from image files/folders (Stage A snap)."""
    from .batch import discover_images
    from .cancel import BudgetExceeded
    from .pipeline import run_stage_a
    from .preprocess import InputError, load_rgba
    from .server.sheet import ATLAS_PALETTE_MODES, build_sheet_zip_bytes

    mode = args.atlas_palette_mode
    if mode not in ATLAS_PALETTE_MODES:
        return _fail(args, "E_BAD_ATLAS_PALETTE_MODE",
                     "use shared, per_frame or shared_order", EXIT_INPUT)
    scale = int(args.scale)
    if scale not in (1, 4, 8):
        return _fail(args, "E_BAD_SCALE", "use 1, 4 or 8", EXIT_INPUT)

    items: list[tuple[str, Path]] = []
    for raw in args.input:
        pth = Path(raw)
        if pth.is_dir():
            for rel, src in discover_images(pth, bool(args.recursive)):
                items.append((Path(rel).name, src))
        elif pth.is_file():
            items.append((pth.name, pth))
        else:
            return _fail(args, "E_INPUT_NOT_FOUND", raw, EXIT_NOT_FOUND,
                         input=str(raw))
    if not items:
        return _fail(args, "E_NO_FRAMES", "no input images", EXIT_INPUT)

    lock_grid = bool(args.lock_grid)
    sheet_pitch: tuple[float, float] | None = None
    if getattr(args, "pitch", None):
        try:
            sheet_pitch = _parse_pitch(args.pitch)
        except ValueError as e:
            return _fail(args, "E_BAD_GRID_OVERRIDE", e, EXIT_INPUT,
                         input=str(args.input[0]) if args.input else None)
    pitch_lock_sheet = bool(getattr(args, "pitch_lock", False))
    if (sheet_pitch is not None or pitch_lock_sheet) and lock_grid:
        return _fail(args, "E_BAD_SHEET_OPTION",
                     "--lock-grid (pitch+phase) and --pitch / --pitch-lock cannot be combined",
                     EXIT_INPUT, input=str(args.input[0]) if args.input else None)
    engine_name = getattr(args, "engine", None) or None
    engine_fps = float(getattr(args, "engine_fps", 5.0))
    if engine_name and (not math.isfinite(engine_fps) or engine_fps <= 0):
        return _fail(args, "E_BAD_SHEET_OPTION",
                     f"--engine-fps must be a finite number > 0 (got {args.engine_fps!r})",
                     EXIT_INPUT, input=str(args.input[0]) if args.input else None)
    palette_lock = None
    palette_warnings: list[str] = []
    if getattr(args, "palette_file", None):
        try:
            palette_lock, palette_warnings = _load_palette_file(args.palette_file)
        except ValueError as e:
            return _fail(args, "E_PALETTE_FILE", e, EXIT_INPUT,
                         input=str(args.input[0]) if args.input else None)
    frames = []
    frames_detail = []
    grid0 = None
    for name, src in items:
        try:
            rgba = load_rgba(src)
        except InputError as e:
            return _fail(args, e.code, src, EXIT_INPUT, input=str(src))
        except Exception as e:  # unreadable / unsupported file → input error
            return _fail(args, "E_INPUT_FORMAT", e, EXIT_INPUT, input=str(src))
        try:
            if lock_grid and grid0 is not None:
                res = run_stage_a(rgba, palette_size=args.palette_size,
                                  palette_lock=palette_lock, grid_override=grid0)
            elif sheet_pitch is not None:
                # explicit --pitch, or the first frame's pitch for the rest of the set
                # (phase is still scanned per frame)
                res = run_stage_a(rgba, palette_size=args.palette_size,
                                  palette_lock=palette_lock, manual_pitch=sheet_pitch)
            else:
                res = run_stage_a(rgba, palette_size=args.palette_size,
                                  palette_lock=palette_lock)
        except InputError as e:
            # v2.5 weekend check: a bad --pitch / --pitch-lock value on a frame
            # (e.g. pitch larger than the image) is an input error, not E_INTERNAL.
            return _fail(args, e.code, e, EXIT_INPUT, input=str(src))
        except BudgetExceeded as e:
            det = e.details()
            msg = f"{e} — {det['hint']}" if det.get("hint") else str(e)
            return _fail(args, "E_SNAP_BUDGET", msg, EXIT_CONVERT, input=str(src),
                         budget=det)
        if pitch_lock_sheet and sheet_pitch is None:
            sheet_pitch = (float(res.grid.pitch_x), float(res.grid.pitch_y))
        if lock_grid and grid0 is None:
            grid0 = {"pitch_x": float(res.grid.pitch_x), "pitch_y": float(res.grid.pitch_y),
                     "phase_x": float(res.grid.phase_x), "phase_y": float(res.grid.phase_y),
                     "cols": int(res.grid.cols), "rows": int(res.grid.rows)}
        frames.append({
            "filename": name,
            "idx": res.idx.astype("uint8"),
            "palette_hex": ["#%02X%02X%02X" % (int(r), int(g), int(b))
                            for r, g, b in res.palette.rgb],
            "grid": {"pitch_x": float(res.grid.pitch_x), "pitch_y": float(res.grid.pitch_y),
                     "phase_x": float(res.grid.phase_x), "phase_y": float(res.grid.phase_y)},
        })
        frames_detail.append({
            "filename": name,
            "width": int(res.idx.shape[1]),
            "height": int(res.idx.shape[0]),
            "pitch": {"x": round(float(res.grid.pitch_x), 6),
                      "y": round(float(res.grid.pitch_y), 6)},
            "palette_count": int(len(res.palette.hexes)),
            "warnings": list(res.report.warnings),
            "mixel_warning": res.report.mixel_warning,
        })
    baseline = None
    baseline_shifts = None
    if getattr(args, "align_baseline", False):
        from .server.sheet import align_frames_baseline

        frames, baseline_shifts, baseline = align_frames_baseline(frames)
        for i, (fd, f) in enumerate(zip(frames_detail, frames)):
            fd["height"] = int(f["idx"].shape[0])
            fd["baseline_shift"] = int(baseline_shifts[i])
    target_hex = frames[0]["palette_hex"] if mode in ("shared", "shared_order") else None
    locked_pitch = locked_phase = None
    if lock_grid:
        g0 = frames[0].get("grid") or {}
        if g0:
            locked_pitch = (float(g0.get("pitch_x", 1.0)), float(g0.get("pitch_y", 1.0)))
            locked_phase = (float(g0.get("phase_x", 0.0)), float(g0.get("phase_y", 0.0)))
    data = build_sheet_zip_bytes(frames, scale=scale, atlas_palette_mode=mode,
                                 target_hex=target_hex, pid=args.pid or "gridlock",
                                 lock_grid=lock_grid, locked_pitch=locked_pitch,
                                 locked_phase=locked_phase,
                                 pitch_locked=bool(pitch_lock_sheet or sheet_pitch is not None),
                                 locked_set_pitch=sheet_pitch,
                                 pitch_source=("explicit" if getattr(args, "pitch", None)
                                               else ("first_frame" if pitch_lock_sheet else None)),
                                 baseline=baseline, baseline_shifts=baseline_shifts,
                                 engine=engine_name,
                                 engine_animation=(getattr(args, "engine_animation", None) or "default"),
                                 engine_fps=engine_fps,
                                 engine_loop=not bool(getattr(args, "engine_no_loop", False)))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    err = _write_bytes(str(out), data)
    if err is not None:
        return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT)
    summary = {"output": str(out), "frames": len(frames), "scale": scale,
               "atlas_palette_mode": mode, "lock_grid": lock_grid}
    if pitch_lock_sheet or sheet_pitch is not None:
        # v2.5 weekend check 8: "pitch_locked" (the sheet.json meta name) is the
        # canonical field and is true for both --pitch and --pitch-lock.  The old
        # "pitch_lock" name stays as an alias with the same value so readers do
        # not break; it used to be false for an explicit --pitch while meta said
        # pitch_locked: true.
        _locked = bool(pitch_lock_sheet or sheet_pitch is not None)
        summary["pitch_locked"] = _locked
        summary["pitch_lock"] = _locked
        summary["pitch"] = [round(float(sheet_pitch[0]), 6), round(float(sheet_pitch[1]), 6)] if sheet_pitch else None
        summary["pitch_source"] = "explicit" if getattr(args, "pitch", None) else "first_frame"
    if engine_name:
        from .engine_export import ENGINE_FILE

        summary["engine"] = {"name": engine_name, "file": ENGINE_FILE[engine_name],
                             "animation": args.engine_animation or "default",
                             "fps": engine_fps,
                             "loop": not bool(args.engine_no_loop),
                             "frames": len(frames)}
    if baseline is not None:
        summary["baseline_aligned"] = True
        summary["baseline"] = int(baseline)
        summary["baseline_shifts"] = list(baseline_shifts or [])
    if palette_lock is not None:
        summary["palette_source"] = "file"
        summary["palette_file"] = str(args.palette_file)
        summary["palette_count"] = len(palette_lock)
    if _wants_json(args):
        payload = dict(summary)
        warns = sorted({w for fd in frames_detail for w in fd["warnings"]})
        if palette_warnings:
            warns = sorted(set(warns) | set(palette_warnings))
        payload.update({
            "ok": True,
            "command": "sheet",
            "exit_code": EXIT_OK,
            "input": [str(x) for x in args.input],
            "outputs": [str(out)],
            "frames_detail": frames_detail,
            "warnings": warns,
        })
        _json_out(payload)
    else:
        print(json.dumps(summary, ensure_ascii=False))
    return EXIT_OK


def cmd_seam(args) -> int:
    """v2.5: tile seam check — do the tile edges wrap without a seam?"""
    from .preprocess import InputError, load_rgba
    from .seam import check_tile_seam

    tol = float(args.tol)
    if not math.isfinite(tol) or tol < 0 or tol > 1.0:
        return _fail(args, "E_BAD_TOL", "tol must be 0..1 (OKLab distance)", EXIT_INPUT)

    items: list[tuple[str, Path]] = []
    for raw in args.input:
        pth = Path(raw)
        if pth.is_dir():
            from .batch import discover_images

            for rel, src in discover_images(pth, bool(args.recursive)):
                items.append((rel, src))
        elif pth.is_file():
            items.append((pth.name, pth))
        else:
            return _fail(args, "E_INPUT_NOT_FOUND", raw, EXIT_NOT_FOUND,
                         input=str(raw))
    if not items:
        return _fail(args, "E_NO_FRAMES", "no input images", EXIT_INPUT)

    tiles = []
    for rel, src in items:
        try:
            rgba = load_rgba(src)
        except InputError as e:
            return _fail(args, e.code, src, EXIT_INPUT, input=str(src))
        except Exception as e:  # unreadable / unsupported file → input error
            return _fail(args, "E_INPUT_FORMAT", e, EXIT_INPUT, input=str(src))
        rep = check_tile_seam(rgba, tol=tol)
        rep["input"] = str(src)
        rep["rel_path"] = rel
        tiles.append(rep)

    seamless_count = sum(1 for t in tiles if t["seamless"])
    seam_count = len(tiles) - seamless_count
    payload = {
        "ok": seam_count == 0,
        "command": "seam",
        "exit_code": EXIT_OK if seam_count == 0 else EXIT_GATE,
        "input": [str(x) for x in args.input],
        "outputs": [],
        "tol": tol,
        "total": len(tiles),
        "seamless_count": seamless_count,
        "seam_count": seam_count,
        "seamless": seam_count == 0,
        "tiles": tiles,
        "warnings": ["tile_seam"] if seam_count else [],
    }
    if args.report:
        err = _emit_report(payload, args.report)
        if err is not None:
            return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT,
                         input=[str(x) for x in args.input])
    if _wants_json(args):
        _json_out(payload)
    else:
        print(json.dumps({k: payload[k] for k in
                          ("total", "seamless_count", "seam_count", "seamless")},
                         ensure_ascii=False))
    return payload["exit_code"]


def cmd_view3d(args) -> int:
    """v2.5 (2.0 Step 5): 3D face-mapping preview / export (nearest texture)."""
    from .preprocess import InputError, load_rgba
    from .pipeline import run_stage_a
    from .view3d import FACES, FACE_SHAPES, SHAPES, export_obj, render_gif, render_view

    from .cancel import BudgetExceeded  # v2.5 weekend check 3: except clause needs it

    if args.shape not in SHAPES:
        return _fail(args, "E_BAD_SHAPE", f"use {', '.join(SHAPES)}", EXIT_INPUT)
    fmt = args.format or "png"
    if fmt not in ("png", "gif", "obj"):
        return _fail(args, "E_BAD_VIEW3D_FORMAT", "use png, gif or obj", EXIT_INPUT)
    if not Path(args.input).exists():
        return _fail(args, "E_INPUT_NOT_FOUND", args.input, EXIT_NOT_FOUND,
                     input=str(args.input))
    try:
        rgba = load_rgba(args.input)
    except InputError as e:
        return _fail(args, e.code, e, EXIT_INPUT, input=str(args.input))
    except Exception as e:  # unreadable / unsupported file → input error
        return _fail(args, "E_INPUT_FORMAT", e, EXIT_INPUT, input=str(args.input))
    size = int(args.size)
    if size < 8 or size > 1024:
        return _fail(args, "E_BAD_SIZE", "size must be 8..1024", EXIT_INPUT)
    if not (math.isfinite(float(args.yaw)) and math.isfinite(float(args.pitch))):
        return _fail(args, "E_BAD_ANGLE", "yaw and pitch must be finite", EXIT_INPUT)
    if fmt == "gif":
        if int(args.frames) < 1:
            return _fail(args, "E_BAD_FRAMES", "frames must be >= 1", EXIT_INPUT)
        if not math.isfinite(float(args.fps)) or float(args.fps) <= 0:
            return _fail(args, "E_BAD_FPS", "fps must be a finite number > 0", EXIT_INPUT)
    # v2.5 re-check 9: per-face textures (cube/box only)
    face_paths = {f: getattr(args, f"face_{f}", None) for f in FACES}
    face_paths = {f: p for f, p in face_paths.items() if p}
    face_tex = None
    faces_summary: dict[str, dict] = {}
    if face_paths:
        if args.shape not in FACE_SHAPES:
            return _fail(args, "E_FACE_NOT_SUPPORTED",
                         f"per-face textures need --shape cube or box (not {args.shape})",
                         EXIT_INPUT)
        face_tex = {}
        for fname in FACES:
            p = face_paths.get(fname)
            if not p:
                continue
            if not Path(p).exists():
                return _fail(args, "E_INPUT_NOT_FOUND", p, EXIT_NOT_FOUND, input=str(p))
            try:
                rgba_f = load_rgba(p)
            except InputError as e:
                return _fail(args, e.code, e, EXIT_INPUT, input=str(p))
            except Exception as e:  # not an image / unreadable
                return _fail(args, "E_INPUT_FORMAT", e, EXIT_INPUT, input=str(p))
            from .view3d import snap_face_texture

            try:
                res_f, pitch_f, escalated_f = snap_face_texture(
                    rgba_f, palette_size=args.palette_size)
            except InputError as e:
                return _fail(args, e.code, e, EXIT_INPUT, input=str(p))
            except BudgetExceeded as e:
                det = e.details()
                msg = f"{e} — {det['hint']}" if det.get("hint") else str(e)
                return _fail(args, "E_SNAP_BUDGET", msg, EXIT_CONVERT, input=str(p),
                             budget=det)
            face_tex[fname] = {"idx": res_f.idx, "palette": list(res_f.palette.hexes)}
            faces_summary[fname] = {"input": str(p),
                                    "width": int(res_f.idx.shape[1]),
                                    "height": int(res_f.idx.shape[0]),
                                    "pitch": round(float(pitch_f), 3),
                                    "escalated": bool(escalated_f)}
    try:
        res = run_stage_a(rgba, palette_size=args.palette_size)
    except InputError as e:
        return _fail(args, e.code, e, EXIT_INPUT, input=str(args.input))
    except BudgetExceeded as e:
        det = e.details()
        msg = f"{e} — {det['hint']}" if det.get("hint") else str(e)
        return _fail(args, "E_SNAP_BUDGET", msg, EXIT_CONVERT, input=str(args.input),
                     budget=det)
    pal_hex = list(res.palette.hexes)
    ext = "zip" if fmt == "obj" else fmt
    out = Path(args.output) if args.output else Path(
        str(Path(args.input).with_suffix("")) + f"_3d_{args.shape}.{ext}")
    if fmt == "png":
        arr = render_view(res.idx, pal_hex, shape=args.shape, yaw=args.yaw,
                          pitch=args.pitch, size=size, face_tex=face_tex)
        from PIL import Image

        buf = __import__("io").BytesIO()
        Image.fromarray(arr, mode="RGBA").save(buf, format="PNG")
        data = buf.getvalue()
    elif fmt == "gif":
        data = render_gif(res.idx, pal_hex, shape=args.shape, pitch=args.pitch,
                          size=size, frames=int(args.frames),
                          fps=float(args.fps), face_tex=face_tex)
    else:
        from .server.studio import build_export_zip

        members = export_obj(res.idx, pal_hex, shape=args.shape, face_tex=face_tex)
        data = build_export_zip(sorted(members.items()))
    err = _write_bytes(str(out), data)
    if err is not None:
        return _fail(args, "E_OUTPUT_WRITE", err, EXIT_OUTPUT)
    summary = {"output": str(out), "shape": args.shape, "format": fmt,
               "width": int(res.idx.shape[1]), "height": int(res.idx.shape[0]),
               "palette_count": len(pal_hex), "size": size, "yaw": args.yaw,
               "pitch": args.pitch}
    if faces_summary:
        summary["faces"] = faces_summary
    if _wants_json(args):
        payload = dict(summary)
        payload.update({"ok": True, "command": "view3d", "exit_code": EXIT_OK,
                        "input": str(args.input), "outputs": [str(out)],
                        "warnings": list(res.report.warnings)})
        _json_out(payload)
    else:
        print(json.dumps(summary, ensure_ascii=False))
    return EXIT_OK


def cmd_mcp(args) -> int:
    """v0.6.6 A4: run the GridLock MCP server (optional: pip install -e ".[mcp]")."""
    try:
        from .mcp_server import run as mcp_run
    except ModuleNotFoundError as e:
        return _fail(args, "E_MCP_MISSING",
                     f'the MCP SDK is not installed ({e.name}); run: pip install -e ".[mcp]"',
                     EXIT_INPUT)
    try:
        mcp_run(transport=args.transport)
    except Exception as e:  # noqa: BLE001 - server start failure
        return _fail(args, "E_MCP_START", e, 1)
    return EXIT_OK


def cmd_serve(args) -> int:  # M2
    from .server.app import serve

    return serve(port=args.port, no_browser=args.no_browser, project_dir=args.project,
                 app_mode=bool(args.app), json_out=_wants_json(args))


def cmd_app(args) -> int:  # A-17
    from .server.app import serve

    return serve(port=args.port, no_browser=False, project_dir=args.project,
                 app_mode=True, json_out=_wants_json(args))



_ANIM_EXIT_CODES = {
    "E_AMBIGUOUS_GRID": EXIT_GRID,
    "E_DENSE_GRID_BUDGET": EXIT_CONVERT,
    "E_OUTPUT_WRITE": EXIT_OUTPUT,
}


def cmd_animate(args) -> int:
    """v3.0: animation frames (GIF / folder / sheet+meta) → one clean 1× set."""
    from .anim_input import AnimError

    try:
        return _cmd_animate_impl(args)
    except AnimError as e:
        ec = _ANIM_EXIT_CODES.get(e.code, EXIT_INPUT)
        return _fail(args, e.code, e.message, ec, input=str(args.input), details=e.details)
    except Exception as e:  # never die silently: always one JSON/report line
        return _fail(args, "E_INTERNAL", f"{type(e).__name__}: {e}", EXIT_INTERNAL,
                     input=str(args.input))


def _cmd_animate_impl(args) -> int:
    from .anim_align import align_frames, parse_airborne
    from .anim_export import (build_anim_aseprite, build_anim_sheet_zip,
                              build_frames_zip, build_preview_gif, resolve_exports)
    from .anim_input import AnimError, dedupe_anim, load_anim_set
    from .anim_palette import DEFAULT_PALETTE_SIZE
    from .anim_parts import track_parts
    from .anim_set import run_anim_set

    if not Path(args.input).exists():
        return _fail(args, "E_INPUT_NOT_FOUND", str(args.input), EXIT_NOT_FOUND,
                     input=str(args.input))
    out_dir = Path(args.output)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return _fail(args, "E_OUTPUT_WRITE", str(e), EXIT_OUTPUT, input=str(args.input))

    anim = load_anim_set(args.input, input_kind=args.input_kind or "auto",
                         sheet_json=args.sheet_json, grid=args.grid, cell=args.cell,
                         max_frames=int(args.max_frames))
    deduped = 0
    if getattr(args, "dedupe_frames", False):
        before = anim.count
        anim, deduped = dedupe_anim(anim)
        if deduped:
            anim.warnings.append(
                f"dedupe: merged {deduped} consecutive duplicate frame(s) ({before} -> {anim.count})")
    pitch = None
    if args.pitch:
        try:
            pitch = _parse_pitch(args.pitch)
        except ValueError as e:
            return _fail(args, "E_BAD_GRID_OVERRIDE", e, EXIT_INPUT, input=str(args.input))
    palette_lock = None
    palette_warnings: list[str] = []
    if args.palette_file:
        try:
            palette_lock, palette_warnings = _load_palette_file(args.palette_file)
        except ValueError as e:
            return _fail(args, "E_PALETTE_FILE", e, EXIT_INPUT, input=str(args.input))

    palette_size = args.palette_size if args.palette_size is not None else DEFAULT_PALETTE_SIZE
    res = run_anim_set(anim, ref_frame=args.ref_frame, pitch=pitch,
                       phase_per_frame=bool(args.pitch_lock),
                       palette_size=palette_size, palette_lock=palette_lock,
                       palette_mode=args.palette_mode or "shared_union",
                       continue_on_error=bool(args.continue_on_error),
                       background=args.background or "auto",
                       background_edge=args.background_edge or "hard")

    ok_frames = res.frames
    pos_of = {f.index: k for k, f in enumerate(ok_frames)}
    air = parse_airborne(args.airborne)
    for i in air:
        if not (0 <= i < anim.count):
            raise AnimError("E_ANIM_ALIGN",
                            f"--airborne frame {i} is out of range (0..{anim.count - 1})",
                            {"frame_index": i, "frames": anim.count})
    air_pos = [pos_of[i] for i in air if i in pos_of]
    aligned = align_frames([f.result.idx for f in ok_frames], args.align or "auto",
                           source_kind=anim.source_kind, airborne=air_pos,
                           n_frames=len(ok_frames))

    pal_hex = list(res.palette_hexes)
    if not pal_hex and ok_frames:
        pal_hex = list(ok_frames[0].result.palette.hexes)

    parts_res = None
    if args.parts:
        ref_pos = pos_of.get(res.ref_frame, 0)
        parts_res = track_parts(aligned.idx, pal_hex, ref_frame=ref_pos)

    kinds = resolve_exports(args.export)
    durations = [int(anim.durations_ms[f.index]) for f in ok_frames]
    animation = {
        "ref_frame": int(res.ref_frame),
        "loop": anim.loop,
        "durations_ms": durations,
        "airborne": air,
        "palette_source": res.palette_source,
        "drift": res.drift,
        "part_tracks": parts_res.tracks if parts_res is not None else [],
    }
    outputs: list[str] = []
    write_errors: list[str] = []
    if "sheet" in kinds:
        data = build_anim_sheet_zip(
            aligned.idx, pal_hex, durations_ms=durations, scale=int(args.scale),
            pitch_locked=res.pitch_locked, pitch=res.pitch, pitch_source=res.pitch_source,
            baseline=aligned.baseline if aligned.mode != "none" else None,
            baseline_shifts=aligned.shifts if aligned.mode != "none" else None,
            animation=animation)
        pth = out_dir / "sheet.zip"
        err = _write_bytes(str(pth), data)
        if err: write_errors.append(err)
        else: outputs.append(str(pth))
    if "frames" in kinds:
        data = build_frames_zip(aligned.idx, pal_hex, durations_ms=durations, scale=int(args.scale))
        pth = out_dir / "frames.zip"
        err = _write_bytes(str(pth), data)
        if err: write_errors.append(err)
        else: outputs.append(str(pth))
    if "aseprite" in kinds:
        data = build_anim_aseprite(aligned.idx, pal_hex,
                                   part_maps=parts_res.part_maps if parts_res is not None else None,
                                   names=parts_res.names if parts_res is not None else None,
                                   durations_ms=durations)
        pth = out_dir / "animation.aseprite"
        err = _write_bytes(str(pth), data)
        if err: write_errors.append(err)
        else: outputs.append(str(pth))
    if args.gif:
        data = build_preview_gif(aligned.idx, pal_hex, durations_ms=durations)
        pth = out_dir / "preview.gif"
        err = _write_bytes(str(pth), data)
        if err: write_errors.append(err)
        else: outputs.append(str(pth))
    if write_errors:
        return _fail(args, "E_OUTPUT_WRITE", "; ".join(write_errors), EXIT_OUTPUT,
                     input=str(args.input), outputs=outputs)

    warnings = (list(anim.warnings) + list(res.warnings) + list(palette_warnings)
                + list(aligned.warnings))
    if air and aligned.mode == "none":
        # Safety sweep 2027-01-01: --airborne is a baseline-align option; with align
        # "none" (the GIF/APNG/WebP auto default) it used to be silently ignored.
        warnings.append("align: --airborne has no effect because the alignment mode is none "
                        "(use --align baseline or center)")
    if parts_res is not None:
        warnings += list(parts_res.warnings)
    # v3.0 spec §7: per-frame quality_lint is recorded (advisory) — a lint
    # failure never fails the run, it is collected into warnings.
    frame_lint: list[dict[str, Any]] = []
    for f in ok_frames:
        ql = getattr(f.result.report, "quality_lint", None)
        if not isinstance(ql, dict):
            continue
        failed = list(ql.get("failed") or [])
        frame_lint.append({"frame": int(f.index), "pass": bool(ql.get("pass")),
                           "failed": failed})
        if failed:
            warnings.append(f"frame {f.index}: quality_lint_failed ({', '.join(map(str, failed))})")
    partial = bool(res.partial)
    bg_info = res.background or {}
    bg_fallback = bool(bg_info.get("fallback")) and bg_info.get("requested") == "remove"
    bg_downgraded = bool(bg_info.get("edge_downgraded"))
    exit_code = EXIT_GRID if partial else (EXIT_GATE if bg_fallback else EXIT_OK)
    payload = {
        "ok": not partial,
        "command": "animate",
        "exit_code": exit_code,
        "outcome": ("partial_failure" if partial
                    else ("background_fallback" if bg_fallback else "ok")),
        "partial": partial,
        "background_fallback": bg_fallback,
        "background_edge_downgraded": bg_downgraded,
        "deduped_frames": int(deduped),
        "input": str(args.input),
        "outputs": outputs,
        "frames": len(ok_frames),
        "frames_total": anim.count,
        "frames_ok": [f.index for f in ok_frames],
        "frames_failed": res.frame_errors,
        "source_kind": anim.source_kind,
        "size": [anim.width, anim.height],
        "pitch": [round(float(res.pitch[0]), 4), round(float(res.pitch[1]), 4)],
        "pitch_locked": res.pitch_locked,
        "pitch_source": res.pitch_source,
        "ref_frame": int(res.ref_frame),
        "palette_source": res.palette_source,
        "palette_count": len(pal_hex),
        "drift": res.drift,
        "frame_lint": frame_lint,
        "background": res.background,
        "align": aligned.meta(),
        "parts": ({"count": len(parts_res.names), "names": parts_res.names,
                   "tracks": parts_res.tracks, "review": parts_res.review,
                   "unknown_px": parts_res.unknown_px} if parts_res is not None else None),
        "warnings": warnings,
        "mixel_warning": any("mixel" in str(w) for w in warnings),
    }
    if bg_fallback:
        # --background remove was asked for and the gate refused: say so where a
        # person (not only a JSON reader) will see it.
        print(f"⚠️  background: --background remove fell back to keep — "
              f"{bg_info.get('fallback_reason') or 'the model was not confident'}",
              file=sys.stderr)
        print("⚠️  the background is STILL in the output (nothing was removed)",
              file=sys.stderr)
    if bg_downgraded:
        print(f"⚠️  background: --background-edge soft was refused — "
              f"{bg_info.get('edge_downgrade_reason') or ''}; used the hard cut instead",
              file=sys.stderr)
    if _wants_json(args):
        _json_out(payload)
    else:
        print(f"animate: {len(ok_frames)} frame(s) → {', '.join(outputs) or 'no outputs'}")
        if bg_fallback:
            print(f"background: keep (fallback) — {bg_info.get('fallback_reason') or ''}")
        elif bg_downgraded:
            print("background: remove (hard cut; the soft edge was refused)")
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gridlock")
    # --json is accepted both before and after the subcommand
    p.add_argument("--json", dest="json_global", action="store_true",
                   help="print one machine-readable JSON result on stdout")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true",
                        help="print one machine-readable JSON result on stdout")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("snap", parents=[common],
                       help="restore a pixel-art grid from a corrupted/upscaled image")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--report")
    s.add_argument("--palette-size", type=int)
    s.add_argument("--palette-file",
                   help="lock to the colours of a .gpl/.hex/.pal palette file "
                        "(only those colours are used; v2.5)")
    s.add_argument("--outline", choices=["none", "auto", "preset"], default="none")
    s.add_argument("--outline-index", type=int)
    s.add_argument("--dither", action="store_true")
    s.add_argument("--deterministic-png", action="store_true")
    s.add_argument("--w-e", type=float)
    s.add_argument("--w-w", type=float)
    s.add_argument("--lambda-cell", type=float)
    # v0.3.0 Step 1: manual grid recovery (A1 skipped, phase scan only)
    ov = s.add_mutually_exclusive_group()
    ov.add_argument("--pitch", metavar="K[KX,KY]",
                    help="cell size in source px (single value or KX,KY); skips A1")
    ov.add_argument("--grid", metavar="WxH",
                    help="logical grid cols x rows; skips A1")
    s.set_defaults(func=cmd_snap)

    px = sub.add_parser("pixelize", parents=[common],
                        help="pixelize a continuous-tone image to a target size")
    px.add_argument("input")
    px.add_argument("--size", type=int, default=32)
    px.add_argument("-o", "--output")
    px.add_argument("--report")
    px.add_argument("--palette-size", type=int)
    px.add_argument("--palette-file",
                    help="lock to the colours of a .gpl/.hex/.pal palette file "
                         "(only those colours are used; v2.5)")
    px.add_argument("--outline", choices=["none", "auto", "preset"], default="none")
    px.add_argument("--deterministic-png", action="store_true")
    px.set_defaults(func=cmd_pixelize)

    b = sub.add_parser("bench", parents=[common], help="run the P0 benchmark")
    b.add_argument("--split", choices=["calibration", "evaluation"])
    b.add_argument("--corruption", nargs="*")
    b.add_argument("--scale", type=int, default=6)
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--palette-size", type=int, default=16)
    b.add_argument("--out", default="reports/bench.json")
    b.set_defaults(func=cmd_bench)

    bt = sub.add_parser("batch", parents=[common],
                        help="process a folder of images (v0.3.0)")
    bt.add_argument("input", help="input folder")
    bt.add_argument("-o", "--output", required=True, help="output folder")
    bt.add_argument("--recursive", action="store_true",
                    help="recurse into sub-folders and preserve relative paths")
    bt.add_argument("--overwrite", action="store_true", help="overwrite existing outputs")
    bt.add_argument("--palette-lock", action="store_true",
                    help="lock the first good frame's palette for the rest")
    bt.add_argument("--palette-file", help="lock to an existing .gpl/.hex/.pal palette")
    bt.add_argument("--pitch-lock", dest="pitch_lock", action="store_true",
                    help="lock the first good frame's pitch for every frame (v0.6.6 A3)")
    bt.add_argument("--pitch", metavar="K[KX,KY]", default=None,
                    help="use this pitch for every frame (single value or KX,KY)")
    bt.add_argument("--scale", type=int, choices=[1, 4, 8], default=1)
    bt.add_argument("--palette-size", type=int)
    bt.add_argument("--orphan-max-delta-e", type=float, default=0.15)
    bt.add_argument("--strict", action="store_true", help="stop at the first error/ambiguous")
    bt.add_argument("--report", help="write the summary JSON report here")
    bt.set_defaults(func=cmd_batch)

    sh = sub.add_parser("sheet", parents=[common],
                        help="build a Sheet ZIP from image files/folders (v2.0 Step 2)")
    sh.add_argument("input", nargs="+", help="image files or folders")
    sh.add_argument("-o", "--output", required=True, help="output .zip path")
    sh.add_argument("--scale", type=int, choices=[1, 4, 8], default=1)
    sh.add_argument("--atlas-palette-mode", dest="atlas_palette_mode",
                    choices=["shared", "per_frame", "shared_order"], default="shared",
                    help="shared (default: lock all frames to frame 1's palette), "
                         "per_frame (keep each frame's own colours) or "
                         "shared_order (frame 0 order fixed, new colours appended)")
    sh.add_argument("--lock-grid", dest="lock_grid", action="store_true",
                    help="lock every frame to frame 0's pitch/phase (no 1px jitter)")
    sh.add_argument("--pitch-lock", dest="pitch_lock", action="store_true",
                    help="one pitch for the whole set: the first frame's pitch (v2.5; "
                         "phase is still scanned per frame)")
    sh.add_argument("--pitch", metavar="K[KX,KY]", default=None,
                    help="one explicit pitch for the whole set (v2.5; phase per frame)")
    sh.add_argument("--align-baseline", dest="align_baseline", action="store_true",
                    help="align every frame's feet on one ground line (v2.5)")
    sh.add_argument("--engine", choices=["godot"], default=None,
                    help="also write engine metadata into the Sheet ZIP (v2.5: godot → sheet_frames.tres)")
    sh.add_argument("--engine-animation", dest="engine_animation", default="default",
                    help="animation name for the engine metadata (default: default)")
    sh.add_argument("--engine-fps", dest="engine_fps", type=float, default=5.0,
                    help="animation fps for the engine metadata (default: 5.0)")
    sh.add_argument("--engine-no-loop", dest="engine_no_loop", action="store_true",
                    help="mark the engine animation as non-looping")
    sh.add_argument("--palette-size", type=int)
    sh.add_argument("--palette-file",
                    help="lock every frame to the colours of a .gpl/.hex/.pal "
                         "palette file (v2.5)")
    sh.add_argument("--recursive", action="store_true")
    sh.add_argument("--pid", default=None, help="project id used in sheet.json / .gpl names")
    sh.set_defaults(func=cmd_sheet)

    sv = sub.add_parser("serve", parents=[common], help="local cockpit web server (M2)")
    sv.add_argument("--port", type=int, default=0)
    sv.add_argument("--no-browser", action="store_true")
    sv.add_argument("--project")
    sv.add_argument("--app", action="store_true", help="open in a desktop app window (A-17)")
    sv.set_defaults(func=cmd_serve)

    ap = sub.add_parser("app", parents=[common],
                        help="GridLock Desktop Studio in a native app window (A-17)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--project")
    ap.set_defaults(func=cmd_app)

    sm = sub.add_parser("seam", parents=[common],
                        help="check tile edges for seams (left/right, top/bottom wrap) (v2.5)")
    sm.add_argument("input", nargs="+", help="tile image files or folders")
    sm.add_argument("--tol", type=float, default=0.0,
                    help="OKLab colour distance a mismatched edge pair may have (default 0 = exact)")
    sm.add_argument("--recursive", action="store_true")
    sm.add_argument("--report", help="write the seam report JSON here")
    sm.set_defaults(func=cmd_seam)

    v3 = sub.add_parser("view3d", parents=[common],
                        help="3D face-mapping preview / export (nearest texture) (v2.5)")
    v3.add_argument("input", help="sprite image (Stage A snap is run first)")
    v3.add_argument("-o", "--output")
    # v2.5 weekend check 3: keep choices out of argparse so the documented
    # E_BAD_VIEW3D_FORMAT / E_BAD_SHAPE (exit 2, JSON error.code) are what the
    # CLI actually returns instead of E_USAGE "invalid choice".
    v3.add_argument("--format", default="png", help="png (default) | gif | obj")
    v3.add_argument("--shape", default="cube",
                    help="plane | cube (default) | box | octa")
    v3.add_argument("--yaw", type=float, default=30.0)
    v3.add_argument("--pitch", type=float, default=20.0)
    v3.add_argument("--size", type=int, default=256)
    v3.add_argument("--frames", type=int, default=24)
    v3.add_argument("--fps", type=float, default=12.0)
    v3.add_argument("--palette-size", type=int)
    for _face in ("front", "back", "left", "right", "top", "bottom"):
        v3.add_argument(f"--face-{_face}", dest=f"face_{_face}",
                        help=f"per-face texture image for the {_face} face (cube/box only)")
    v3.set_defaults(func=cmd_view3d)

    an = sub.add_parser("animate", parents=[common],
                        help="animation frames (GIF/folder/sheet) → one clean 1x set (v3.0)")
    an.add_argument("input")
    an.add_argument("-o", "--output", required=True, help="output folder")
    an.add_argument("--input-kind", dest="input_kind", default="auto",
                    choices=["auto", "gif", "apng", "webp", "folder", "sheet"])
    an.add_argument("--sheet-json", dest="sheet_json", default=None)
    an.add_argument("--grid", default=None, help="RxC for a sheet input")
    an.add_argument("--cell", default=None, help="WxH for a sheet input")
    an.add_argument("--ref-frame", dest="ref_frame", type=int, default=None)
    an.add_argument("--pitch", metavar="K[KX,KY]", default=None)
    an.add_argument("--pitch-lock", dest="pitch_lock", action="store_true",
                    help="lock pitch only; scan phase per frame")
    an.add_argument("--palette-mode", dest="palette_mode", default="shared_union",
                    choices=["shared_union", "per_frame"])
    an.add_argument("--palette-size", dest="palette_size", type=int, default=None)
    an.add_argument("--palette-file", dest="palette_file", default=None)
    an.add_argument("--align", default="auto", choices=["auto", "baseline", "none", "center"])
    an.add_argument("--airborne", default=None,
                    help="comma frame indices excluded from the baseline")
    an.add_argument("--export", default="sheet", choices=["sheet", "frames", "aseprite", "all"])
    an.add_argument("--scale", type=int, choices=[1, 4, 8], default=1)
    an.add_argument("--gif", action="store_true", help="also write preview.gif")
    an.add_argument("--parts", action="store_true", help="track parts across frames")
    an.add_argument("--max-frames", dest="max_frames", type=int, default=64)
    an.add_argument("--continue-on-error", dest="continue_on_error", action="store_true")
    an.add_argument("--dedupe-frames", dest="dedupe_frames", action="store_true",
                    help="merge consecutive identical frames (default off)")
    an.add_argument("--background-edge", dest="background_edge", default="hard",
                    choices=["hard", "soft"],
                    help="boundary cut: hard (default) | soft (fade the rim band "
                         "tau..tau_soft to partial alpha when the subject is a glow)")
    an.add_argument("--background", default="auto", choices=["auto", "keep", "remove"],
                    help="background handling: auto (Stage A A0, default) | keep (leave it) "
                         "| remove (one model from the reference frame, applied to every frame)")
    an.set_defaults(func=cmd_animate)

    mc = sub.add_parser("mcp", parents=[common],
                        help='run the GridLock MCP server for AI agents (pip install -e ".[mcp]")')
    mc.add_argument("--transport", choices=["stdio"], default="stdio",
                    help="MCP transport (stdio)")
    mc.set_defaults(func=cmd_mcp)

    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # v0.5.7: a Windows cp949 console must not crash on Korean/emoji paths
    from .filename_safety import ensure_utf8_stdio

    ensure_utf8_stdio()
    want_json = "--json" in argv
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        rc = EXIT_INPUT if e.code != 0 else EXIT_OK
        if want_json and rc != EXIT_OK:
            _json_out({"ok": False, "command": None, "exit_code": rc,
                       "error": {"code": "E_USAGE", "message": "bad arguments"},
                       "warnings": []})
        return rc
    if getattr(args, "json_global", False):
        args.json = True
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return EXIT_INTERNAL
    except SystemExit as e:
        return int(e.code or 0)
    except Exception as e:
        if _wants_json(args):
            _json_out({"ok": False, "command": args.cmd, "exit_code": EXIT_INTERNAL,
                       "error": {"code": "E_INTERNAL", "message": str(e)},
                       "warnings": []})
        else:
            print(f"error: E_INTERNAL: {e}", file=sys.stderr)
        return EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
