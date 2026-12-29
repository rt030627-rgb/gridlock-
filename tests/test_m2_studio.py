"""A-17 studio tests: upload -> Stage A -> candidates -> preview -> export -> app."""

from __future__ import annotations

import io
import struct
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.server.app import create_app, deliver_app_window  # noqa: E402
from gridlock.server.security import Security  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "gridlock" / "server" / "static"
ORIGIN = {"origin": "http://127.0.0.1:8787"}


@pytest.fixture()
def client(tmp_path):
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    return c


def _login(c):
    r = c.post("/api/session/exchange", json={"token": c.sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    return r


def _make_png(scale: int = 4, cols: int = 8, rows: int = 6) -> bytes:
    """A synthetic 2-colour pixel grid upscaled by nearest."""
    from PIL import Image

    im = Image.new("RGB", (cols * scale, rows * scale), (255, 255, 255))
    px = im.load()
    for y in range(rows * scale):
        for x in range(cols * scale):
            cx, cy = x // scale, y // scale
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                px[x, y] = (230, 140, 20) if (cx + cy) % 2 == 0 else (20, 20, 24)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _upload(c, pid="cat", png=None):
    _login(c)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    data = png or _make_png()
    r = c.post(f"/api/projects/{pid}/image", content=data,
               headers={**ORIGIN, "content-type": "image/png"})
    return r


def _png_chunks(data: bytes):
    pos = 8
    out = {}
    while pos + 8 <= len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        out[ctype] = data[pos + 8:pos + 8 + ln]
        if ctype == b"IHDR":
            out["ihdr"] = struct.unpack(">IIBBBBB", data[pos + 8:pos + 8 + 13])
        if ctype == b"IEND":
            break
        pos += 12 + ln
    return out


# --- upload -------------------------------------------------------------------

def test_upload_multipart_and_candidates(client):
    _login(client)
    client.post("/api/projects", json={"id": "cat"}, headers=ORIGIN)
    png = _make_png()
    r = client.post("/api/projects/cat/image",
                    files={"file": ("cat.png", png, "image/png")}, headers=ORIGIN)
    assert r.status_code == 200
    j = r.json()
    assert j["size"] == [8, 6]
    assert j["grid"]["pitch_x"] == pytest.approx(4.0, abs=0.3)
    assert j["palette_size"] >= 2
    assert len(j["candidates"]) >= 1 and len(j["candidates"]) <= 3
    # v2.5 round 12: only the first rendered candidate carries a thumbnail; the
    # rest are "click to compute" placeholders (pending, no thumb).
    assert j["candidates"][0]["thumb_b64"]
    assert all(not c.get("failed") for c in j["candidates"])
    assert all(c.get("pending") is True or c["thumb_b64"] for c in j["candidates"])
    assert j["image"]["w"] == 32 and j["image"]["h"] == 24
    # source image is served back
    s = client.get("/api/projects/cat/source")
    assert s.status_code == 200 and s.content == png
    # state endpoint
    st = client.get("/api/projects/cat/stage-a")
    assert st.status_code == 200 and st.json()["size"] == [8, 6]


def test_upload_raw_body_and_reject_bad_data(client):
    _login(client)
    client.post("/api/projects", json={"id": "raw"}, headers=ORIGIN)
    r = client.post("/api/projects/raw/image", content=_make_png(),
                    headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    before = client.get("/api/projects/raw/stage-a").json()["size"]
    r2 = client.post("/api/projects/raw/image", content=b"not an image at all",
                     headers={**ORIGIN, "content-type": "image/png"})
    assert r2.status_code == 400
    assert client.get("/api/projects/raw/stage-a").json()["size"] == before


def test_preview_without_image_is_rejected(client):
    # v0.2.5 Step 2: the legacy zero-grid preview was removed -> explicit 400.
    _login(client)
    client.post("/api/projects", json={"id": "demo"}, headers=ORIGIN)
    r = client.post("/api/projects/demo/stage-a/preview", json={"size": 4}, headers=ORIGIN)
    assert r.status_code == 400


def test_get_without_origin_allowed_but_bad_origin_rejected(client):
    _login(client)
    client.post("/api/projects", json={"id": "demo"}, headers=ORIGIN)
    # same-origin browser GET carries no Origin header
    assert client.get("/api/projects/demo").status_code == 200
    # an explicit foreign Origin on GET is still rejected
    assert client.get("/api/projects/demo", headers={"origin": "http://evil.com"}).status_code == 403
    # state-changing request without Origin is rejected
    assert client.post("/api/projects/demo/export", json={},
                       headers={"if-match": '"1"'}).status_code == 403


# --- preview ------------------------------------------------------------------

def test_preview_applies_palette_phase_and_candidate(client):
    r = _upload(client, "cat")
    assert r.status_code == 200
    j = r.json()
    base = client.post("/api/projects/cat/stage-a/preview", json={}, headers=ORIGIN).json()
    assert base["size"] == j["size"]
    # palette size 8
    p8 = client.post("/api/projects/cat/stage-a/preview", json={"palette_size": 8}, headers=ORIGIN).json()
    assert p8["palette_size"] <= 8
    # phase nudge changes the grid phase but keeps the size when cols/rows given
    ph = client.post("/api/projects/cat/stage-a/preview",
                     json={"phase_dx": 0.25, "cols": base["size"][0], "rows": base["size"][1]},
                     headers=ORIGIN).json()
    assert ph["grid"]["phase_x"] != pytest.approx(base["grid"]["phase_x"])
    # candidate switch
    if len(j["candidates"]) > 1:
        c1 = client.post("/api/projects/cat/stage-a/preview", json={"candidate_index": 1},
                         headers=ORIGIN).json()
        assert c1["size"] == [j["candidates"][1]["cols"], j["candidates"][1]["rows"]]
    # orphan threshold is honoured (0 keeps all orphans cleaned -> same or fewer fixes)
    orph = client.post("/api/projects/cat/stage-a/preview",
                       json={"orphan_max_delta_e": 0.0}, headers=ORIGIN)
    assert orph.status_code == 200
    # pixelize mode yields target size
    pz = client.post("/api/projects/cat/stage-a/preview",
                     json={"mode": "pixelize", "target_size": 12}, headers=ORIGIN).json()
    # v0.4.5: Pixelize keeps the source aspect ratio (32x24 source → 12x9)
    assert pz["size"] == [12, 9]


def test_preview_png_b64_is_indexed_with_trns(client):
    _upload(client, "cat")
    j = client.post("/api/projects/cat/stage-a/preview", json={}, headers=ORIGIN).json()
    import base64

    png = base64.b64decode(j["png_b64"])
    ch = _png_chunks(png)
    assert ch["ihdr"][2] == 8 and ch["ihdr"][3] == 3  # bit depth 8, colour type 3
    assert ch[b"tRNS"] == b"\x00"


# --- export -------------------------------------------------------------------

def test_export_png_gpl_aseprite_zip(client):
    _upload(client, "cat")
    h = {**ORIGIN, "if-match": '"1"'}
    r = client.post("/api/projects/cat/export?format=png", headers=h)
    assert r.status_code == 200
    assert 'filename="cat.png"' in r.headers["content-disposition"]
    ch = _png_chunks(r.content)
    assert ch["ihdr"][3] == 3 and ch[b"tRNS"] == b"\x00"
    assert ch[b"PLTE"]

    g = client.post("/api/projects/cat/export?format=gpl", headers=h)
    assert g.status_code == 200 and g.text.startswith("GIMP Palette")
    assert "Name: GridLock cat" in g.text

    a = client.post("/api/projects/cat/export?format=aseprite_json", headers=h)
    assert a.status_code == 200 and a.json()["meta"]["app"] == "GridLock"

    z = client.post("/api/projects/cat/export?format=zip", headers=h)
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert names == ["cat.png", "cat.gpl", "cat.json"]

    # legacy JSON shape still works with no format
    plain = client.post("/api/projects/cat/export", json={}, headers=h)
    assert plain.status_code == 200 and plain.json()["exported"] is True

    # unknown format
    bad = client.post("/api/projects/cat/export?format=bmp", headers=h)
    assert bad.status_code == 400


def test_export_uses_edited_palette(client):
    _upload(client, "cat")
    # read current palette via stage-a
    st = client.get("/api/projects/cat/stage-a").json()
    pal = list(st["palette_hex"])
    pal[0] = "#123456"
    p = client.patch("/api/projects/cat/palette", json={"palette_hex": pal},
                     headers={**ORIGIN, "if-match": '"1"'})
    assert p.status_code == 200
    r = client.post("/api/projects/cat/export?format=png", headers={**ORIGIN, "if-match": '"2"'})
    assert r.status_code == 200
    plte = _png_chunks(r.content)[b"PLTE"]
    # index 0 is transparent black; index 1 is our edited colour
    assert tuple(plte[3:6]) == (0x12, 0x34, 0x56)
    g = client.post("/api/projects/cat/export?format=gpl", headers={**ORIGIN, "if-match": '"2"'})
    assert "#123456" in g.text


def test_export_without_upload_is_400(client):
    _login(client)
    client.post("/api/projects", json={"id": "empty"}, headers=ORIGIN)
    r = client.post("/api/projects/empty/export?format=png", headers={**ORIGIN, "if-match": '"1"'})
    assert r.status_code == 400


# --- app mode -----------------------------------------------------------------

def test_app_window_fallbacks(monkeypatch):
    import gridlock.server.app as appmod

    # 1) no pywebview, no chrome -> default browser
    monkeypatch.setenv("GRIDLOCK_NO_PYWEBVIEW", "1")
    monkeypatch.setattr(appmod, "_find_app_browser", lambda: None)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda u: opened.append(u))
    assert deliver_app_window("http://127.0.0.1:1/#token=t") == "browser"
    assert opened == ["http://127.0.0.1:1/#token=t"]

    # 2) chrome --app path
    monkeypatch.setattr(appmod, "_find_app_browser", lambda: "/usr/bin/chrome")
    spawned = []

    class P:
        def __init__(self, cmd, **kw):
            spawned.append(cmd)

    monkeypatch.setattr("subprocess.Popen", P)
    assert deliver_app_window("http://127.0.0.1:1/#token=t") == "chrome-app"
    assert spawned and spawned[0][1].startswith("--app=")

    # 3) no_window -> none
    assert deliver_app_window("http://x", no_window=True) == "none"


def test_serve_opens_url_with_token_fragment(monkeypatch):
    """A-17: the old webbrowser.open(url.split('#')[0]) dropped the token."""
    import gridlock.server.app as appmod

    calls = {}

    class FakeServer:
        def __init__(self, config):
            self.started = True
            self.should_exit = False

        def run(self, **kwargs):
            calls["ran"] = True
            calls["sockets"] = kwargs.get("sockets")

    class FakeConfig:
        def __init__(self, *a, **kw):
            pass

    monkeypatch.setattr("uvicorn.Config", FakeConfig)
    monkeypatch.setattr("uvicorn.Server", FakeServer)
    monkeypatch.setattr("webbrowser.open", lambda u: calls.setdefault("url", u))
    rc = appmod.serve(port=45999, no_browser=False, project_dir="/tmp/gl_test_app_proj")
    assert rc == 0
    assert "#token=" in calls["url"]


def test_cli_app_subcommand_registered():
    from gridlock.cli import build_parser

    p = build_parser()
    args = p.parse_args(["app", "--port", "0"])
    assert args.func.__name__ == "cmd_app"
    args2 = p.parse_args(["serve", "--app"])
    assert args2.app is True
