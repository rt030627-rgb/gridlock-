

# --- 2.5 weekend self-check round 2 (2026-12-26): non-finite / range inputs ---------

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


def _tile(path: Path, seamless: bool) -> Path:
    arr = np.zeros((4, 4, 4), dtype=np.uint8)
    arr[:, :, 3] = 255
    arr[:, :, :3] = (40, 120, 200)
    if not seamless:
        arr[:, 0, :3] = (250, 10, 10)
        arr[0, :, :3] = (250, 10, 10)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)
    return path

def test_seam_tol_must_be_finite(tmp_path, capsys):
    p = _tile(tmp_path / "t.png", True)
    for bad in ("nan", "inf"):
        rc, j = _run_json(["seam", str(p), "--tol", bad, "--json"], capsys)
        assert rc == 2, (bad, rc)
        assert j["error"]["code"] == "E_BAD_TOL", bad
    # "-inf" is read as an option by argparse (E_USAGE, exit 2) — still an input error
    rc, j = _run_json(["seam", str(p), "--tol=-inf", "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_TOL"


def test_sheet_pitch_bad_value_is_exit_2_not_internal(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    out = tmp_path / "s.zip"
    for bad in ("100", "1e6"):
        rc, j = _run_json(["sheet", str(src), "-o", str(out), "--pitch", bad, "--json"], capsys)
        assert rc == 2, (bad, rc)
        assert j["error"]["code"] == "E_BAD_GRID_OVERRIDE", bad
    assert not out.exists()


def test_view3d_cli_rejects_non_finite_angles_and_oversize(tmp_path, capsys):
    from PIL import Image as _Im

    img = np.zeros((10, 10, 4), dtype=np.uint8)
    img[..., :3] = (200, 40, 40)
    img[..., 3] = 255
    src = tmp_path / "s.png"
    _Im.fromarray(img).save(src)
    out = tmp_path / "x.png"
    for argv, code in ((["--yaw", "nan"], "E_BAD_ANGLE"), (["--pitch", "inf"], "E_BAD_ANGLE"),
                       (["--yaw", "1e308"], None), (["--size", "1025"], "E_BAD_SIZE"),
                       (["--format", "gif", "--fps", "nan"], "E_BAD_FPS"),
                       (["--format", "gif", "--fps", "inf"], "E_BAD_FPS")):
        rc, j = _run_json(["view3d", str(src), "-o", str(out), *argv, "--json"], capsys)
        if code is None:
            assert rc == 0, (argv, rc)
            continue
        assert rc == 2, (argv, rc)
        assert j["error"]["code"] == code, (argv, j["error"])


def test_view3d_gif_fps_extremes_clamp_instead_of_crashing():
    import io
    from PIL import Image
    from gridlock.view3d import render_gif

    rng = np.random.default_rng(1)
    idx = rng.integers(1, 4, size=(8, 8)).astype(np.uint8)
    pal = ["#ffffff", "#ff0000", "#00ff00"]
    for fps, expect in ((1e308, 10), (0.0001, 655350)):
        data = render_gif(idx, pal, frames=2, size=32, fps=fps)
        im = Image.open(io.BytesIO(data))
        assert im.n_frames == 2 and im.info["duration"] == expect, (fps, im.info.get("duration"))


def test_view3d_api_bad_values_are_clean_error_codes(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    rng = np.random.default_rng(5)
    img = np.zeros((12, 12, 4), dtype=np.uint8)
    img[..., :3] = rng.integers(0, 255, (12, 12, 3))
    img[..., 3] = 255
    src = tmp_path / "s.png"
    Image.fromarray(img).save(src)
    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "v3d2"}, headers=h)
    c.post("/api/projects/v3d2/image", content=src.read_bytes(),
           headers={**h, "content-type": "image/png"})
    for q, code in (("shape=cube&yaw=nan", "E_BAD_ANGLE"), ("shape=cube&size=1025", "E_BAD_SIZE"),
                    ("shape=cube&size=4", "E_BAD_SIZE"), ("shape=sphere", "E_BAD_SHAPE")):
        r = c.get(f"/api/projects/v3d2/frames/0/view3d?{q}", headers=h)
        assert r.status_code == 400, (q, r.status_code)
        assert r.json()["error_code"] == code, (q, r.json())
    rev = c.get("/api/projects/v3d2", headers=h).json()["revision"]
    r = c.post("/api/projects/v3d2/frames/0/view3d/export?format=gif&fps=nan&size=32&frames=2",
               headers={**h, "if-match": f'"{rev}"'})
    assert r.status_code == 400 and r.json()["error_code"] == "E_BAD_FPS", r.text
