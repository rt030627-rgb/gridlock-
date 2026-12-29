"""v0.4.2 tests: E_HIGH_RES_SNAP guidance + one-click Pixelize, frame candidate
metadata, manual-auto input sync, stage-cache hit/invalidation, and scoped
preemptive preview cancel."""

from __future__ import annotations

import io
import socket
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
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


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


def _client(tmp_path, pid="v42"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    c.app_obj = app
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _open_all_sections(pg):
    """v0.6.5: right panel sections start collapsed; open them for the test."""
    pg.evaluate("""() => {
      document.querySelectorAll('#right-panel .acc').forEach(s => {
        if (!s.classList.contains('open')) {
          const h = s.querySelector('.acc-head'); if (h) h.click();
        }
      });
    }""")
    pg.wait_for_timeout(80)


def _serve(tmp_path):
    import uvicorn
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="warning", log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    return srv, port, sec, app


# --- 1) E_HIGH_RES_SNAP message + one-click Pixelize (static + API) -----------

def test_high_res_snap_error_body_has_dedicated_message():
    from gridlock.server.app import upload_error_body

    body = upload_error_body("E_HIGH_RES_SNAP", "snap_a1_budget_exceeded")
    assert body["error_code"] == "E_HIGH_RES_SNAP"
    assert "Pixelize" in body["message"]
    assert "6초" in body["message"]


def test_ui_has_high_res_pixelize_button_and_file_release():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    i18n = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "\"Pixelize로 바로 열기\"" in i18n          # v0.4.5: strings in i18n.js
    for needle in ("E_HIGH_RES_SNAP", "snap_a1_budget_exceeded",
                   "pixelizePending", "clearPendingFile", "state.pendingFile = ",
                   "toast-action", "showHighResSnapToast", "toast.pixelizeOpen"):
        assert needle in js, needle
    # the held File is released on: success, a new upload, add-frames, a new project
    assert js.count("clearPendingFile();") >= 5
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".toast-action" in css


def _wait_for(fn, timeout=60.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(step)
    return False


# --- 2) + frame add / switch carries candidates + bg + timings (API) ----------

def test_frame_add_payload_has_candidates_bg_and_timings(tmp_path):
    c = _client(tmp_path)
    r = c.post("/api/projects/v42/image", content=_img_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    files = [("files", (f"f{i}.png", _img_bytes(seed=i + 1), "image/png")) for i in range(2)]
    r = c.post("/api/projects/v42/sheet/frames", files=files,
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert [a["fid"] for a in added] == ["f1", "f2"]
    for fid in ("0", "f1", "f2"):
        j = c.get(f"/api/projects/v42/sheet/frames/{fid}").json()
        cands = j.get("candidates") or []
        assert len(cands) == 3, (fid, len(cands))
        # v2.5 round 12: only the first candidate is rendered up front; the rest
        # are "click to compute" placeholders without a thumbnail.
        assert cands[0]["thumb_b64"]
        assert all(c_.get("pending") is True or c_["thumb_b64"] for c_ in cands[1:])
        assert j.get("bg_mode") and j["bg_mode"] != "—", (fid, j.get("bg_mode"))
        assert float(j.get("timings_ms", {}).get("a1_ms", 0)) > 0, (fid, j.get("timings_ms"))


# --- 3) cache hit on param change + invalidation on mask/source --------------

def test_preview_stage_cache_hits_and_invalidates(tmp_path):
    from gridlock.server import cache as cache_mod

    c = _client(tmp_path)
    r = c.post("/api/projects/v42/image", content=_img_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    store = c.app_obj.state.store

    cache_mod.reset_counters()
    r = c.post("/api/projects/v42/stage-a/preview", json={"frame_id": "0"},
               headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert cache_mod.COUNTERS["a0_hit"] == 1 and cache_mod.COUNTERS["a0_miss"] == 0
    assert cache_mod.COUNTERS["a1_hit"] == 1 and cache_mod.COUNTERS["a1_miss"] == 0

    # manual pitch / phase / orphan_de changes reuse A0 + A1
    for body in ({"frame_id": "0", "manual": {"kind": "pitch", "pitch_x": 4.0, "pitch_y": 4.0}},
                 {"frame_id": "0", "manual": {"kind": "pitch", "pitch_x": 4.0, "pitch_y": 4.0},
                  "phase_dx": 0.1, "orphan_max_delta_e": 0.3}):
        r = c.post("/api/projects/v42/stage-a/preview", json=body, headers=ORIGIN)
        assert r.status_code == 200, r.text
    assert cache_mod.COUNTERS == {"a0_hit": 3, "a0_miss": 0, "a1_hit": 3, "a1_miss": 0}

    # a protection mask edit bumps mask_version → A0 (and A1) miss, then hits again
    j = c.get("/api/projects/v42/sheet/frames/0").json()
    cols, rows = j["size"]
    r = c.put("/api/projects/v42/frames/0/mask", headers={**ORIGIN, "if-match": f'"{j["revision"]}"'},
              json={"mask": [1, 0, 0, 0], "w": 2, "h": 2})
    assert r.status_code == 200, r.text
    r = c.post("/api/projects/v42/stage-a/preview", json={"frame_id": "0"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert cache_mod.COUNTERS["a0_miss"] == 1 and cache_mod.COUNTERS["a1_miss"] == 1
    r = c.post("/api/projects/v42/stage-a/preview", json={"frame_id": "0"}, headers=ORIGIN)
    assert r.status_code == 200
    assert cache_mod.COUNTERS["a0_hit"] == 4 and cache_mod.COUNTERS["a0_miss"] == 1

    # replacing the source file bytes changes source_hash → A0 recomputed
    from gridlock.server import frames as frames_mod

    sp = frames_mod.source_path(store, "v42", "0")
    sp.write_bytes(_img_bytes(seed=7))
    r = c.post("/api/projects/v42/stage-a/preview", json={"frame_id": "0"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert cache_mod.COUNTERS["a0_miss"] == 2
    assert cache_mod.COUNTERS["a1_miss"] == 2


# --- 5) preemptive cancel is scoped to same-frame preview only (deterministic) -

def test_preemptive_cancel_scope_only_same_frame_preview():
    from gridlock.cancel import CancelledError
    from gridlock.server import compute as C

    C.reset_for_tests()
    events = {}
    threads = []
    gate = threading.Event()

    def slow(name):
        def fn(ev):
            events[name] = ev
            while not ev.is_set() and not gate.is_set():
                time.sleep(0.003)
            if ev.is_set():
                raise CancelledError("cancelled")
            return "ok-" + name
        return fn

    def start(name, kind, scope):
        res = {}

        def tgt():
            res["job"] = C.run("pc", kind, slow(name), scope=scope)

        t = threading.Thread(target=tgt)
        t.start()
        threads.append((t, res))
        ok = _wait_for(lambda: name in events, timeout=10)
        assert ok, name
        return res

    try:
        ra = start("A", "preview", "f1")
        rb = start("B", "preview", "f2")
        rc = start("C", "upload", "f1")
        ra["job_id"] = next(k for k, j in C._JOBS.items() if j.get("scope") == "f1"
                            and j.get("kind") == "preview" and j.get("status") == "running")
        # a new preview for f1 supersedes ONLY A (same pid, kind=preview, scope=f1)
        d = C.run("pc", "preview", lambda ev: "new", scope="f1")
        assert d["status"] == "done" and d["result"] == "new"
        assert events["A"].is_set() is True
        assert events["B"].is_set() is False
        assert events["C"].is_set() is False
        for t, _ in threads[:1]:
            t.join(10)
        assert ra["job"]["status"] == "cancelled"
        gate.set()
        for t, _ in threads:
            t.join(10)
        assert rb["job"]["status"] == "done"
        assert rc["job"]["status"] == "done"
    finally:
        gate.set()
        C.reset_for_tests()


def test_preemptive_cancel_leaves_palette_lock_job_running(monkeypatch, tmp_path):
    """A palette-lock background job (sheet registry) is untouched by preview
    preemption on any frame."""
    from gridlock.server import compute as C
    from gridlock.server import sheet as sheet_mod

    c = _client(tmp_path)
    r = c.post("/api/projects/v42/image", content=_img_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    rev = r.json()["revision"]
    r = c.post("/api/projects/v42/sheet/frames",
               files=[("files", ("f1.png", _img_bytes(seed=1), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    store = c.app_obj.state.store
    release = threading.Event()
    entered = threading.Event()
    real_run = sheet_mod.run_stage_a

    def gated_run(rgba, **kw):
        entered.set()
        release.wait(30)
        return real_run(rgba, **kw)

    monkeypatch.setattr(sheet_mod, "run_stage_a", gated_run)
    sheet_mod.reset_jobs_for_tests()
    job = sheet_mod.start_apply_lock(store, "v42", None)
    assert entered.wait(20), "lock job never entered run_stage_a"
    C.reset_for_tests()
    d1 = C.run("v42", "preview", lambda ev: time.sleep(0.01) or "one", scope="f1")
    d2 = C.run("v42", "preview", lambda ev: "two", scope="f1")
    assert d1["status"] == "done" and d2["status"] == "done"
    lock_ev = sheet_mod._CANCEL[job["job_id"]]
    assert lock_ev.is_set() is False
    release.set()
    out = sheet_mod.wait_job(job["job_id"], timeout=60)
    assert out["status"] == "done", out
    monkeypatch.setattr(sheet_mod, "run_stage_a", real_run)
    sheet_mod.reset_jobs_for_tests()
    C.reset_for_tests()


# --- E2E: frames candidates/bg + auto-return input sync ------------------------

@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_frame_candidates_and_auto_sync(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    srv, port, sec, _app = _serve(tmp_path)
    files = []
    for i in range(3):
        p = tmp_path / f"f{i}.png"
        p.write_bytes(_img_bytes(8, 6, 4, i) if i != 1 else _img_bytes(6, 4, 6, i))
        files.append(str(p))
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                         "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1400, "height": 900}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            _open_all_sections(pg)
            pg.set_input_files("#file-input", files)
            pg.wait_for_function("document.querySelectorAll('#filmstrip .fchip').length === 3",
                                 timeout=120000)
            time.sleep(1.0)
            # frame 3 (active after add): candidates rendered + bg/time not empty
            n = pg.evaluate("document.querySelectorAll('#candidates .cand').length")
            assert n == 3, n
            assert pg.evaluate("document.querySelectorAll('#candidates img').length") == 1
            info = pg.inner_text("#info")
            assert "solid" in info or "—" not in info.split("bg")[1].split("\n")[0], info
            # the time row must be > 0 ms ("0 ms" as a raw substring also matches
            # "80 ms", so check the row value itself)
            import re as _re
            _tm = _re.search(r"\n(\d+) ms", info)
            assert _tm and int(_tm.group(1)) > 0, info
            # switch to frame 2 and frame 1: candidates stay populated
            for i in (2, 1):
                pg.click(f"#filmstrip .fchip:nth-child({i})")
                time.sleep(1.2)
                assert pg.evaluate("document.querySelectorAll('#candidates .cand').length") == 3
                assert "solid" in pg.inner_text("#info")

            # frame 1: manual pitch 1,1 then 자동 복귀 → inputs follow auto grid
            pg.select_option("#manual-kind", "pitch")
            pg.fill("#manual-a", "1"); pg.fill("#manual-b", "1")
            pg.click("#manual-apply")
            pg.wait_for_function(
                "document.getElementById('manual-status').textContent.indexOf('pitch 1') >= 0",
                timeout=60000)
            time.sleep(0.5)
            assert pg.input_value("#manual-a") in ("1", "1.00")
            pg.click("#manual-auto")
            pg.wait_for_function(
                "document.getElementById('manual-status').textContent.indexOf('자동') >= 0",
                timeout=60000)
            time.sleep(0.8)
            g = pg.evaluate("({c: __gl.cols, r: __gl.rows, px: __gl.result.grid.pitch_x, "
                            "py: __gl.result.grid.pitch_y})")
            a = pg.input_value("#manual-a"); b = pg.input_value("#manual-b")
            # mode dropdown is pitch → inputs show the auto pitch (2dp)
            assert a == f"{max(1, round(g['px'] * 100) / 100):.2f}", (a, g)
            assert b == f"{max(1, round(g['py'] * 100) / 100):.2f}", (b, g)
            # grid mode: inputs show cols/rows
            pg.select_option("#manual-kind", "grid")
            pg.fill("#manual-a", "12"); pg.fill("#manual-b", "9")
            pg.click("#manual-apply")
            time.sleep(0.8)
            pg.click("#manual-auto")
            pg.wait_for_function(
                "document.getElementById('manual-status').textContent.indexOf('자동') >= 0",
                timeout=60000)
            time.sleep(0.8)
            g = pg.evaluate("({c: __gl.cols, r: __gl.rows})")
            assert pg.input_value("#manual-a") == str(g["c"])
            assert pg.input_value("#manual-b") == str(g["r"])
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.should_exit = True


# --- E2E: E_HIGH_RES_SNAP → one-click Pixelize + held File release ------------

@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_high_res_snap_toast_pixelize_and_file_release(monkeypatch, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import studio as studio_mod

    real_upload = studio_mod.handle_upload
    calls = {"snap": 0, "pixelize": 0}
    gate = threading.Event()
    entered = threading.Event()

    def fake_upload(*a, **kw):
        mode = kw.get("mode", "snap")
        fn = a[3] if len(a) > 3 else kw.get("filename", "")
        if mode == "snap" and "big" in str(fn):
            calls["snap"] += 1
            raise BudgetExceeded("snap_a1_budget_exceeded")
        if mode == "pixelize" and "big" in str(fn):
            calls["pixelize"] += 1
            entered.set()
            gate.wait(30)
        return real_upload(*a, **kw)

    monkeypatch.setattr(studio_mod, "handle_upload", fake_upload)
    srv, port, sec, _app = _serve(tmp_path)
    p0 = tmp_path / "big.png"; p0.write_bytes(_img_bytes(8, 6, 4, 0))
    p1 = tmp_path / "other.png"; p1.write_bytes(_img_bytes(6, 4, 6, 1))
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                         "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1400, "height": 900}).new_page()
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            _open_all_sections(pg)
            pg.set_input_files("#file-input", str(p0))
            pg.wait_for_selector("#toast-action", timeout=60000)
            toast_txt = pg.inner_text("#toast")
            assert "Pixelize" in toast_txt and "6초" in toast_txt, toast_txt
            assert pg.evaluate("__gl.pendingFile !== null") is True

            # one click → pixelize retry with the held File (no re-pick).
            # uploadBlob releases pendingFile at the start, so while the retry is
            # in flight the held File reference is already gone.
            pg.click("#toast-action")
            assert entered.wait(30), "pixelize retry never reached the server"
            pg.wait_for_timeout(200)
            assert pg.evaluate("__gl.pendingFile === null") is True
            assert pg.evaluate("__gl.mode") == "pixelize"
            gate.set()
            pg.wait_for_selector("#workspace:not([hidden])", timeout=60000)
            pg.wait_for_timeout(800)
            assert calls["pixelize"] == 1
            assert pg.evaluate("__gl.pendingFile === null") is True

            # snap again with big.png → the dedicated toast holds the File again,
            # then a different file upload immediately drops that held reference.
            pg.click("#mode-group button[data-mode='snap']")
            pg.wait_for_timeout(300)
            pg.set_input_files("#file-input", str(p0))
            pg.wait_for_selector("#toast-action", timeout=60000)
            assert pg.evaluate("__gl.pendingFile !== null") is True
            pg.set_input_files("#file-input", str(p1))
            pg.wait_for_timeout(100)
            assert pg.evaluate("__gl.pendingFile === null") is True
            pg.wait_for_selector("#workspace:not([hidden])", timeout=60000)
            pg.wait_for_timeout(800)
            assert pg.evaluate("__gl.pendingFile === null") is True
            assert pg.evaluate("document.getElementById('toast-action') === null") is True
            br.close()
    finally:
        gate.set()
        srv.should_exit = True
