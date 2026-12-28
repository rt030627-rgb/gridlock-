# --- 2.5 weekend self-check round 7 (2026-12-28 evening, last round) ------------
# Found while probing boundary values of --palette-size (the option the lint's
# palette_overflow limit is built on):
#   * --palette-size 0 / negative crashed deep in A3 ("index 0 is out of bounds
#     for axis 0 with size 0") and >255 crashed in the indexed PNG writer
#     ("palette too large for 8-bit indexed PNG") — both E_INTERNAL exit 5.
#   * Now rejected up front in run_stage_a as E_BAD_PALETTE_SIZE (exit 2), so
#     snap / pixelize / sheet / view3d / batch and the Studio upload API all
#     report a clean input error.  Valid range: 1..255 (index 0 = transparent).

import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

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


def test_cli_palette_size_out_of_range_is_input_error(tmp_path, capsys):
    src = _sprite(tmp_path / "s.png")
    cases = [
        ["snap", str(src), "-o", str(tmp_path / "n.png"), "--palette-size", "0"],
        ["snap", str(src), "-o", str(tmp_path / "n.png"), "--palette-size", "256"],
        ["pixelize", str(src), "--size", "16", "-o", str(tmp_path / "p.png"),
         "--palette-size", "-3"],
        ["sheet", str(src), "-o", str(tmp_path / "s.zip"), "--palette-size", "0"],
        ["view3d", str(src), "-o", str(tmp_path / "v.png"), "--palette-size", "0"],
    ]
    for argv in cases:
        rc, j = _run_json(argv + ["--json"], capsys)
        assert rc == 2, (argv[0], rc, j)
        assert j["error"]["code"] == "E_BAD_PALETTE_SIZE", (argv[0], j)


def test_run_stage_a_rejects_palette_size_out_of_range(tmp_path):
    from gridlock.pipeline import run_stage_a
    from gridlock.preprocess import InputError

    src = _sprite(tmp_path / "s.png")
    rgba = np.asarray(Image.open(src).convert("RGBA")).copy()
    for bad in (0, -1, 256, 1000):
        with pytest.raises(InputError) as ei:
            run_stage_a(rgba, palette_size=bad)
        assert ei.value.code == "E_BAD_PALETTE_SIZE", bad
    # boundaries that are valid still run
    for ok in (1, 255):
        res = run_stage_a(rgba, palette_size=ok)
        assert 1 <= len(res.palette.hexes) <= ok


def test_studio_upload_palette_size_zero_is_400(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    src = _sprite(tmp_path / "s.png")
    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "psz"}, headers=h)
    # Snap normalises palette_size to the UI's 8/16/32 (anything else → auto),
    # but Pixelize passes it through, so an out-of-range value is a clean 400.
    r = c.post("/api/projects/psz/image?mode=pixelize&palette_size=0",
               content=src.read_bytes(),
               headers={**h, "content-type": "image/png"})
    assert r.status_code == 400, r.text
    assert r.json()["error_code"] == "E_BAD_PALETTE_SIZE", r.text
