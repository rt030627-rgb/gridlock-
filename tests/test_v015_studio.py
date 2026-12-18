"""A-18 (v0.1.5) studio stabilization tests.

Covers: protection mask save -> Stage A preview, pixelize mode preview/export,
PyInstaller ``sys._MEIPASS`` static resolution, and friendly upload errors.
"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.server.app import create_app, default_static_dir  # noqa: E402
from gridlock.server.security import Security  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "gridlock" / "server" / "static"
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def _make_png(scale: int = 4, cols: int = 10, rows: int = 8) -> bytes:
    from PIL import Image

    im = Image.new("RGB", (cols * scale, rows * scale), (255, 255, 255))
    px = im.load()

    def cell(cx, cy, rgb):
        for y in range(cy * scale, (cy + 1) * scale):
            for x in range(cx * scale, (cx + 1) * scale):
                px[x, y] = rgb

    for cy in range(1, 5):  # 6x4 opaque block
        for cx in range(1, 7):
            cell(cx, cy, (20, 20, 24))
    cell(8, 6, (230, 140, 20))  # isolated 1-cell detail (gets orphan-cleaned)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path):
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    c.root = tmp_path
    return c


def _login(c):
    r = c.post("/api/session/exchange", json={"token": c.sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200


def _setup(c, pid: str = "masktest"):
    _login(c)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    r = c.post(f"/api/projects/{pid}/image", content=_make_png(),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    return r.json()


def _idx(payload) -> np.ndarray:
    rows, cols = payload["size"][1], payload["size"][0]
    return np.frombuffer(base64.b64decode(payload["idx_b64"]), dtype=np.uint8).reshape(rows, cols)


# --- A-18: protection mask -> Stage A preview ---------------------------------


def test_mask_saved_and_applied_to_preview(client):
    j = _setup(client)
    rows, cols = j["size"][1], j["size"][0]
    # without protection the isolated cell at (6, 8) is cleaned away
    before = _idx(j)
    assert before[6, 8] == 0

    # find the isolated cell's ORIGINAL index by running preview on a masked grid:
    # protect (6, 8) -> the cell is kept and driven to the nearest palette colour.
    mask = [0] * (rows * cols)
    mask[6 * cols + 8] = 1
    r = client.put("/api/projects/masktest/frames/0/mask",
                   json={"mask": mask, "w": cols, "h": rows},
                   headers={**ORIGIN, "if-match": f'"{j["revision"]}"'})
    assert r.status_code == 200

    p = client.post("/api/projects/masktest/stage-a/preview",
                    json={"candidate_index": 0}, headers=ORIGIN)
    assert p.status_code == 200
    pj = p.json()
    after = _idx(pj)
    assert after[6, 8] != 0, "protected cell must survive clean_topology"
    assert pj["protected_keys"] == ["6:8"]
    assert pj["params"]["protected_cells"] == 1

    # mask off again -> the cell is cleaned away again
    mask[6 * cols + 8] = 0
    r = client.put("/api/projects/masktest/frames/0/mask",
                   json={"mask": mask, "w": cols, "h": rows},
                   headers={**ORIGIN, "if-match": r.headers["etag"]})
    assert r.status_code == 200
    p2 = client.post("/api/projects/masktest/stage-a/preview",
                     json={"candidate_index": 0}, headers=ORIGIN).json()
    assert _idx(p2)[6, 8] == 0
    assert p2["protected_keys"] == []


def test_new_upload_clears_old_mask(client):
    j = _setup(client, "clear")
    rows, cols = j["size"][1], j["size"][0]
    mask = [0] * (rows * cols)
    mask[0] = 1
    r = client.put("/api/projects/clear/frames/0/mask",
                   json={"mask": mask, "w": cols, "h": rows},
                   headers={**ORIGIN, "if-match": f'"{j["revision"]}"'})
    assert r.status_code == 200
    # new upload -> old mask belongs to the old grid and is dropped
    r2 = client.post("/api/projects/clear/image", content=_make_png(),
                     headers={**ORIGIN, "content-type": "image/png"})
    assert r2.status_code == 200
    assert r2.json()["protected_keys"] == []


# --- A-18: pixelize mode preview & export -------------------------------------


def test_pixelize_preview_and_export(client):
    _setup(client, "pz")
    p = client.post("/api/projects/pz/stage-a/preview",
                    json={"mode": "pixelize", "target_size": 16, "palette_size": 8},
                    headers=ORIGIN)
    assert p.status_code == 200
    pj = p.json()
    # v0.4.5: aspect kept — the 40x32 test source gives 16x13 at target 16
    assert pj["size"] == [16, 13]
    assert pj["params"]["mode"] == "pixelize"
    assert pj["params"]["target_size"] == 16
    assert pj["palette_size"] <= 8

    for fmt in ("png", "gpl", "zip"):
        r = client.post(f"/api/projects/pz/export?format={fmt}",
                        headers={**ORIGIN, "if-match": f'"{pj["revision"]}"'})
        assert r.status_code == 200, fmt
        assert len(r.content) > 0
        assert "attachment" in r.headers["content-disposition"]
    # exported PNG is 16x16 indexed
    r = client.post("/api/projects/pz/export?format=png",
                    headers={**ORIGIN, "if-match": f'"{pj["revision"]}"'})
    from PIL import Image

    im = Image.open(io.BytesIO(r.content))
    # v0.4.5: Pixelize keeps the source aspect ratio (40x32 → 16x13)
    assert im.size == (16, 13)
    assert im.mode == "P"


# --- A-18: PyInstaller _MEIPASS static path ------------------------------------


def test_meipass_static_dir_resolution(tmp_path, monkeypatch):
    # fake a one-file bundle: _MEIPASS/gridlock/server/static/index.html
    bundle = tmp_path / "meipass"
    (bundle / "gridlock" / "server" / "static").mkdir(parents=True)
    (bundle / "gridlock" / "server" / "static" / "index.html").write_text("<html>bundled</html>")
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    assert default_static_dir() == bundle / "gridlock" / "server" / "static"

    # _MEIPASS without the bundle layout falls back to the package static dir
    empty = tmp_path / "empty_meipass"
    empty.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(empty), raising=False)
    assert default_static_dir() == STATIC


def test_meipass_static_served_by_app(tmp_path, monkeypatch):
    bundle = tmp_path / "meipass2"
    static = bundle / "gridlock" / "server" / "static"
    (static / "js").mkdir(parents=True)
    (static / "index.html").write_text("<html>bundled-shell</html>")
    (static / "styles.css").write_text("body{}")
    (static / "js" / "app.js").write_text("// app")
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, default_static_dir())
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    r = c.get("/")
    assert r.status_code == 200 and "bundled-shell" in r.text
    assert c.get("/js/app.js").status_code == 200


# --- A-18: friendly upload error handling --------------------------------------


def test_bad_and_oversize_upload_errors(client):
    _login(client)
    client.post("/api/projects", json={"id": "err"}, headers=ORIGIN)

    # broken image -> 400 + Korean message, state untouched
    r = client.post("/api/projects/err/image", content=b"not an image at all",
                    headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 400
    j = r.json()
    assert j["error_code"] == "E_BAD_REQUEST"
    assert "읽지 못했어요" in j["message"]

    # unsupported format (a valid BMP is not PNG/JPEG/WebP)
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buf, format="BMP")
    r2 = client.post("/api/projects/err/image", content=buf.getvalue(),
                     headers={**ORIGIN, "content-type": "image/bmp"})
    assert r2.status_code == 400
    assert r2.json()["error_code"] == "E_INPUT_FORMAT"
    assert "지원하지 않는" in r2.json()["message"]

    # empty body
    r3 = client.post("/api/projects/err/image", content=b"",
                     headers={**ORIGIN, "content-type": "image/png"})
    assert r3.status_code == 400
    assert r3.json()["error_code"] == "E_BAD_REQUEST"

    # oversize body (413) — send just over the 32 MB limit without real pixels
    from gridlock.preprocess import MAX_FILE_BYTES

    big = b"\x89PNG\r\n\x1a\n" + b"\0" * (MAX_FILE_BYTES + 1 - 8)
    r4 = client.post("/api/projects/err/image", content=big,
                     headers={**ORIGIN, "content-type": "image/png"})
    assert r4.status_code == 413
    j4 = r4.json()
    assert j4["error_code"] == "E_INPUT_TOO_LARGE"
    assert "너무 커요" in j4["message"]

    # still no stage-a state (the bad uploads never created one)
    assert client.get("/api/projects/err/stage-a").status_code == 404
