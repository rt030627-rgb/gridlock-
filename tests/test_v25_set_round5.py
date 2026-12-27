# --- 2.5 weekend self-check round 5 (2026-12-27 evening) --------------------------
# Found while re-running the owner checklist with odd inputs:
#   * seam: at tol=0 two transparent edge pixels with different (invisible) RGB
#     values were reported as a seam, and with tol>0 an opaque pixel next to a
#     transparent one passed when their RGB happened to be close.
#   * CLI seam / view3d / sheet / pixelize: an unreadable or non-image file was
#     E_INTERNAL (exit 5) instead of E_INPUT_FORMAT (exit 2, as snap does).
#   * quality_lint omitted the palette_overflow check unless --palette-size was
#     passed explicitly, so the checklist's 7 checks were only 6 by default.

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0) -> Path:
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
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


def test_seam_both_transparent_matches_regardless_of_hidden_rgb():
    from gridlock.seam import check_tile_seam

    arr = np.zeros((4, 4, 4), dtype=np.uint8)
    arr[:, 0] = (255, 255, 255, 0)   # transparent, stray white RGB
    arr[:, -1] = (0, 0, 0, 0)        # transparent, black RGB
    rep = check_tile_seam(arr, tol=0.0)
    assert rep["seamless"] is True
    assert rep["left_right"]["mismatch"] == 0


def test_seam_tol_does_not_excuse_alpha_mismatch():
    from gridlock.seam import check_tile_seam

    arr = np.zeros((4, 4, 4), dtype=np.uint8)
    arr[:, 0] = (100, 100, 100, 255)  # opaque
    arr[:, -1] = (100, 100, 100, 0)   # transparent, same RGB
    rep = check_tile_seam(arr, tol=0.5)
    assert rep["left_right"]["mismatch"] == 4
    assert rep["seamless"] is False
    # a colour tolerance still accepts a small colour gap between opaque pixels
    arr[:, -1] = (102, 100, 100, 255)
    rep2 = check_tile_seam(arr, tol=0.5)
    assert rep2["left_right"]["mismatch"] == 0


def test_cli_unreadable_input_is_input_format_exit_2(tmp_path, capsys):
    bad = tmp_path / "not_an_image.txt"
    bad.write_text("hello", encoding="utf-8")
    sprite = _sprite(tmp_path / "s.png")
    cases = [
        ["seam", str(bad), "--json"],
        ["view3d", str(bad), "-o", str(tmp_path / "v.png"), "--json"],
        ["sheet", str(bad), "-o", str(tmp_path / "s.zip"), "--json"],
        ["pixelize", str(bad), "-o", str(tmp_path / "p.png"), "--json"],
        ["snap", str(bad), "-o", str(tmp_path / "n.png"), "--json"],
    ]
    for argv in cases:
        rc, j = _run_json(argv, capsys)
        assert rc == 2, (argv[0], rc, j)
        assert j["error"]["code"] == "E_INPUT_FORMAT", (argv[0], j)
    # a valid sprite still runs
    rc, j = _run_json(["seam", str(sprite), "--json"], capsys)
    assert rc in (0, 4) and j["ok"] in (True, False) and "error" not in j


def test_quality_lint_always_has_seven_checks(tmp_path, capsys):
    from gridlock.pipeline import run_stage_a

    src = _sprite(tmp_path / "l.png")
    rgba = np.asarray(Image.open(src).convert("RGBA")).copy()
    res = run_stage_a(rgba)
    ids = [c["id"] for c in res.report.quality_lint["checks"]]
    assert ids == ["empty_output", "speck_ratio", "checker_ratio", "detail_loss_ratio",
                   "topology_churn_ratio", "edge_touch_ratio", "palette_overflow"]
    over = [c for c in res.report.quality_lint["checks"] if c["id"] == "palette_overflow"][0]
    assert over["pass"] is True and over["threshold"] == 16

    rc, j = _run_json(["snap", str(src), "--json"], capsys)
    assert rc in (0, 3) and len(j["quality_lint"]["checks"]) == 7


def test_quality_lint_palette_limit_follows_palette_file(tmp_path, capsys):
    from gridlock.pipeline import run_stage_a

    src = _sprite(tmp_path / "l.png")
    rgba = np.asarray(Image.open(src).convert("RGBA")).copy()
    lock = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]  # 3 colours > default? no: below 16
    res = run_stage_a(rgba, palette_lock=lock)
    over = [c for c in res.report.quality_lint["checks"] if c["id"] == "palette_overflow"][0]
    assert over["threshold"] == 3 and over["pass"] is True
