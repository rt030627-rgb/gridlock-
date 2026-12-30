"""v0.6.6 automation A2 — machine-readable CLI output, reason-specific exit codes,
mixel-exception record, and the stabilisation leftovers.

1. ``--json`` on every subcommand (snap / pixelize / batch / sheet / bench):
   one JSON object with ok, command, exit_code, input, outputs, pitch,
   palette_count, warnings, mixel_warning (and ``error`` on failure).
2. Reason-specific exit codes: 0 ok · 2 bad input/options · 3 ambiguous grid ·
   6 input not found · 7 conversion failed · 8 output write failed · 5 internal.
3. mixel exception is recorded (``reason``/``error`` + ``mixel_warning_failed``
   warning) instead of silently reporting warn=False.
4. The tautology tests (``or True``) are gone; README captions say 17 palette
   entries (16 colours + transparent index).
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _cell_png(path: Path, cols: int = 8, rows: int = 6, cell: int = 4) -> Path:
    """An opaque sprite: a checker of two colours inside a 1-cell transparent margin."""
    arr = np.zeros((rows * cell, cols * cell, 4), dtype=np.uint8)
    for r in range(1, rows - 1):
        for c in range(1, cols - 1):
            arr[r * cell:(r + 1) * cell, c * cell:(c + 1) * cell, 3] = 255
            arr[r * cell:(r + 1) * cell, c * cell:(c + 1) * cell, :3] = (
                (200, 40, 30) if (r + c) % 2 == 0 else (40, 30, 120))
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


# --- 1) --json on every command --------------------------------------------

def test_json_snap_success_payload(tmp_path, capsys):
    src = _cell_png(tmp_path / "in.png")
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6", "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["command"] == "snap" and j["exit_code"] == 0
    assert j["input"] == str(src) and j["output"] == str(out)
    assert j["outputs"] == [str(out)]
    assert j["pitch"] == {"x": 4.0, "y": 4.0}
    assert j["palette_count"] == 2
    assert j["width"] == 8 and j["height"] == 6
    assert isinstance(j["warnings"], list) and "manual_grid" in j["warnings"]
    assert j["mixel_warning"]["warn"] is False
    assert out.exists()


def test_json_pixelize_payload(tmp_path, capsys):
    src = _cell_png(tmp_path / "in.png")
    out = tmp_path / "pz.png"
    rc, j = _run_json(["pixelize", str(src), "--size", "8", "-o", str(out), "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["command"] == "pixelize" and j["target_size"] == 8
    assert j["outputs"] == [str(out)]
    assert j["pitch"]["x"] == pytest.approx(4.0)
    assert j["palette_count"] == 2
    assert j["mixel_warning"].get("suppressed") is True
    assert out.exists()


def test_json_batch_payload(tmp_path, capsys):
    src = tmp_path / "in"
    _cell_png(src / "a.png")
    _cell_png(src / "b.png")
    out = tmp_path / "out"
    rc, j = _run_json(["batch", str(src), "-o", str(out), "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["command"] == "batch"
    assert j["counts"]["ok"] == 2 and j["counts"]["failed"] == 0
    assert j["outputs"] == [str(out)]


def test_json_batch_failure_sets_exit_3(tmp_path, capsys):
    src = tmp_path / "in"
    src.mkdir(parents=True)
    (src / "bad.png").write_bytes(b"not an image")
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"), "--json"], capsys)
    assert rc == 3 and j["exit_code"] == 3 and j["ok"] is False
    assert j["counts"]["failed"] == 1


def test_json_sheet_payload(tmp_path, capsys):
    src = tmp_path / "src"
    _cell_png(src / "a.png")
    _cell_png(src / "b.png")
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["command"] == "sheet" and j["frames"] == 2
    assert j["atlas_palette_mode"] == "shared" and j["lock_grid"] is False
    assert j["outputs"] == [str(out)]
    assert len(j["frames_detail"]) == 2
    fd = j["frames_detail"][0]
    assert {"filename", "width", "height", "pitch", "palette_count",
            "warnings", "mixel_warning"} <= set(fd)
    assert fd["palette_count"] == 2
    assert zipfile.ZipFile(out).namelist()


def test_json_sheet_unknown_input_is_exit_6(tmp_path, capsys):
    rc, j = _run_json(["sheet", str(tmp_path / "nope.png"), "-o", str(tmp_path / "x.zip"),
                       "--json"], capsys)
    assert rc == 6 and j["exit_code"] == 6
    assert j["error"]["code"] == "E_INPUT_NOT_FOUND"


def test_json_bench_payload(tmp_path, capsys):
    out = tmp_path / "bench.json"
    rc, j = _run_json(["bench", "--split", "calibration", "--corruption", "clean_nearest",
                       "--scale", "4", "--out", str(out), "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["command"] == "bench"
    assert j["n"] == j["summary"]["overall"]["n"] > 0
    assert j["outputs"] == [str(out)]


# --- 2) reason-specific exit codes ------------------------------------------

def test_exit_codes_constants_are_distinct():
    from gridlock import cli

    codes = [cli.EXIT_OK, cli.EXIT_INPUT, cli.EXIT_GRID, cli.EXIT_GATE,
             cli.EXIT_INTERNAL, cli.EXIT_NOT_FOUND, cli.EXIT_CONVERT, cli.EXIT_OUTPUT]
    assert len(set(codes)) == len(codes)
    assert (cli.EXIT_OK, cli.EXIT_INPUT, cli.EXIT_GRID, cli.EXIT_NOT_FOUND,
            cli.EXIT_CONVERT, cli.EXIT_OUTPUT) == (0, 2, 3, 6, 7, 8)


def test_missing_input_file_is_exit_6(tmp_path, capsys):
    for cmd in (["snap"], ["pixelize"]):
        rc, j = _run_json([*cmd, str(tmp_path / "missing.png"), "--json"], capsys)
        assert rc == 6 and j["error"]["code"] == "E_INPUT_NOT_FOUND"
        assert j["exit_code"] == 6


def test_missing_batch_folder_is_exit_6(tmp_path, capsys):
    rc, j = _run_json(["batch", str(tmp_path / "nope"), "-o", str(tmp_path / "o"),
                       "--json"], capsys)
    assert rc == 6 and j["error"]["code"] == "E_INPUT_NOT_FOUND"


def test_unreadable_input_is_exit_2(tmp_path, capsys):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    rc, j = _run_json(["snap", str(bad), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_INPUT_FORMAT"


def test_bad_option_is_exit_2_with_json(tmp_path, capsys):
    src = _cell_png(tmp_path / "in.png")
    rc, j = _run_json(["snap", str(src), "--pitch", "0.5", "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_GRID_OVERRIDE"
    rc, j = _run_json(["sheet", str(src), "-o", str(tmp_path / "x.zip"),
                       "--scale", "3", "--json"], capsys)
    assert rc == 2


def test_output_write_failure_is_exit_8(tmp_path, capsys):
    src = _cell_png(tmp_path / "in.png")
    # a directory where the PNG should be written → OSError on write
    out = tmp_path / "outdir"
    out.mkdir()
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6", "--json"], capsys)
    assert rc == 8 and j["exit_code"] == 8 and j["error"]["code"] == "E_OUTPUT_WRITE"


def test_snap_budget_exceeded_is_exit_7(tmp_path, capsys, monkeypatch):
    """A BudgetExceeded from the A1 search is a conversion failure (7), not input (2)."""
    import gridlock.pipeline as pl
    from gridlock.cancel import BudgetExceeded

    src = _cell_png(tmp_path / "in.png")

    def boom(*a, **k):
        raise BudgetExceeded("snap_a1_budget_exceeded")

    monkeypatch.setattr(pl, "run_stage_a", boom)
    rc, j = _run_json(["snap", str(src), "-o", str(tmp_path / "o.png"), "--json"], capsys)
    assert rc == 7 and j["error"]["code"] == "E_SNAP_BUDGET"


def test_usage_error_with_json_still_prints_json(capsys):
    from gridlock.cli import main

    rc = main(["snap", "--json"])
    assert rc == 2
    out = capsys.readouterr()
    lines = [ln for ln in out.out.splitlines() if ln.strip().startswith("{")]
    assert lines and json.loads(lines[-1])["error"]["code"] == "E_USAGE"


# --- 3) mixel exception is recorded -----------------------------------------

def test_mixel_exception_is_recorded_not_silent(tmp_path, monkeypatch):
    import gridlock.pipeline as pl

    src = _cell_png(tmp_path / "in.png")
    arr = np.asarray(Image.open(src).convert("RGBA")).copy()

    def boom(*a, **k):
        raise RuntimeError("mixel exploded")

    monkeypatch.setattr(pl, "mixel_warning", boom)
    res = pl.run_stage_a(arr, mode="snap", manual_grid=(8, 6))
    mw = res.report.mixel_warning
    assert mw["warn"] is False
    assert mw["error"] is True
    assert "mixel exploded" in mw["reason"]
    assert "mixel_warning_failed" in res.report.warnings
    # the diagnostic still never fails the run
    assert res.idx.shape == (6, 8)


def test_mixel_exception_visible_in_cli_json(tmp_path, monkeypatch, capsys):
    import gridlock.pipeline as pl

    src = _cell_png(tmp_path / "in.png")

    def boom(*a, **k):
        raise ValueError("boom")

    monkeypatch.setattr(pl, "mixel_warning", boom)
    rc, j = _run_json(["snap", str(src), "-o", str(tmp_path / "o.png"),
                       "--grid", "8x6", "--json"], capsys)
    assert rc == 0
    assert j["mixel_warning"]["error"] is True
    assert "mixel_warning_failed" in j["warnings"]


# --- 4) stabilisation leftovers ---------------------------------------------

def test_no_tautology_assertions_left_in_tests():
    needle = " or " + "True"
    for p in sorted((ROOT / "tests").glob("*.py")):
        assert needle not in p.read_text(encoding="utf-8"), p.name


def test_readme_captions_state_the_palette_count_honestly():
    """The 0.7.6 Snap hero screenshot shows 449×253 at pitch 3.00, 16 colours, 72% transparent."""
    for name in ("README.md", "README.ko.md", "README.ja.md", "README.zh-CN.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        line = [ln for ln in text.splitlines() if "01-snap-candidates.png" in ln][0]
        cap = text.splitlines()[text.splitlines().index(line) + 2]
        assert "449×253" in cap, name
        assert "16" in cap, name          # 16 colours in the INFO panel
        assert "72%" in cap, name         # transparent share in the INFO panel
        assert "4,199" in cap, name       # Time in the INFO panel
