# --- 2.5 weekend self-check round 4 (2026-12-27 morning) --------------------------
# Found while running the owner checklist with odd inputs:
#   * view3d GIF export crashed (E_INTERNAL 5, OverflowError: int too big to
#     convert) when consecutive rendered frames were identical (e.g. an
#     all-transparent sprite) and the clamped per-frame delay was large: PIL
#     merges identical frames and sums their delays past 16-bit centiseconds.

import io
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


def test_view3d_gif_identical_frames_merge_does_not_overflow(tmp_path, capsys):
    """An all-transparent sprite renders identical frames; PIL merges them and
    sums the clamped 65.535 s delay → OverflowError (E_INTERNAL 5)."""
    src = tmp_path / "trans.png"
    Image.fromarray(np.zeros((16, 16, 4), dtype=np.uint8), "RGBA").save(src)
    out = tmp_path / "v.gif"
    for frames in (2, 24):
        rc, j = _run_json(["view3d", str(src), "--format", "gif", "--fps", "0.0001",
                           "--frames", str(frames), "-o", str(out), "--json"], capsys)
        assert rc == 0 and j["exit_code"] == 0, j
        im = Image.open(out)
        assert im.n_frames >= 1 and 10 <= im.info["duration"] <= 655350, im.info


def test_view3d_gif_identical_frames_keep_normal_delay(tmp_path):
    """Normal fps with merged identical frames keeps the requested total."""
    from gridlock.view3d import render_gif

    idx = np.zeros((8, 8), dtype=np.uint8)
    data = render_gif(idx, [], frames=24, size=32, fps=12)
    im = Image.open(io.BytesIO(data))
    assert im.n_frames == 1 and im.info["duration"] == 24 * 80, im.info


def test_view3d_api_gif_identical_frames_not_500(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    src = tmp_path / "trans.png"
    Image.fromarray(np.zeros((16, 16, 4), dtype=np.uint8), "RGBA").save(src)
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, ROOT / "gridlock" / "server" / "static")
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787", raise_server_exceptions=False)
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "v3d4"}, headers=h)
    up = c.post("/api/projects/v3d4/image", content=src.read_bytes(),
                headers={**h, "content-type": "image/png"})
    assert up.status_code == 200, up.text
    rev = c.get("/api/projects/v3d4", headers=h).json()["revision"]
    r = c.post("/api/projects/v3d4/frames/0/view3d/export"
               "?format=gif&fps=0.0001&frames=2&size=16",
               headers={**h, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.content[:4] == b"GIF8", (r.status_code, r.text[:200])
