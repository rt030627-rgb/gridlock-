"""v0.3.0 Step 2: folder batch CLI (``gridlock batch``).

Streams one image at a time (O(1) memory), preserves relative sub-paths under
``--recursive``, skips existing outputs unless ``--overwrite``, and supports
``--palette-lock`` / ``--palette-file`` plus the v0.6.6 A3 locks: ``--pitch-lock``
(the first good frame's pitch for every frame) / ``--pitch K[KX,KY]`` (an
explicit pitch for every frame). Per-file failures are isolated and recorded
with ``error_code`` + ``error_message``; the summary says whether a run was a
partial failure.

v0.3.5 hardening (hole audit):
* an output folder nested inside the input folder is never re-discovered as
  input (its ``*.png`` outputs would otherwise be processed as sources);
* directory symlinks are never followed (loop-safe) and symlinked files are
  skipped (no escaping the input root);
* the relative path is always POSIX ``/`` and every output path component is
  Windows-safe (reserved device names, trailing dots/spaces);
* case-insensitive output collisions (``Hero.png`` vs ``hero.png``) get a
  deterministic ``~2`` suffix and a ``name_collision`` warning.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from .filename_safety import safe_relative_png
from .memory_util import maybe_malloc_trim

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def discover_images(input_dir: Path, recursive: bool,
                    exclude_dir: Path | None = None) -> list[tuple[str, Path]]:
    """Deterministic (UTF-8 relative posix path ascending) image list.

    ``exclude_dir`` (the output folder) and anything below it are skipped.
    Symlinks (files or directories) are skipped: a directory symlink can form a
    cycle and a file symlink can point outside the input root.
    """
    root = Path(input_dir)
    excl = exclude_dir.resolve() if exclude_dir is not None else None
    items: list[tuple[str, Path]] = []
    seen: set[tuple[int, int]] = set()

    def _scan(d: Path) -> None:
        try:
            st = d.stat()
        except OSError:
            return
        key = (st.st_dev, st.st_ino)
        if key in seen:
            return
        seen.add(key)
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for p in entries:
            try:
                if p.is_symlink():
                    continue
                if p.is_dir():
                    if excl is not None:
                        rp = p.resolve()
                        if rp == excl or excl in rp.parents:
                            continue
                    if recursive:
                        _scan(p)
                    continue
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                    items.append((p.relative_to(root).as_posix(), p))
            except OSError:
                continue

    _scan(root)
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
    pitch_lock: bool = False,
    pitch: tuple[float, float] | None = None,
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

    # v0.6.6 A3: one pitch for the whole batch — explicit (--pitch) or the first
    # good frame's pitch (--pitch-lock). The phase is still scanned per image, so
    # sprites of different sizes keep their own alignment while sharing cell size.
    locked_pitch: tuple[float, float] | None = pitch
    use_manual_pitch = pitch is not None or pitch_lock

    files = discover_images(in_dir, recursive, exclude_dir=out_dir)
    entries: list[dict[str, Any]] = []
    counts = {"ok": 0, "skipped": 0, "ambiguous": 0, "failed": 0}
    stopped = False
    # case-folded key -> the exact relative path already claimed on disk / earlier in this run
    owners: dict[str, str] = {}
    for p in out_dir.rglob("*.png"):
        try:
            if p.is_file() and not p.is_symlink():
                rel_existing = p.relative_to(out_dir).as_posix()
                owners.setdefault(rel_existing.casefold(), rel_existing)
        except OSError:
            continue

    for rel, src in files:
        t0 = time.perf_counter()
        out_rel = safe_relative_png(rel)
        extra_warn: list[str] = []
        owner = owners.get(out_rel.casefold())
        if owner is not None and owner != out_rel:
            # the output path differs only by case from a file already there
            n = 2
            stem = out_rel[:-4]
            while True:
                cand = f"{stem}~{n}.png"
                if owners.get(cand.casefold()) in (None, cand):
                    out_rel = cand
                    break
                n += 1
            extra_warn.append("name_collision")
        owners.setdefault(out_rel.casefold(), out_rel)
        out_path = out_dir / Path(out_rel)
        entry: dict[str, Any] = {"rel_path": rel, "out_path": out_rel}
        if out_path.exists() and not overwrite:
            entry.update({"status": "skipped", "warnings": extra_warn, "elapsed_ms": 0.0})
            entries.append(entry)
            counts["skipped"] += 1
            continue
        try:
            try:
                rgba = load_rgba(src)
            except InputError:
                raise
            except Exception as e:  # unreadable / unsupported file → same code as the CLI
                raise InputError("E_INPUT_FORMAT", str(e)[:300]) from e
            res = run_stage_a(
                rgba, palette_size=palette_size, palette_lock=locked,
                orphan_max_delta_e=orphan_max_delta_e,
                manual_pitch=locked_pitch if use_manual_pitch else None,
            )
            idx = res.idx
            pal_rgb = [(int(r), int(g), int(b)) for r, g, b in res.palette.rgb]
            _write_png(out_path, idx, pal_rgb, scale)
            if palette_lock and locked is None:
                locked = list(pal_rgb)
            if pitch_lock and locked_pitch is None:
                locked_pitch = (float(res.grid.pitch_x), float(res.grid.pitch_y))
            status = "ambiguous" if res.grid.ambiguous else "ok"
            entry.update({
                "status": status,
                "cols": int(idx.shape[1]), "rows": int(idx.shape[0]),
                "pitch": [float(res.grid.pitch_x), float(res.grid.pitch_y)],
                "palette_size": len(pal_rgb),
                "warnings": extra_warn + list(res.report.warnings),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            })
            counts["ambiguous" if status == "ambiguous" else "ok"] += 1
            del rgba, res, idx
        except Exception as e:  # noqa: BLE001 - isolate per-file failures (InputError included)
            code = (getattr(e, "code", "") or
                    ("E_OUTPUT_WRITE" if isinstance(e, OSError) else type(e).__name__))
            entry.update({"status": "error", "error": str(code)[:200],
                          "error_code": str(code)[:200],
                          "error_message": str(e)[:300],
                          "warnings": extra_warn,
                          "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)})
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

    succeeded = counts["ok"] + counts["ambiguous"]
    partial = counts["failed"] > 0 and succeeded > 0
    all_failed = counts["failed"] > 0 and succeeded == 0 and counts["skipped"] == 0
    report = {
        "input": str(in_dir), "output": str(out_dir), "recursive": bool(recursive),
        "overwrite": bool(overwrite), "scale": int(scale),
        "total": len(files), "processed": len(entries),
        "ok": counts["ok"], "skipped": counts["skipped"],
        "ambiguous": counts["ambiguous"], "failed": counts["failed"],
        "strict": bool(strict), "stopped_early": bool(stopped),
        "palette_lock": bool(palette_lock), "pitch_lock": bool(pitch_lock),
        "pitch": ([float(locked_pitch[0]), float(locked_pitch[1])]
                  if locked_pitch else None),
        "pitch_source": ("explicit" if pitch else ("first_frame" if pitch_lock else None)),
        "partial_failure": bool(partial), "all_failed": bool(all_failed),
        "files": entries,
    }
    return report


def write_report(report: dict[str, Any], out: str | Path | None) -> None:
    from .filename_safety import ensure_utf8_stdio

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    else:
        ensure_utf8_stdio()
        print(text)
