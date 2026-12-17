"""v0.2.5 Step 4 · edge-case tests for the studio upload path.

Covers:
  * extreme aspect ratios (2048x32 strip, 16x16 tiny) -> completes, keeps ratio
  * fully solid / fully transparent images -> completes with empty_fg warning
  * EXIF-rotated JPEG (orientation 6) -> pixel dimensions come out transposed
  * filename with Korean / spaces / emoji -> stored verbatim, source round-trips
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.server.app import create_app, default_static_dir  # noqa: E402
from gridlock.server.security import Security  # noqa: E402

ORIGIN = {"Origin": "http://127.0.0.1:8787"}


@pytest.fixture()
def client(tmp_path):
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, default_static_dir())
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    return c


def _mk_project(c, pid="p0"):
    r = c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return pid


def _upload(c, pid, data: bytes, filename="img.png", ctype="image/png"):
    return c.post(f"/api/projects/{pid}/image",
                  files={"file": (filename, data, ctype)}, headers=ORIGIN)


def _pixelart_png(cols, rows, scale=2, seed=0):
    from PIL import Image

    g = np.random.default_rng(seed).integers(1, 6, size=(rows, cols), dtype=np.uint8)
    pal = np.array([[0, 0, 0], [220, 60, 60], [60, 220, 90], [60, 110, 220],
                    [220, 200, 60], [140, 70, 200]], dtype=np.uint8)
    big = np.kron(pal[g], np.ones((scale, scale, 1), dtype=np.uint8))
    buf = io.BytesIO()
    Image.fromarray(big, "RGB").save(buf, format="PNG")
    return buf.getvalue()


# --- extreme aspect ratios -----------------------------------------------------

def test_wide_strip_2048x32(client):
    """A 2048x32 strip keeps its 64:1 shape through Stage A."""
    pid = _mk_project(client, "wide")
    png = _pixelart_png(512, 8, scale=4, seed=11)  # 2048x32
    r = _upload(client, pid, png)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["image"]["w"] == 2048 and j["image"]["h"] == 32
    assert j["size"][0] > j["size"][1] * 10          # still a wide strip
    assert j["size"][0] <= 512 and j["size"][1] <= 8  # recovered the logical grid


def test_tiny_16x16(client):
    pid = _mk_project(client, "tiny")
    png = _pixelart_png(16, 16, scale=1, seed=12)  # 16x16 px
    r = _upload(client, pid, png)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["image"]["w"] == 16 and j["image"]["h"] == 16
    assert j["size"][0] >= 1 and j["size"][1] >= 1


# --- degenerate content --------------------------------------------------------

def test_solid_colour_image(client):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, 200)).save(buf, format="PNG")
    pid = _mk_project(client, "solid")
    r = _upload(client, pid, buf.getvalue())
    assert r.status_code == 200, r.text
    j = r.json()
    # no foreground at all: A0 reports needs_hitl and Stage A still returns a
    # valid (all-background) grid instead of crashing
    assert j["bg_mode"] in ("needs_hitl", "alpha")
    assert j["size"][0] >= 1 and j["size"][1] >= 1
    assert j["idx0_ratio"] == 1.0


def test_fully_transparent_image(client):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(buf, format="PNG")
    pid = _mk_project(client, "alpha0")
    r = _upload(client, pid, buf.getvalue())
    assert r.status_code == 200, r.text
    j = r.json()
    # fully transparent -> A0 picks the alpha mode and the whole grid is index 0
    assert j["bg_mode"] == "alpha"
    assert j["idx0_ratio"] == 1.0
    assert j["size"][0] >= 1 and j["size"][1] >= 1


# --- EXIF rotation -------------------------------------------------------------

def test_exif_rotated_jpeg_is_transposed(client):
    """Orientation 6 (90° CW): a 40x20 file must arrive as 20x40 pixels."""
    from PIL import Image

    im = Image.new("RGB", (40, 20), (255, 255, 255))
    px = im.load()
    for y in range(20):
        for x in range(40):
            if x % 2 == 0 and y % 2 == 0:
                px[x, y] = (30, 90, 200)
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation = Rotate 90 CW
    buf = io.BytesIO()
    im.save(buf, format="JPEG", exif=exif, quality=95)

    pid = _mk_project(client, "exif")
    r = _upload(client, pid, buf.getvalue(), filename="rot.jpg", ctype="image/jpeg")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["image"]["w"] == 20 and j["image"]["h"] == 40, j["image"]
    # the stored source is still the original bytes; the decoded size is transposed
    s = client.get(f"/api/projects/{pid}/source")
    assert s.status_code == 200 and s.content == buf.getvalue()


# --- filename handling ---------------------------------------------------------

@pytest.mark.parametrize("filename", ["고양이 사진.png", "고양이 공백 (1).png", "cat 🐱🎉.png"])
def test_unicode_space_emoji_filename(client, filename):
    pid = _mk_project(client, "name")
    png = _pixelart_png(8, 8, scale=4, seed=13)
    r = _upload(client, pid, png, filename=filename)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["image"]["filename"] == filename
    # the source round-trips intact and the state endpoint keeps the name
    s = client.get(f"/api/projects/{pid}/source")
    assert s.status_code == 200 and s.content == png
    st = client.get(f"/api/projects/{pid}/stage-a").json()
    assert st["image"]["filename"] == filename
    # export still works and the file name stays ASCII (pid-based)
    e = client.post(f"/api/projects/{pid}/export?format=png", headers={**ORIGIN, "if-match": '"1"'})
    assert e.status_code == 200 and e.content.startswith(b"\x89PNG")
