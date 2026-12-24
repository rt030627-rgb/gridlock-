"""v2.5 set consistency — sprite-set helpers for a whole set.

1. Fixed palette matching: ``--palette-file`` on snap / pixelize / sheet / MCP
   uses only the colours of a .gpl / .hex / .pal palette file.
2. One pitch for the whole set (sheet ``--pitch`` / ``--pitch-lock``).
3. Frame baseline alignment (feet on one ground line).
4. Tile seam check / report.
5. Engine metadata export (Godot ``.tres``, …).
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0,
            pad_bottom: int = 0) -> Path:
    """Opaque two-colour checker inside a 1-cell transparent margin."""
    arr = np.zeros(((rows + pad_bottom) * k, cols * k, 4), dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)
    return path


def _run_json(argv, capsys):
    from gridlock.cli import main

    rc = main(argv)
    out = capsys.readouterr()
    lines = [ln for ln in out.out.splitlines() if ln.strip()]
    assert len(lines) == 1, out.out
    return rc, json.loads(lines[0])


def _gpl(path: Path, colors: list[tuple[int, int, int]]) -> Path:
    lines = ["GIMP Palette", "Name: test", f"Columns: {len(colors)}"]
    lines += [f"{r:3d} {g:3d} {b:3d}\t#{r:02X}{g:02X}{b:02X}" for r, g, b in colors]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _hexfile(path: Path, colors: list[tuple[int, int, int]]) -> Path:
    path.write_text("\n".join(f"{r:02X}{g:02X}{b:02X}" for r, g, b in colors) + "\n",
                    encoding="utf-8")
    return path


def _used_rgb(png_path: Path) -> set[tuple[int, int, int]]:
    img = Image.open(png_path).convert("RGBA")
    arr = np.asarray(img)
    m = arr[:, :, 3] > 0
    return {tuple(int(v) for v in c[:3]) for c in arr[m]}


def _png_palette(png_path: Path) -> list[tuple[int, int, int]]:
    img = Image.open(png_path)
    pal = img.getpalette() or []
    return [tuple(pal[i:i + 3]) for i in range(0, len(pal), 3)]


# --- 1) fixed palette matching ------------------------------------------------

FIXED = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]


def test_snap_palette_file_uses_only_those_colours(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["palette_source"] == "file" and j["palette_file"] == str(pal)
    assert j["palette_count"] == 4
    assert set(j["palette"]) == {"#%02X%02X%02X" % c for c in FIXED}
    assert j["palette"] == ["#FF0000", "#00FF00", "#0000FF", "#FFFF00"]
    used = _used_rgb(out)
    assert used <= set(FIXED) and used


def test_snap_palette_file_hex_lospec(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    pal = _hexfile(tmp_path / "p.hex", [(0, 0, 0), (255, 255, 255)])
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["palette_count"] == 2
    assert _used_rgb(out) <= {(0, 0, 0), (255, 255, 255)}


def test_pixelize_palette_file(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    out = tmp_path / "out.png"
    rc, j = _run_json(["pixelize", str(src), "--size", "8", "-o", str(out),
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["palette_source"] == "file" and j["palette_count"] == 4
    assert _used_rgb(out) <= set(FIXED)


def test_sheet_palette_file_locks_every_frame(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out),
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["palette_source"] == "file" and j["palette_count"] == 4
    zf = zipfile.ZipFile(out)
    js = json.loads(zf.read("sheet.json"))
    assert [h.upper() for h in js["meta"]["palette"]] == [h for h in
                                                          ["#FF0000", "#00FF00", "#0000FF", "#FFFF00"]]
    # every opaque pixel of the sheet is one of the file's colours
    img = Image.open(zf.open("sheet.png")).convert("RGBA")
    arr = np.asarray(img)
    m = arr[:, :, 3] > 0
    assert {tuple(int(v) for v in c[:3]) for c in arr[m]} <= set(FIXED)


def test_palette_file_missing_or_empty_is_exit_2(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(tmp_path / "nope.gpl"), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_PALETTE_FILE"
    empty = tmp_path / "empty.hex"
    empty.write_text("", encoding="utf-8")
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(empty), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_PALETTE_FILE"


def test_mcp_convert_accepts_palette_file(tmp_path):
    from gridlock import mcp_tools

    src = _sprite(tmp_path / "a.png")
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    j = mcp_tools.convert(str(src), str(tmp_path / "o.png"), "snap",
                          grid="8x6", palette_file=str(pal))
    assert j["ok"] is True and j["palette_source"] == "file"
    assert j["palette_count"] == 4


# --- 2) one pitch for the whole set -----------------------------------------

def _sheet_pitches(zip_path: Path):
    zf = zipfile.ZipFile(zip_path)
    js = json.loads(zf.read("sheet.json"))
    return js["meta"], zf


def test_sheet_pitch_explicit_locks_every_frame(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1, pad_bottom=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--pitch", "4",
                       "--json"], capsys)
    assert rc == 0 and j["pitch_lock"] is False
    assert j["pitch"] == [4.0, 4.0] and j["pitch_source"] == "explicit"
    assert all(fd["pitch"] == {"x": 4.0, "y": 4.0} for fd in j["frames_detail"])
    meta, _ = _sheet_pitches(out)
    assert meta["pitch"] == [4.0, 4.0]
    assert meta["pitch_locked"] is True
    assert meta["pitch_source"] == "explicit"


def test_sheet_pitch_lock_uses_first_frame(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--pitch-lock",
                       "--json"], capsys)
    assert rc == 0 and j["pitch_lock"] is True and j["pitch_source"] == "first_frame"
    p0 = j["frames_detail"][0]["pitch"]
    assert all(fd["pitch"] == p0 for fd in j["frames_detail"])


def test_sheet_pitch_and_lock_grid_conflict(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    rc, j = _run_json(["sheet", str(src), "-o", str(tmp_path / "s.zip"),
                       "--lock-grid", "--pitch", "4", "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_SHEET_OPTION"
