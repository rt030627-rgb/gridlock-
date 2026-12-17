"""v0.3.0 Step 2: folder batch CLI (``gridlock batch``).

Streams one image at a time (O(1) memory), preserves relative sub-paths under
``--recursive``, skips existing outputs unless ``--overwrite``, and supports
``--palette-lock`` / ``--palette-file``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from .memory_util import maybe_malloc_trim

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def discover_images(input_dir: Path, recursive: bool) -> list[tuple[str, Path]]:
    """Deterministic (UTF-8 relative posix path ascending) image list."""
    root = Path(input_dir)
    it = root.rglob("*") if recursive else root.glob("*")
    items: list[tuple[str, Path]] = []
    for p in it:
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            rel = p.relative_to(root).as_posix()
            items.append((rel, p))
    items.sort(key=lambda t: t[0])
    return items


def _write_png(path: Path, idx: np.ndarray, pal_rgb: list[tuple[int, int, int]], scale: int) -> None:
    from .png_io import encode_indexed_png

    if scale != 1:
        idx = np.repeat(np.repeat(idx, scale, axis=0), scale, axis=1)
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    data = encode_indexed_png(cols, rows, pal_rgb, idx.tobytes(), deterministic=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def run_batch(
    input_dir: str | Path,
    output_dir: str | Path,
    *,
    recursive: bool = False,
    overwrite: bool = False,
    palette_lock: bool = False,
    palette_file: str | Path | None = None,
    scale: int = 1,
    strict: bool = False,
    palette_size: int | None = None,
    orphan_max_delta_e: float = 0.15,
) -> dict[str, Any]:
    """Process a folder of images; returns the JSON-serialisable report dict."""
    from .palette import parse_palette_file
    from .pipeline import run_stage_a
    from .preprocess import InputError, load_rgba

    if scale not in (1, 4, 8):
        raise ValueError("bad_scale")
    in_dir = Path(input_dir)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    locked: list[tuple[int, int, int]] | None = None
    if palette_file:
        colors, _warn = parse_palette_file(palette_file)
        if not colors:
            raise ValueError("empty_palette_file")
        locked = colors
        palette_lock = True

    files = discover_images(in_dir, recursive)
    entries: list[dict[str, Any]] = []
    counts = {"ok": 0, "skipped": 0, "ambiguous": 0, "failed": 0}
    stopped = False

    for rel, src in files:
        t0 = time.perf_counter()
        out_path = out_dir / Path(rel).with_suffix(".png")
        entry: dict[str, Any] = {"rel_path": rel, "out_path": out_path.relative_to(out_dir).as_posix()}
        if out_path.exists() and not overwrite:
            entry.update({"status": "skipped", "warnings": [], "elapsed_ms": 0.0})
            entries.append(entry)
            counts["skipped"] += 1
            continue
        try:
            rgba = load_rgba(src)
            res = run_stage_a(
                rgba, palette_size=palette_size, palette_lock=locked,
                orphan_max_delta_e=orphan_max_delta_e,
            )
            idx = res.idx
            pal_rgb = [(int(r), int(g), int(b)) for r, g, b in res.palette.rgb]
            _write_png(out_path, idx, pal_rgb, scale)
            if palette_lock and locked is None:
                locked = list(pal_rgb)
            status = "ambiguous" if res.grid.ambiguous else "ok"
            entry.update({
                "status": status,
                "cols": int(idx.shape[1]), "rows": int(idx.shape[0]),
                "pitch": [float(res.grid.pitch_x), float(res.grid.pitch_y)],
                "palette_size": len(pal_rgb),
                "warnings": list(res.report.warnings),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            })
            counts["ambiguous" if status == "ambiguous" else "ok"] += 1
            del rgba, res, idx
        except (InputError, Exception) as e:  # noqa: BLE001 - isolate per-file failures
            code = getattr(e, "code", "") or type(e).__name__
            entry.update({"status": "error", "error": str(code)[:200],
                          "warnings": [], "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)})
            entries.append(entry)
            counts["failed"] += 1
            maybe_malloc_trim()
            if strict:
                stopped = True
                break
            continue
        entries.append(entry)
        maybe_malloc_trim()
        if strict and entry.get("status") != "ok":
            stopped = True
            break

    if stopped:
        for rel, src in files[len(entries):]:
            pass  # remaining files are simply not processed in --strict mode
    report = {
        "input": str(in_dir), "output": str(out_dir), "recursive": bool(recursive),
        "overwrite": bool(overwrite), "scale": int(scale),
        "total": len(files), "processed": len(entries),
        "ok": counts["ok"], "skipped": counts["skipped"],
        "ambiguous": counts["ambiguous"], "failed": counts["failed"],
        "strict": bool(strict), "stopped_early": bool(stopped),
        "files": entries,
    }
    return report


def write_report(report: dict[str, Any], out: str | Path | None) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
