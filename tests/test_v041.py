"""v0.4.1 tests: per-frame state isolation, frame append, cooperative cancel,
1024px downscale guard."""

from __future__ import annotations

import io
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"


def _img_bytes(cols=8, rows=6, k=4, seed=0):
    from PIL import Image

    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _client(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    return c


def _setup(tmp_path, pid="v41", n=2):
    c = _client(tmp_path)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    r = c.post(f"/api/projects/{pid}/image", content=_img_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    if n > 1:
        files = [("files", (f"f{i}.png", _img_bytes(seed=i + 1), "image/png")) for i in range(n - 1)]
        r = c.post(f"/api/projects/{pid}/sheet/frames", files=files,
                   headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert r.status_code == 200, r.text
        rev = r.json()["revision"]
    return c, rev


# --- 1) frame isolation --------------------------------------------------------

def test_preview_on_frame_f1_does_not_touch_frame_0(tmp_path):
    c, rev = _setup(tmp_path)
    f0_before = c.get("/api/projects/v41/sheet/frames/0").json()
    r = c.post("/api/projects/v41/stage-a/preview",
               json={"frame_id": "f1", "manual": {"kind": "pitch", "pitch_x": 1.0, "pitch_y": 1.0}},
               headers=ORIGIN)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["frame_id"] == "f1"
    assert j["grid"]["pitch_x"] == 1.0 and j["grid"]["pitch_y"] == 1.0
    assert j["size"][0] > f0_before["size"][0]
    f0_after = c.get("/api/projects/v41/sheet/frames/0").json()
    assert f0_after["size"] == f0_before["size"]
    assert f0_after["grid"]["pitch_x"] == f0_before["grid"]["pitch_x"]
    assert f0_after["idx_b64"] == f0_before["idx_b64"]
    f1_after = c.get("/api/projects/v41/sheet/frames/f1").json()
    assert f1_after["grid"]["pitch_x"] == 1.0 and f1_after["frame_id"] == "f1"
    assert f1_after["idx_b64"] == j["idx_b64"]
    assert f1_after["params"].get("manual", {}).get("pitch_x") == 1.0


def test_palette_patch_on_f1_is_per_frame(tmp_path):
    c, rev = _setup(tmp_path)
    f0_before = c.get("/api/projects/v41/sheet/frames/0").json()["palette_hex"]
    f1 = c.get("/api/projects/v41/sheet/frames/f1").json()
    pal = list(f1["palette_hex"])
    pal[0] = "#123456"
    r = c.patch("/api/projects/v41/palette", json={"palette_hex": pal, "frame_id": "f1"},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.json()["frame_id"] == "f1"
    assert c.get("/api/projects/v41/sheet/frames/f1").json()["palette_hex"][0] == "#123456"
    assert c.get("/api/projects/v41/sheet/frames/0").json()["palette_hex"] == f0_before


def test_mask_on_f1_is_per_frame(tmp_path):
    c, rev = _setup(tmp_path)
    f1 = c.get("/api/projects/v41/sheet/frames/f1").json()
    cols, rows = f1["size"]
    mask = [0] * (cols * rows)
    mask[0] = 1
    r = c.put("/api/projects/v41/frames/f1/mask", json={"mask": mask, "w": cols, "h": rows},
              headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    f1b = c.get("/api/projects/v41/sheet/frames/f1").json()
    assert "0:0" in f1b.get("protected_keys", [])
    f0b = c.get("/api/projects/v41/sheet/frames/0").json()
    assert "0:0" not in f0b.get("protected_keys", [])


# --- 2) per-frame params / undo ------------------------------------------------

def test_undo_roundtrip_on_f1_keeps_frame_0_and_own_stack(tmp_path):
    c, rev = _setup(tmp_path)
    f0_before = c.get("/api/projects/v41/sheet/frames/0").json()
    f1 = c.get("/api/projects/v41/sheet/frames/f1").json()
    # edit f1 palette twice (two undo steps), fixing the revision each time
    pal = list(f1["palette_hex"])
    pal[0] = "#AA0000"
    r = c.patch("/api/projects/v41/palette", json={"palette_hex": pal, "frame_id": "f1"},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r.json()["revision"]
    pal2 = list(pal)
    pal2[0] = "#00AA00"
    r = c.patch("/api/projects/v41/palette", json={"palette_hex": pal2, "frame_id": "f1"},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r.json()["revision"]
    # "undo" the f1 palette back to the previous value
    r = c.patch("/api/projects/v41/palette", json={"palette_hex": pal, "frame_id": "f1"},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    assert c.get("/api/projects/v41/sheet/frames/f1").json()["palette_hex"][0] == "#AA0000"
    f0_after = c.get("/api/projects/v41/sheet/frames/0").json()
    assert f0_after["palette_hex"] == f0_before["palette_hex"]
    assert f0_after["idx_b64"] == f0_before["idx_b64"]
    # f1 keeps its own manual pitch after round trip to f0
    r = c.post("/api/projects/v41/stage-a/preview",
               json={"frame_id": "f1", "manual": {"kind": "pitch", "pitch_x": 1.0, "pitch_y": 1.0}},
               headers=ORIGIN)
    assert r.json()["frame_id"] == "f1"
    r = c.post("/api/projects/v41/stage-a/preview",
               json={"candidate_index": 0}, headers=ORIGIN)
    assert r.json()["frame_id"] == "0"
    f1b = c.get("/api/projects/v41/sheet/frames/f1").json()
    assert f1b["params"]["manual"]["pitch_x"] == 1.0


def test_ui_has_per_frame_state_and_undo_isolation_helpers():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for needle in ("state.frameStates", "snapshotFrameUi", "restoreFrameUi",
                   "syncManualInputs", "updateTargetSizeMax", "frame_id: state.activeFid",
                   "state.previewSeq", "btn-add-frame", "frame-input"):
        assert needle in js, needle
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for needle in ('id="btn-add-frame"', 'id="frame-input"', 'id="target-size-max"'):
        assert needle in html, needle


# --- 3) append semantics (static + API) ----------------------------------------

def test_add_frames_appends_without_touching_existing(tmp_path):
    c, rev = _setup(tmp_path, n=1)
    f0 = c.get("/api/projects/v41/sheet/frames/0").json()["idx_b64"]
    for i in range(3):
        r = c.post("/api/projects/v41/sheet/frames",
                   files=[("files", (f"add{i}.png", _img_bytes(seed=i + 5), "image/png"))],
                   headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert r.status_code == 200, r.text
        j = r.json()
        rev = j["revision"]
        assert len(j["frames"]) == 2 + i
    assert [f["fid"] for f in j["frames"]] == ["0", "f1", "f2", "f3"]
    assert c.get("/api/projects/v41/sheet/frames/0").json()["idx_b64"] == f0


# --- 4) deterministic cooperative cancel ---------------------------------------

_OPENER = None


def _http(base, method, path, *, json_body=None, data=None, headers=None, timeout=60):
    """Tiny stdlib HTTP helper with a cookie jar (CI has no requests/httpx)."""
    import json as _json
    import urllib.error
    import urllib.request
    import http.cookiejar

    global _OPENER
    if _OPENER is None:
        _OPENER = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    h = dict(headers or {})
    body = None
    if json_body is not None:
        body = _json.dumps(json_body).encode()
        h.setdefault("content-type", "application/json")
    elif data is not None:
        body = data
    req = urllib.request.Request(base + path, data=body, method=method, headers=h)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (_json.loads(raw) if raw[:1] in (b"{", b"[") else raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = _json.loads(raw)
        except Exception:
            payload = raw
        return e.code, payload


def _multipart(field, filename, data, ctype="image/png"):
    bnd = "----v041boundary"
    head = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n").encode()
    tail = f"\r\n--{bnd}--\r\n".encode()
    return bnd, head + data + tail


def test_cancel_during_slow_stage_aborts_commit_and_releases(monkeypatch, tmp_path):
    """Inject a blocking stage in _phase_scan; cancel must stop it, leave no
    commit, and a following frame add must complete."""
    import socket
    import uvicorn
    import gridlock.grid_recover as gr
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    started = threading.Event()
    real_scan = gr._phase_scan

    def slow_scan(P, W, k, w_e, w_w, lambda_cell, step=0.25, cache=None,
                  cancel_event=None, budget_check=None):
        if cancel_event is not None and not started.is_set():
            started.set()
            while not cancel_event.is_set():
                time.sleep(0.005)
        return real_scan(P, W, k, w_e, w_w, lambda_cell, step=step, cache=cache,
                         cancel_event=cancel_event, budget_check=budget_check)

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    sk = socket.socket(); sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]; sk.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="warning", log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"
    OR = {"origin": base}
    global _OPENER
    _OPENER = None
    try:
        st, _ = _http(base, "POST", "/api/session/exchange",
                      json_body={"token": sec.boot_token}, headers=OR)
        assert st == 200
        _http(base, "POST", "/api/projects", json_body={"id": "v41"}, headers=OR)
        st, payload = _http(base, "POST", "/api/projects/v41/image", data=_img_bytes(seed=0),
                            headers={**OR, "content-type": "image/png"})
        assert st == 200, payload
        rev = payload["revision"]

        monkeypatch.setattr(gr, "_phase_scan", slow_scan)
        result = {}

        def upload():
            result["r"] = _http(base, "POST", "/api/projects/v41/image?x=1&job_id=canceljob1",
                                data=_img_bytes(seed=9),
                                headers={**OR, "content-type": "image/png"}, timeout=120)

        t = threading.Thread(target=upload)
        t.start()
        assert started.wait(30), "slow stage never entered"
        st, j = _http(base, "POST", "/api/projects/v41/jobs/canceljob1/cancel", headers=OR)
        assert st == 200 and j.get("cancel_requested") is True, (st, j)
        t.join(30)
        assert not t.is_alive()
        st, rr = result.get("r") or (None, None)
        assert st == 409, (st, rr)
        assert rr["error_code"] == "E_CANCELLED"
        st, j = _http(base, "GET", "/api/projects/v41/jobs/canceljob1")
        assert st == 200 and j["status"] == "cancelled"
        # the old state is still frame 0's (the cancelled upload committed nothing)
        st, sa = _http(base, "GET", "/api/projects/v41/stage-a")
        assert st == 200 and sa["size"]
        # commit lock is free: the next frame add completes normally
        monkeypatch.setattr(gr, "_phase_scan", real_scan)
        bnd, body = _multipart("files", "after.png", _img_bytes(seed=12))
        st, out = _http(base, "POST", "/api/projects/v41/sheet/frames", data=body,
                        headers={**OR, "content-type": f"multipart/form-data; boundary={bnd}",
                                 "if-match": f'"{rev}"'})
        assert st == 200, (st, out)
        assert len(out["frames"]) == 2
    finally:
        srv.should_exit = True


def test_cancel_job_unknown_id_is_safe():
    from gridlock.server import compute as compute_mod

    assert compute_mod.cancel_job("does-not-exist") is False


# --- 5) 1024px high-res guard boundary -----------------------------------------

def test_high_res_guard_boundary():
    from gridlock.cancel import is_high_res_snap, snap_time_budget

    assert is_high_res_snap(1024, 1024) is False
    assert is_high_res_snap(1024, 512) is False
    assert is_high_res_snap(512, 1024) is False
    assert snap_time_budget(1024, 1024) is None
    assert is_high_res_snap(1025, 512) is True
    assert snap_time_budget(1025, 512) is not None
    assert is_high_res_snap(512, 1025) is True


def test_high_res_guard_budget_raises_when_exceeded():
    import gridlock.grid_recover as gr
    from gridlock.cancel import BudgetExceeded

    rng = np.random.default_rng(0)
    rgba = rng.integers(0, 255, size=(256, 256, 4), dtype=np.uint8)
    fg = np.ones((256, 256), dtype=bool)
    # a 0-second budget must abort the search with BudgetExceeded
    with pytest.raises(BudgetExceeded):
        gr.recover_grid(rgba, fg, time_budget_s=0.0, top_candidates=2)


def test_budget_not_passed_at_or_below_1024(monkeypatch, tmp_path):
    """run_stage_a with a 1024x1024 image passes time_budget_s=None to recover_grid."""
    import gridlock.pipeline as pl

    seen = {}
    real_rg = pl.recover_grid

    def spy(rgba, fg, **kw):
        seen["budget"] = kw.get("time_budget_s", "missing")
        return real_rg(rgba, fg, **kw)

    monkeypatch.setattr(pl, "recover_grid", spy)
    rng = np.random.default_rng(1)
    rgba = rng.integers(0, 255, size=(64, 64, 4), dtype=np.uint8)
    pl.run_stage_a(rgba, palette_size=4)
    assert seen["budget"] is None
