"""MCP tool layer for GridLock — plain Python, no MCP SDK import.

Every tool returns the same JSON contract as the CLI ``--json`` output
(``ok``, ``command``, ``exit_code``, ``input``, ``outputs``, ``pitch``,
``palette_count``, ``warnings``, ``mixel_warning``, ``error`` …), because it
runs the CLI itself and returns its JSON verbatim.  ``gridlock.mcp_server``
binds these four functions to the Model Context Protocol (optional install:
``pip install -e ".[mcp]"``).
"""

from __future__ import annotations

import contextlib
import io
import json
import time
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_INPUT = 2
EXIT_GRID = 3
EXIT_INTERNAL = 5
EXIT_NOT_FOUND = 6
EXIT_CONVERT = 7
EXIT_OUTPUT = 8


def _run_cli(argv: list[str]) -> dict[str, Any]:
    """Run ``gridlock.cli.main(argv)`` with ``--json`` and return its JSON object."""
    from .cli import main

    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = main(argv)
    for line in reversed(buf.getvalue().splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if isinstance(payload, dict):
            payload.setdefault("exit_code", int(rc))
            return payload
    return {
        "ok": False,
        "command": argv[0] if argv else None,
        "exit_code": int(rc),
        "error": {"code": "E_INTERNAL",
                  "message": (err.getvalue().strip() or "no JSON output")[:500]},
        "warnings": [],
    }


def _parse_pitch(text: str) -> tuple[float, float]:
    import math

    s = str(text).strip()
    parts = [p.strip() for p in s.replace("x", ",").replace("X", ",").split(",")]
    if "" in parts:
        raise ValueError(f"bad pitch: {text!r}")
    vals = [float(p) for p in parts]
    if len(vals) == 1:
        vals = [vals[0], vals[0]]
    if len(vals) != 2 or not all(math.isfinite(v) for v in vals) or any(v < 1.0 for v in vals):
        raise ValueError(f"pitch must be finite and >= 1.0 (got {text!r})")
    return vals[0], vals[1]


def _parse_grid(text: str) -> tuple[int, int]:
    import re

    parts = re.split(r"[xX×]", str(text).strip())
    if len(parts) != 2:
        raise ValueError(f"bad grid: {text!r}")
    cols, rows = int(parts[0]), int(parts[1])
    if not (1 <= cols <= 1024 and 1 <= rows <= 1024):
        raise ValueError(f"grid must be 1..1024 each (got {text!r})")
    return cols, rows


# --- 1) convert ---------------------------------------------------------------

def convert(input: str, output: str | None = None, mode: str = "snap", *,
            pitch: str | None = None, grid: str | None = None,
            size: int = 32, palette_size: int | None = None,
            palette_file: str | None = None,
            outline: str | None = None, deterministic_png: bool = False,
            report: str | None = None) -> dict[str, Any]:
    """Convert one image: ``mode="snap"`` (grid recovery) or ``mode="pixelize"``."""
    if mode not in ("snap", "pixelize"):
        return {"ok": False, "command": "convert", "exit_code": EXIT_INPUT,
                "error": {"code": "E_BAD_MODE",
                          "message": "mode must be 'snap' or 'pixelize'"},
                "warnings": []}
    argv = [mode, str(input), "--json"]
    if output:
        argv += ["-o", str(output)]
    if report:
        argv += ["--report", str(report)]
    if palette_size is not None:
        argv += ["--palette-size", str(int(palette_size))]
    if palette_file:
        argv += ["--palette-file", str(palette_file)]
    if outline:
        argv += ["--outline", str(outline)]
    if deterministic_png:
        argv.append("--deterministic-png")
    if mode == "snap":
        if pitch is not None:
            argv += ["--pitch", str(pitch)]
        if grid is not None:
            argv += ["--grid", str(grid)]
    else:
        argv += ["--size", str(int(size))]
    payload = _run_cli(argv)
    payload["command"] = "convert"
    payload["mode"] = mode
    return payload


# --- 2) batch -----------------------------------------------------------------

def batch(input: str, output: str, *, recursive: bool = False,
          overwrite: bool = False, palette_lock: bool = False,
          palette_file: str | None = None, pitch_lock: bool = False,
          pitch: str | None = None, scale: int = 1, strict: bool = False,
          palette_size: int | None = None, report: str | None = None) -> dict[str, Any]:
    """Convert a folder of images; per-file failures are isolated and recorded."""
    argv = ["batch", str(input), "-o", str(output), "--json"]
    if recursive:
        argv.append("--recursive")
    if overwrite:
        argv.append("--overwrite")
    if palette_lock:
        argv.append("--palette-lock")
    if palette_file:
        argv += ["--palette-file", str(palette_file)]
    if pitch_lock:
        argv.append("--pitch-lock")
    if pitch is not None:
        argv += ["--pitch", str(pitch)]
    if int(scale) != 1:
        argv += ["--scale", str(int(scale))]
    if strict:
        argv.append("--strict")
    if palette_size is not None:
        argv += ["--palette-size", str(int(palette_size))]
    if report:
        argv += ["--report", str(report)]
    payload = _run_cli(argv)
    payload["command"] = "batch"
    return payload


# --- 3) sheet -----------------------------------------------------------------

def sheet(inputs: list[str] | str, output: str, *, scale: int = 1,
          atlas_palette_mode: str = "shared", lock_grid: bool = False,
          recursive: bool = False, palette_size: int | None = None,
          palette_file: str | None = None,
          pid: str | None = None) -> dict[str, Any]:
    """Build a Sheet ZIP (atlas) from image files/folders."""
    if isinstance(inputs, str):
        inputs = [inputs]
    argv = ["sheet", *[str(x) for x in inputs], "-o", str(output), "--json"]
    if int(scale) != 1:
        argv += ["--scale", str(int(scale))]
    argv += ["--atlas-palette-mode", str(atlas_palette_mode)]
    if lock_grid:
        argv.append("--lock-grid")
    if recursive:
        argv.append("--recursive")
    if palette_size is not None:
        argv += ["--palette-size", str(int(palette_size))]
    if palette_file:
        argv += ["--palette-file", str(palette_file)]
    if pid:
        argv += ["--pid", str(pid)]
    payload = _run_cli(argv)
    payload["command"] = "sheet"
    return payload


# --- 3b) animate (v3.0) ------------------------------------------------------

def animate(input: str, output: str, *, input_kind: str = "auto",
            sheet_json: str | None = None, grid: str | None = None,
            cell: str | None = None, ref_frame: int | None = None,
            pitch: str | None = None, pitch_lock: bool = False,
            palette_mode: str = "shared_union", palette_size: int | None = None,
            palette_file: str | None = None, align: str = "auto",
            airborne: str | None = None, export: str = "sheet", scale: int = 1,
            gif: bool = False, parts: bool = False, max_frames: int = 64,
            continue_on_error: bool = False, dedupe_frames: bool = False,
            background: str = "auto", background_edge: str = "hard") -> dict[str, Any]:
    """Animation frames (GIF / APNG / WebP / folder / sheet+meta) → one clean 1× set.

    No motion generation. Reuses the 2.5 locks: one pitch/phase from the
    reference frame, one shared_union palette (or palette_file), baseline align
    (airborne frames excluded), optional part tracking, and exports (sheet zip,
    frames zip, multi-frame .aseprite, preview gif).
    """
    argv = ["animate", str(input), "-o", str(output), "--json",
            "--input-kind", str(input_kind), "--palette-mode", str(palette_mode),
            "--align", str(align), "--export", str(export),
            "--scale", str(int(scale)), "--max-frames", str(int(max_frames))]
    if sheet_json:
        argv += ["--sheet-json", str(sheet_json)]
    if grid:
        argv += ["--grid", str(grid)]
    if cell:
        argv += ["--cell", str(cell)]
    if ref_frame is not None:
        argv += ["--ref-frame", str(int(ref_frame))]
    if pitch:
        argv += ["--pitch", str(pitch)]
    if pitch_lock:
        argv.append("--pitch-lock")
    if palette_size is not None:
        argv += ["--palette-size", str(int(palette_size))]
    if palette_file:
        argv += ["--palette-file", str(palette_file)]
    if airborne:
        argv += ["--airborne", str(airborne)]
    if gif:
        argv.append("--gif")
    if parts:
        argv.append("--parts")
    if continue_on_error:
        argv.append("--continue-on-error")
    if dedupe_frames:
        argv.append("--dedupe-frames")
    if background:
        argv += ["--background", str(background)]
    if background_edge and background_edge != "hard":
        argv += ["--background-edge", str(background_edge)]
    payload = _run_cli(argv)
    payload["command"] = "animate"
    return payload


# --- 4) parts -----------------------------------------------------------------

def parts(input: str, output: str | None = None, *, format: str | None = None,
          pitch: str | None = None, grid: str | None = None,
          palette_size: int | None = None, outline: str | None = None,
          max_parts: int | None = None, min_part_px: int | None = None,
          target_parts: int | None = None) -> dict[str, Any]:
    """Propose a part partition for one image; optionally export zip/aseprite.

    ``format`` defaults to the ``output`` suffix (``.zip`` → Parts ZIP,
    ``.aseprite`` → multi-layer Aseprite) or ``"none"`` (proposal only).
    """
    from .cancel import BudgetExceeded
    from .parts import PROPOSE_DEFAULTS, propose_parts
    from .parts_export import build_aseprite_bytes, build_parts_zip
    from .pipeline import run_stage_a
    from .preprocess import InputError, load_rgba

    def _fail(code: str, message: Any, exit_code: int) -> dict[str, Any]:
        return {"ok": False, "command": "parts", "exit_code": exit_code,
                "input": str(input), "outputs": [],
                "error": {"code": code, "message": str(message)[:300]},
                "warnings": []}

    if not Path(input).exists():
        return _fail("E_INPUT_NOT_FOUND", input, EXIT_NOT_FOUND)
    if format is None:
        if output is None:
            format = "none"
        elif str(output).lower().endswith(".aseprite"):
            format = "aseprite"
        elif str(output).lower().endswith(".zip"):
            format = "zip"
        else:
            format = "zip"
    if format not in ("none", "zip", "aseprite"):
        return _fail("E_BAD_PARTS_FORMAT", format, EXIT_INPUT)
    if format != "none" and not output:
        return _fail("E_OUTPUT_REQUIRED", "output path is required to export", EXIT_INPUT)

    manual_grid = manual_pitch = None
    try:
        if grid is not None:
            manual_grid = _parse_grid(grid)
        if pitch is not None:
            manual_pitch = _parse_pitch(pitch)
    except ValueError as e:
        return _fail("E_BAD_GRID_OVERRIDE", e, EXIT_INPUT)

    t0 = time.perf_counter()
    try:
        rgba = load_rgba(input)
    except InputError as e:
        return _fail(e.code, e, EXIT_INPUT)
    except Exception as e:  # safety sweep 2027-01-01: unreadable/corrupt image must be a structured error
        return _fail("E_INPUT_FORMAT", e, EXIT_INPUT)
    try:
        res = run_stage_a(rgba, mode="snap", outline_mode=outline or "none",
                          palette_size=palette_size,
                          manual_grid=manual_grid, manual_pitch=manual_pitch)
    except InputError as e:
        return _fail(e.code, e, EXIT_INPUT)
    except BudgetExceeded as e:
        return _fail("E_SNAP_BUDGET", e, EXIT_CONVERT)

    idx = res.idx
    pal_hex = list(res.palette.hexes)
    kw: dict[str, Any] = {}
    if max_parts is not None:
        kw["max_parts"] = int(max_parts)
    if min_part_px is not None:
        kw["min_part_px"] = int(min_part_px)
    if target_parts is not None:
        kw["target_parts"] = int(target_parts)
    prop = propose_parts(idx, pal_hex, **kw)
    part_map = prop["part_map"]
    names = [p["name"] for p in prop["parts"]]
    sources = prop.get("sources") or [p.get("source", "island") for p in prop["parts"]]

    outputs: list[str] = []
    if format != "none" and output:
        try:
            if format == "zip":
                data = build_parts_zip(idx, pal_hex, part_map, names, sources,
                                       name=Path(str(input)).stem)
            else:
                data = build_aseprite_bytes(idx, pal_hex, part_map, names)
            out_path = Path(str(output))
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            outputs.append(str(out_path))
        except OSError as e:
            return _fail("E_OUTPUT_WRITE", e, EXIT_OUTPUT)

    warnings = list(res.report.warnings)
    if res.grid.ambiguous:
        warnings.append("ambiguous_grid")
    ambiguous = bool(res.grid.ambiguous)
    rc = EXIT_GRID if ambiguous else EXIT_OK
    payload: dict[str, Any] = {
        "ok": rc == EXIT_OK,
        "command": "parts",
        "exit_code": rc,
        "input": str(input),
        "output": outputs[0] if outputs else None,
        "outputs": outputs,
        "format": format,
        "width": int(idx.shape[1]),
        "height": int(idx.shape[0]),
        "pitch": {"x": round(float(res.grid.pitch_x), 6), "y": round(float(res.grid.pitch_y), 6)},
        "phase": {"x": round(float(res.grid.phase_x), 6), "y": round(float(res.grid.phase_y), 6)},
        "palette_count": int(len(pal_hex)),
        "palette": pal_hex,
        "warnings": warnings,
        "mixel_warning": res.report.mixel_warning,
        "digest": res.report.semantic_digest,
        "ambiguous": ambiguous,
        "part_count": len(prop["parts"]),
        "parts": prop["parts"],
        "boundary": prop.get("boundary"),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
    return payload


__all__ = ["convert", "batch", "sheet", "parts"]
