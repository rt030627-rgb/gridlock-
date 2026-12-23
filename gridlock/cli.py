"""gridlock CLI: snap, pixelize, bench, serve (M2), sheet (M3). Exit codes per §6.3."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_INPUT = 2
EXIT_GRID = 3
EXIT_GATE = 4
EXIT_INTERNAL = 5


def _emit_report(report: dict, out: str | None) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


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


def cmd_snap(args) -> int:
    from .preprocess import InputError, load_rgba
    from .pipeline import run_stage_a
    from .png_io import encode_indexed_png

    manual_grid = None
    manual_pitch = None
    if getattr(args, "grid", None):
        try:
            manual_grid = _parse_grid(args.grid)
        except ValueError as e:
            print(f"error: E_BAD_GRID_OVERRIDE: {e}", file=sys.stderr)
            return EXIT_INPUT
    if getattr(args, "pitch", None):
        try:
            manual_pitch = _parse_pitch(args.pitch)
        except ValueError as e:
            print(f"error: E_BAD_GRID_OVERRIDE: {e}", file=sys.stderr)
            return EXIT_INPUT

    try:
        rgba = load_rgba(args.input)
    except InputError as e:
        print(f"error: {e.code}: {e}", file=sys.stderr)
        return EXIT_INPUT
    except Exception as e:  # unreadable file
        print(f"error: E_INPUT_FORMAT: {e}", file=sys.stderr)
        return EXIT_INPUT

    params = {}
    if getattr(args, "w_e", None) is not None:
        params["w_e"] = args.w_e
    if getattr(args, "w_w", None) is not None:
        params["w_w"] = args.w_w
    if getattr(args, "lambda_cell", None) is not None:
        params["lambda_cell"] = args.lambda_cell
    try:
        res = run_stage_a(
            rgba, params, mode="snap",
            outline_mode=args.outline or "none",
            outline_index=getattr(args, "outline_index", None),
            dither=bool(getattr(args, "dither", False)),
            palette_size=getattr(args, "palette_size", None),
            manual_grid=manual_grid,
            manual_pitch=manual_pitch,
        )
    except InputError as e:
        print(f"error: {e.code}: {e}", file=sys.stderr)
        return EXIT_INPUT
    if res.grid.ambiguous or res.report.warnings.count("bg_needs_hitl") > 0:
        # still produce output but signal low confidence
        rc = EXIT_GRID
    else:
        rc = EXIT_OK
    if args.output:
        out_png = args.output
    else:
        out_png = str(Path(args.input).with_suffix("")) + ".snap.png"
    data = encode_indexed_png(
        res.idx.shape[1], res.idx.shape[0],
        [tuple(int(v) for v in c) for c in res.palette.rgb],
        res.idx.tobytes(), deterministic=bool(args.deterministic_png),
    )
    Path(out_png).write_bytes(data)
    if args.report:
        _emit_report(res.report.to_dict(), args.report)
    return rc


def cmd_pixelize(args) -> int:
    from .preprocess import InputError, load_rgba
    from .pipeline import run_stage_a
    from .png_io import encode_indexed_png

    try:
        rgba = load_rgba(args.input)
    except InputError as e:
        print(f"error: {e.code}: {e}", file=sys.stderr)
        return EXIT_INPUT
    res = run_stage_a(
        rgba, mode="pixelize", target_size=args.size,
        palette_size=getattr(args, "palette_size", None),
        outline_mode=getattr(args, "outline", None) or "none",
    )
    out_png = args.output or (str(Path(args.input).with_suffix("")) + ".pixelize.png")
    Path(out_png).write_bytes(
        encode_indexed_png(
            res.idx.shape[1], res.idx.shape[0],
            [tuple(int(v) for v in c) for c in res.palette.rgb],
            res.idx.tobytes(), deterministic=bool(args.deterministic_png),
        )
    )
    if args.report:
        _emit_report(res.report.to_dict(), args.report)
    return EXIT_OK


def cmd_bench(args) -> int:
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
            rgba = __import__("numpy").asarray(im.convert("RGBA")).copy()
            try:
                r = run_stage_a(rgba, palette_size=args.palette_size)
            except Exception as e:  # record and continue
                results.append({"name": o.name, "category": cat, "accuracy": 0.0,
                                "grid_exact": False, "error": str(e)})
                continue
            truth = __import__("numpy").frombuffer(o.index_grid, dtype="uint8").reshape(o.logical_h, o.logical_w)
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
    print(json.dumps(summary["overall"], ensure_ascii=False))
    return EXIT_OK


def cmd_batch(args) -> int:
    """v0.3.0 Step 2: folder batch with relative-path preservation & skip/overwrite."""
    from .batch import run_batch, write_report

    inp = Path(args.input)
    if not inp.is_dir():
        print(f"error: E_INPUT_NOT_DIR: {inp}", file=sys.stderr)
        return EXIT_INPUT
    try:
        report = run_batch(
            inp, args.output, recursive=bool(args.recursive),
            overwrite=bool(args.overwrite),
            palette_lock=bool(args.palette_lock),
            palette_file=args.palette_file, scale=int(args.scale),
            strict=bool(args.strict), palette_size=args.palette_size,
            orphan_max_delta_e=float(getattr(args, "orphan_max_delta_e", 0.15)),
        )
    except ValueError as e:
        print(f"error: E_BAD_BATCH_OPTION: {e}", file=sys.stderr)
        return EXIT_INPUT
    write_report(report, args.report)
    if args.report:
        print(json.dumps({k: report[k] for k in
                          ("total", "processed", "ok", "skipped", "ambiguous", "failed")},
                         ensure_ascii=False))
    if report["failed"] or report["ambiguous"]:
        return EXIT_GRID
    return EXIT_OK


def cmd_sheet(args) -> int:
    """v2.0 Step 2: build a Sheet ZIP from image files/folders (Stage A snap)."""
    from .batch import discover_images
    from .pipeline import run_stage_a
    from .preprocess import InputError, load_rgba
    from .server.sheet import ATLAS_PALETTE_MODES, build_sheet_zip_bytes

    mode = getattr(args, "atlas_palette_mode", "shared")
    if mode not in ATLAS_PALETTE_MODES:
        print("error: E_BAD_ATLAS_PALETTE_MODE: use shared, per_frame or shared_order", file=sys.stderr)
        return EXIT_INPUT
    scale = int(getattr(args, "scale", 1))
    if scale not in (1, 4, 8):
        print("error: E_BAD_SCALE: use 1, 4 or 8", file=sys.stderr)
        return EXIT_INPUT

    items: list[tuple[str, Path]] = []
    for raw in args.input:
        pth = Path(raw)
        if pth.is_dir():
            for rel, src in discover_images(pth, bool(getattr(args, "recursive", False))):
                items.append((Path(rel).name, src))
        elif pth.is_file():
            items.append((pth.name, pth))
        else:
            print(f"error: E_INPUT_NOT_FOUND: {raw}", file=sys.stderr)
            return EXIT_INPUT
    if not items:
        print("error: E_NO_FRAMES: no input images", file=sys.stderr)
        return EXIT_INPUT

    lock_grid = bool(getattr(args, "lock_grid", False))
    frames = []
    grid0 = None
    for name, src in items:
        try:
            rgba = load_rgba(src)
        except InputError as e:
            print(f"error: {e.code}: {src}", file=sys.stderr)
            return EXIT_INPUT
        if lock_grid and grid0 is not None:
            res = run_stage_a(rgba, palette_size=getattr(args, "palette_size", None),
                              grid_override=grid0)
        else:
            res = run_stage_a(rgba, palette_size=getattr(args, "palette_size", None))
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
                                 locked_phase=locked_phase)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(json.dumps({"output": str(out), "frames": len(frames), "scale": scale,
                      "atlas_palette_mode": mode, "lock_grid": lock_grid}, ensure_ascii=False))
    return EXIT_OK


def cmd_serve(args) -> int:  # M2
    from .server.app import serve

    return serve(port=args.port, no_browser=args.no_browser, project_dir=args.project,
                 app_mode=bool(getattr(args, "app", False)))


def cmd_app(args) -> int:  # A-17
    from .server.app import serve

    return serve(port=getattr(args, "port", 0), no_browser=False,
                 project_dir=getattr(args, "project", None), app_mode=True)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gridlock")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("snap", help="restore a pixel-art grid from a corrupted/upscaled image")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--report")
    s.add_argument("--palette-size", type=int)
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

    px = sub.add_parser("pixelize", help="pixelize a continuous-tone image to a target size")
    px.add_argument("input")
    px.add_argument("--size", type=int, default=32)
    px.add_argument("-o", "--output")
    px.add_argument("--report")
    px.add_argument("--palette-size", type=int)
    px.add_argument("--outline", choices=["none", "auto", "preset"], default="none")
    px.add_argument("--deterministic-png", action="store_true")
    px.set_defaults(func=cmd_pixelize)

    b = sub.add_parser("bench", help="run the P0 benchmark")
    b.add_argument("--split", choices=["calibration", "evaluation"])
    b.add_argument("--corruption", nargs="*")
    b.add_argument("--scale", type=int, default=6)
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--palette-size", type=int, default=16)
    b.add_argument("--out", default="reports/bench.json")
    b.set_defaults(func=cmd_bench)

    bt = sub.add_parser("batch", help="process a folder of images (v0.3.0)")
    bt.add_argument("input", help="input folder")
    bt.add_argument("-o", "--output", required=True, help="output folder")
    bt.add_argument("--recursive", action="store_true",
                    help="recurse into sub-folders and preserve relative paths")
    bt.add_argument("--overwrite", action="store_true", help="overwrite existing outputs")
    bt.add_argument("--palette-lock", action="store_true",
                    help="lock the first good frame's palette for the rest")
    bt.add_argument("--palette-file", help="lock to an existing .gpl/.hex/.pal palette")
    bt.add_argument("--scale", type=int, choices=[1, 4, 8], default=1)
    bt.add_argument("--palette-size", type=int)
    bt.add_argument("--orphan-max-delta-e", type=float, default=0.15)
    bt.add_argument("--strict", action="store_true", help="stop at the first error/ambiguous")
    bt.add_argument("--report", help="write the summary JSON report here")
    bt.set_defaults(func=cmd_batch)

    sh = sub.add_parser("sheet", help="build a Sheet ZIP from image files/folders (v2.0 Step 2)")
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
    sh.add_argument("--palette-size", type=int)
    sh.add_argument("--recursive", action="store_true")
    sh.add_argument("--pid", default=None, help="project id used in sheet.json / .gpl names")
    sh.set_defaults(func=cmd_sheet)

    sv = sub.add_parser("serve", help="local cockpit web server (M2)")
    sv.add_argument("--port", type=int, default=0)
    sv.add_argument("--no-browser", action="store_true")
    sv.add_argument("--project")
    sv.add_argument("--app", action="store_true", help="open in a desktop app window (A-17)")
    sv.set_defaults(func=cmd_serve)

    ap = sub.add_parser("app", help="GridLock Desktop Studio in a native app window (A-17)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--project")
    ap.set_defaults(func=cmd_app)

    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # v0.5.7: a Windows cp949 console must not crash on Korean/emoji paths
    from .filename_safety import ensure_utf8_stdio

    ensure_utf8_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return EXIT_INPUT if e.code != 0 else EXIT_OK
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return EXIT_INTERNAL
    except SystemExit as e:
        return int(e.code or 0)
    except Exception as e:
        print(f"error: E_INTERNAL: {e}", file=sys.stderr)
        return EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
