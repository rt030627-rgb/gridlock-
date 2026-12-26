# --- 2.5 weekend self-check round 3 (2026-12-26 evening) --------------------------
# Found while running the owner checklist with odd inputs:
#   * view3d's `except BudgetExceeded` had no import → NameError (E_INTERNAL 5)
#   * (guard) sheet --pitch-lock JSON fields
#   * a fully transparent frame in `sheet` (shared mode) crashed _remap_to
#   * view3d GIF --fps subnormal (1e-320) crashed int(round(inf))
#   * Studio/WebBridge view3d export turned bad numeric query strings into a raw
#     Python message as error_code (and subnormal fps → 500)
#   * view3d --shape/--format invalid values returned E_USAGE instead of the
#     documented E_BAD_SHAPE / E_BAD_VIEW3D_FORMAT

import json
import zipfile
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


def test_view3d_budget_exceeded_is_caught_not_nameerror(tmp_path, monkeypatch, capsys):
    """cmd_view3d must import BudgetExceeded (was NameError → E_INTERNAL 5)."""
    import gridlock.pipeline as pipeline_mod
    from gridlock.cancel import BudgetExceeded

    src = _sprite(tmp_path / "s.png")

    def fake_run(*a, **kw):
        raise BudgetExceeded("dense_grid_budget_exceeded", phase="a3_kmeans",
                             budget_s=20.0, elapsed_s=21.5,
                             grid={"cols": 257, "rows": 257})

    monkeypatch.setattr(pipeline_mod, "run_stage_a", fake_run)
    rc, j = _run_json(["view3d", str(src), "-o", str(tmp_path / "o.png"), "--json"], capsys)
    assert rc == 7, rc
    assert j["error"]["code"] == "E_SNAP_BUDGET"
    assert j["budget"]["reason"] == "dense_grid_budget_exceeded"


def test_sheet_pitch_lock_json_has_pitch_fields(tmp_path, capsys):
    """--pitch-lock sets sheet.json meta and the CLI summary."""
    a = _sprite(tmp_path / "w0.png")
    b = _sprite(tmp_path / "w1.png", seed=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(a), str(b), "-o", str(out), "--pitch-lock", "--json"], capsys)
    assert rc == 0
    assert j["pitch_lock"] is True and j["pitch_source"] == "first_frame"
    assert j["pitch"] and len(j["pitch"]) == 2
    meta = json.loads(zipfile.ZipFile(out).read("sheet.json"))["meta"]
    assert meta["pitch_locked"] is True and meta["pitch_source"] == "first_frame"


def test_sheet_shared_mode_with_transparent_frame_does_not_crash(tmp_path, capsys):
    """A fully transparent frame has palette_hex=[]; _remap_to must skip it."""
    a = _sprite(tmp_path / "w0.png")
    empty = np.zeros((16, 16, 4), dtype=np.uint8)
    tr = tmp_path / "empty.png"
    Image.fromarray(empty, "RGBA").save(tr)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(a), str(tr), "-o", str(out), "--json"], capsys)
    assert rc == 0, j
    assert j["frames"] == 2
    assert zipfile.ZipFile(out).testzip() is None


def test_view3d_gif_subnormal_fps_clamps(tmp_path, capsys):
    """1e-320 made 100/fps = inf and int(round(inf)) → OverflowError."""
    src = _sprite(tmp_path / "s.png")
    out = tmp_path / "v.gif"
    rc, j = _run_json(["view3d", str(src), "--format", "gif", "--fps", "1e-320",
                       "--frames", "2", "-o", str(out), "--json"], capsys)
    assert rc == 0, j
    im = Image.open(out)
    assert im.n_frames == 2 and im.info["duration"] == 655350


def test_view3d_cli_bad_shape_and_format_are_documented_codes(tmp_path, capsys):
    src = _sprite(tmp_path / "s.png")
    out = tmp_path / "o.png"
    rc, j = _run_json(["view3d", str(src), "--shape", "sphere", "-o", str(out), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_SHAPE", j
    rc, j = _run_json(["view3d", str(src), "--format", "xyz", "-o", str(out), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_VIEW3D_FORMAT", j


def test_view3d_api_bad_query_parse_is_clean_error_code(tmp_path):
    """Bad numeric query strings must be E_BAD_REQUEST, not a raw Python message."""
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    img = np.zeros((12, 12, 4), dtype=np.uint8)
    img[..., :3] = (200, 40, 40)
    img[..., 3] = 255
    src = tmp_path / "s.png"
    Image.fromarray(img).save(src)
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, ROOT / "gridlock" / "server" / "static")
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787", raise_server_exceptions=False)
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "v3d3"}, headers=h)
    c.post("/api/projects/v3d3/image", content=src.read_bytes(),
           headers={**h, "content-type": "image/png"})
    rev = c.get("/api/projects/v3d3", headers=h).json()["revision"]
    r = c.post(f"/api/projects/v3d3/frames/0/view3d/export?format=gif&fps=abc&frames=1&size=16",
               headers={**h, "if-match": f'"{rev}"'})
    assert r.status_code == 400 and r.json()["error_code"] == "E_BAD_REQUEST", r.text
    r = c.post(f"/api/projects/v3d3/frames/0/view3d/export?format=gif&fps=1e-320&frames=1&size=16",
               headers={**h, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
