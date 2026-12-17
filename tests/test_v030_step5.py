"""v0.3.5 tests: hole-audit regression fixes (input bounds, races, cross-platform, leaks)."""

from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"


def _png_bytes(cols=8, rows=6, k=4, seed=0, fmt="PNG"):
    from PIL import Image

    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format=fmt)
    return buf.getvalue()


def _write_png(path: Path, **kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png_bytes(**kw))
    return path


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


def _setup(tmp_path, pid="h"):
    from gridlock.server import sheet as sheet_mod

    sheet_mod.reset_jobs_for_tests()
    c = _client(tmp_path)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    r = c.post(f"/api/projects/{pid}/image", content=_png_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    return c, r.json()["revision"]


def _add(c, pid, rev, n=1, names=None):
    files = []
    for i in range(n):
        nm = names[i] if names else f"f{i}.png"
        files.append(("files", (nm, _png_bytes(seed=i + 1), "image/png")))
    return c.post(f"/api/projects/{pid}/sheet/frames", files=files,
                  headers={**ORIGIN, "if-match": f'"{rev}"'})


def _wait(c, pid, jid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/projects/{pid}/jobs/{jid}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.03)
    raise AssertionError("job did not finish")


# --- 1) CLI bounds ----------------------------------------------------------

def test_cli_pitch_grid_reject_bad_bounds():
    from gridlock.cli import _parse_grid, _parse_pitch

    for bad in ("0", "-1", "nan", "inf", "1e999", "0.5", "a,b", "", "2,", "1,2,3", "4,,4"):
        with pytest.raises(ValueError):
            _parse_pitch(bad)
    for bad in ("0x4", "-1x4", "99999x99999", "1025x4", "3x", "a", "1,2", ""):
        with pytest.raises(ValueError):
            _parse_grid(bad)
    assert _parse_pitch("4") == (4.0, 4.0)
    assert _parse_grid("1024x1024") == (1024, 1024)
    assert _parse_grid("1x1") == (1, 1)


def test_cli_snap_bad_bounds_exit_input_no_traceback(tmp_path, capsys):
    from gridlock.cli import main as cli_main

    src = tmp_path / "in.png"
    src.write_bytes(_png_bytes())
    for argv in (["--pitch", "0"], ["--pitch", "nan"], ["--pitch", "inf"],
                 ["--pitch", "-4"], ["--grid", "99999x99999"], ["--grid", "0x1"]):
        rc = cli_main(["snap", str(src), "-o", str(tmp_path / "o.png")] + argv)
        assert rc == 2, argv
        out = capsys.readouterr()
        assert "Traceback" not in out.err and "E_BAD_GRID_OVERRIDE" in out.err


def test_recover_grid_manual_rejects_nonfinite_and_huge():
    from gridlock.grid_recover import recover_grid_manual
    from gridlock.preprocess import InputError

    rgba = np.zeros((32, 32, 4), dtype=np.uint8)
    fg = np.ones((32, 32), dtype=bool)
    for kw in ({"pitch_x": float("nan"), "pitch_y": 4.0},
               {"pitch_x": float("inf"), "pitch_y": 4.0},
               {"pitch_x": 0.0, "pitch_y": 4.0},
               {"cols": 5000, "rows": 4},
               {"cols": 0, "rows": 4}):
        with pytest.raises(InputError):
            recover_grid_manual(rgba, fg, **kw)


# --- 2) batch hardening -----------------------------------------------------

def test_batch_nested_output_not_reprocessed(tmp_path):
    from gridlock.batch import run_batch

    src = tmp_path / "in"
    _write_png(src / "a.png", seed=0)
    out = src / "out"          # output nested inside input
    r1 = run_batch(src, out, recursive=True)
    assert r1["total"] == 1 and r1["ok"] == 1
    assert (out / "a.png").exists()
    r2 = run_batch(src, out, recursive=True)
    # the output folder's own a.png is not discovered as an input
    assert [f["rel_path"] for f in r2["files"]] == ["a.png"]
    assert r2["skipped"] == 1 and r2["ok"] == 0
    assert r2["total"] == 1


def test_batch_symlink_loop_and_symlinked_file(tmp_path):
    from gridlock.batch import discover_images, run_batch

    src = tmp_path / "in"
    _write_png(src / "a.png", seed=0)
    (src / "sub").mkdir()
    os.symlink(src, src / "sub" / "loop")               # directory cycle
    outside = _write_png(tmp_path / "outside" / "evil.png", seed=2)
    os.symlink(outside, src / "link.png")               # file symlink escaping root
    rels = [r for r, _ in discover_images(src, True)]
    assert rels == ["a.png"]
    out = tmp_path / "out"
    rep = run_batch(src, out, recursive=True)
    assert rep["total"] == 1 and rep["ok"] == 1
    assert not (out / "link.png").exists()


def test_batch_windows_reserved_names_and_case_collision(tmp_path):
    from gridlock.batch import run_batch

    src = tmp_path / "in"
    _write_png(src / "CON.png", seed=0)
    _write_png(src / "dir." / "trail .png", seed=1)
    _write_png(src / "Hero.png", seed=2)
    _write_png(src / "hero.png", seed=3)
    out = tmp_path / "out"
    rep = run_batch(src, out, recursive=True)
    outs = [f["out_path"] for f in rep["files"]]
    assert all("\\" not in o for o in outs)
    assert "_CON.png" in outs
    assert all(not o.split("/")[-1].rstrip(" .") == "" for o in outs)
    assert "dir/trail.png" in outs  # trailing dot in a directory component trimmed
    hero = [o for o in outs if o.lower().startswith("hero")]
    assert len(hero) == 2 and len({h.lower() for h in hero}) == 2
    assert any(f.get("warnings") and "name_collision" in f["warnings"]
               for f in rep["files"])
    for o in outs:
        assert (out / o).exists()


def test_batch_empty_and_unreadable_files_isolated(tmp_path):
    from gridlock.batch import run_batch

    src = tmp_path / "in"
    src.mkdir()
    (src / "zero.png").write_bytes(b"")
    _write_png(src / "good.png")
    out = tmp_path / "out"
    rep = run_batch(src, out)
    st = {f["rel_path"]: f["status"] for f in rep["files"]}
    assert st["zero.png"] == "error"
    assert st["good.png"] in ("ok", "ambiguous")
    assert rep["total"] == 2


def test_batch_empty_folder(tmp_path):
    from gridlock.cli import main as cli_main

    src = tmp_path / "empty"
    src.mkdir()
    rc = cli_main(["batch", str(src), "-o", str(tmp_path / "o"), "--report", str(tmp_path / "r.json")])
    assert rc == 0
    rep = json.loads((tmp_path / "r.json").read_text())
    assert rep["total"] == 0 and rep["processed"] == 0


# --- 3) server API & job races ---------------------------------------------

def test_sheet_frames_cap_rejects_overflow(tmp_path):
    from gridlock.server import sheet as sheet_mod

    c, rev = _setup(tmp_path)
    assert sheet_mod.MAX_SHEET_FRAMES == 64
    # pretend the sheet already holds 64 frames: the 65th add is rejected, nothing added
    idx = sheet_mod.load_index(c.app.state.store if hasattr(c.app.state, "store") else None, "h") if False else None
    # real cap test without 64 heavy frames: fill the index file directly
    pdir = tmp_path / "projects" / "h" / "sheet"
    pdir.mkdir(parents=True, exist_ok=True)
    frames = [{"fid": "0", "filename": "upload.png", "kind": "main"}]
    frames += [{"fid": f"x{i}", "filename": f"x{i}.png", "kind": "frame"} for i in range(63)]
    (pdir / "index.json").write_text(json.dumps({"frames": frames}))
    r = _add(c, "h", rev, 1)
    assert r.status_code == 400 and r.json()["error_code"] == "E_SHEET_FULL"

    # partial overflow: 63 frames + 3 uploaded -> must NOT silently add 1
    frames = frames[:63]
    (pdir / "index.json").write_text(json.dumps({"frames": frames}))
    r = _add(c, "h", rev, 3)
    assert r.status_code == 400 and r.json()["error_code"] == "E_SHEET_FULL"
    assert len(json.loads((pdir / "index.json").read_text())["frames"]) == 63


def test_sheet_frames_sanitizes_filename_and_rejects_traversal_fid(tmp_path):
    c, rev = _setup(tmp_path)
    r = _add(c, "h", rev, 1, names=["../../etc/evil.png"])
    assert r.status_code == 200, r.text
    fr = r.json()["frames"][-1]
    rev = r.json()["revision"]
    assert fr["filename"] == "evil.png"
    assert "/" not in fr["filename"] and "\\" not in fr["filename"]
    # traversal fid never reaches the filesystem
    assert c.get("/api/projects/h/sheet/frames/..%2F..%2Fetc").status_code in (404, 405)
    for bad in ("%2E%2E", "a.b", "x" * 40, "a%20b"):
        g = c.get(f"/api/projects/h/sheet/frames/{bad}")
        assert g.status_code == 404, bad
        d = c.delete(f"/api/projects/h/sheet/frames/{bad}",
                     headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert d.status_code in (400, 404), (bad, d.status_code)
    # nothing escaped into the project's parent directory
    assert not (tmp_path / "projects" / "etc").exists()


def test_apply_lock_concurrent_rejected_and_cancel_unknown_safe(tmp_path, monkeypatch):
    from gridlock.server import sheet as sheet_mod

    c, rev = _setup(tmp_path)
    rev = _add(c, "h", rev, 2).json()["revision"]
    orig = sheet_mod._write_frame_result

    def slow(dp, res, fn):
        time.sleep(0.25)
        return orig(dp, res, fn)

    monkeypatch.setattr(sheet_mod, "_write_frame_result", slow)
    r1 = c.post("/api/projects/h/sheet/apply-lock", json={},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r1.status_code == 200
    jid = r1.json()["job_id"]
    r2 = c.post("/api/projects/h/sheet/apply-lock", json={},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r2.status_code == 409 and r2.json()["error_code"] == "E_LOCK_RUNNING"
    # delete/add/reorder are blocked while the lock job runs
    assert c.delete("/api/projects/h/sheet/frames/f1",
                    headers={**ORIGIN, "if-match": f'"{rev}"'}).status_code == 409
    assert _add(c, "h", rev, 1).status_code == 400
    j = _wait(c, "h", jid)
    assert j["status"] == "done"
    # cancel of an unknown id -> 404; a finished job -> cancel_requested False
    assert c.post("/api/projects/h/jobs/nope/cancel", headers=ORIGIN).status_code == 404
    r = c.post(f"/api/projects/h/jobs/{jid}/cancel", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["cancel_requested"] is False
    assert c.get(f"/api/projects/h/jobs/{jid}").json()["status"] == "done"
    # another project cannot see this project's job
    c.post("/api/projects", json={"id": "other"}, headers=ORIGIN)
    assert c.get(f"/api/projects/other/jobs/{jid}").status_code == 404


def test_apply_lock_cancel_at_commit_boundary_rolls_back(tmp_path, monkeypatch):
    """Cancel flag set after staging finished, right before the commit lock -> no commit."""
    from gridlock.server import sheet as sheet_mod

    c, rev = _setup(tmp_path)
    rev = _add(c, "h", rev, 2).json()["revision"]
    before = {fid: c.get(f"/api/projects/h/sheet/frames/{fid}").json()["palette_hex"]
              for fid in ("0", "f1", "f2")}
    target = {}

    class FakeLock:
        def __enter__(self):
            ev = sheet_mod._CANCEL.get(target.get("jid"))
            if ev is not None:
                ev.set()             # cancel lands exactly at the commit boundary
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(sheet_mod, "_COMMIT_LOCK", FakeLock())
    # grab the job id inside the lock by wrapping start_apply_lock's returned job
    orig_wait = sheet_mod.wait_job
    r = c.post("/api/projects/h/sheet/apply-lock", json={"palette_hex": ["#FF0000", "#00FF00"]},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    jid = r.json()["job_id"]
    target["jid"] = jid
    j = _wait(c, "h", jid)
    assert j["status"] == "cancelled"
    after = {fid: c.get(f"/api/projects/h/sheet/frames/{fid}").json()["palette_hex"]
             for fid in ("0", "f1", "f2")}
    assert after == before
    stg = tmp_path / "projects" / "h" / "sheet" / "staging"
    assert not stg.exists() or not any(stg.iterdir())


def test_sheet_export_scale_validation(tmp_path):
    c, rev = _setup(tmp_path)
    rev = _add(c, "h", rev, 1).json()["revision"]
    for bad in ("3", "0", "x", "-1", "2", ""):
        r = c.post(f"/api/projects/h/sheet/export?scale={bad}",
                   headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert r.status_code == 400, bad
    ok = c.post("/api/projects/h/sheet/export?scale=8",
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert ok.status_code == 200


def test_studio_export_scale_validation(tmp_path):
    c, rev = _setup(tmp_path)
    r = c.post(f"/api/projects/h/export?format=png&scale=3",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400 and r.json()["error_code"] == "E_BAD_SCALE"
    r = c.post(f"/api/projects/h/export?format=png&scale=4",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200


def test_studio_manual_override_type_errors_are_400(tmp_path):
    c, rev = _setup(tmp_path)
    for body in ({"manual": {"kind": "grid", "cols": "abc", "rows": 4}},
                 {"manual": {"kind": "grid", "cols": 1e30, "rows": 4}},
                 {"manual": {"kind": "pitch", "pitch_x": "x", "pitch_y": 4}},
                 {"manual": {"kind": "pitch", "pitch_x": 1e30, "pitch_y": 4}}):
        r = c.post("/api/projects/h/stage-a/preview", json=body, headers=ORIGIN)
        assert r.status_code == 400, body
        assert r.json()["error_code"] == "E_BAD_GRID_OVERRIDE"
    # raw JSON with inf / nan literals (accepted by Python json.loads)
    for raw in ('{"manual": {"kind": "pitch", "pitch_x": 1e400, "pitch_y": 4}}',
                '{"manual": {"kind": "grid", "cols": NaN, "rows": 4}}'):
        r = c.post("/api/projects/h/stage-a/preview", content=raw,
                   headers={**ORIGIN, "content-type": "application/json"})
        assert r.status_code == 400, raw
        assert r.json()["error_code"] == "E_BAD_GRID_OVERRIDE"


def test_sheet_json_version_matches_tool_version(tmp_path):
    from gridlock import TOOL_VERSION

    c, rev = _setup(tmp_path)
    rev = _add(c, "h", rev, 1).json()["revision"]
    b = c.post("/api/projects/h/sheet/export?scale=1",
               headers={**ORIGIN, "if-match": f'"{rev}"'}).content
    js = json.loads(zipfile.ZipFile(io.BytesIO(b)).read("sheet.json"))
    assert js["meta"]["version"] == TOOL_VERSION


# --- 4) UI state machine (static checks) ------------------------------------

def test_ui_lock_busy_guards_present():
    js = (ROOT / "gridlock" / "server" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "lockBusy" in js
    assert js.count("state.lockBusy") >= 8
    assert "updateBanner();" in js
    # the old dummy activeFid hack for deleting the active frame is gone
    assert '"0x"' not in js
    # busy class toggled on the filmstrip
    assert 'classList.toggle("busy"' in js


def test_ui_filmstrip_single_frame_hides_controls():
    js = (ROOT / "gridlock" / "server" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "const multi = state.sheetFrames.length >= 2;" in js
    assert "el.hidden = !multi;" in js
    assert "btn.disabled = !multi || busy;" in js
    assert "lock.disabled = !multi || busy;" in js


# --- 5) resource leaks / stress --------------------------------------------

def _rss_mb():
    for ln in Path("/proc/self/status").read_text().splitlines():
        if ln.startswith("VmRSS:"):
            return int(ln.split()[1]) / 1024.0
    return None


def _fd_count():
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None


def test_sheet_cycle_no_staging_leak_no_fd_leak_rss_bounded(tmp_path):
    """16 frames: lock success -> lock cancel -> export -> delete loop: no leftovers."""
    from gridlock.memory_util import maybe_malloc_trim
    from gridlock.server import sheet as sheet_mod

    c, rev = _setup(tmp_path)
    rev = _add(c, "h", rev, 15).json()["revision"]  # 16 frames
    stg = tmp_path / "projects" / "h" / "sheet" / "staging"
    fd0 = _fd_count()
    maybe_malloc_trim()
    rss0 = _rss_mb()

    # success
    r = c.post("/api/projects/h/sheet/apply-lock", json={},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    j = _wait(c, "h", r.json()["job_id"], timeout=120)
    assert j["status"] == "done" and j["done"] == 16
    rev = c.get("/api/projects/h").json()["revision"]

    # cancel mid-way
    r = c.post("/api/projects/h/sheet/apply-lock", json={},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    jid = r.json()["job_id"]
    c.post(f"/api/projects/h/jobs/{jid}/cancel", headers=ORIGIN)
    j = _wait(c, "h", jid, timeout=120)
    assert j["status"] in ("cancelled", "done")
    rev = c.get("/api/projects/h").json()["revision"]

    # export + delete half the frames
    r = c.post("/api/projects/h/sheet/export?scale=4",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    summary = c.get("/api/projects/h/sheet").json()["frames"]
    for fr in summary[1:9]:
        d = c.delete(f"/api/projects/h/sheet/frames/{fr['fid']}",
                     headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert d.status_code == 200
        rev = d.json()["revision"]

    assert not stg.exists() or not any(stg.iterdir()), list(stg.iterdir()) if stg.exists() else None
    fd1 = _fd_count()
    maybe_malloc_trim()
    rss1 = _rss_mb()
    if fd0 is not None and fd1 is not None:
        assert fd1 - fd0 <= 2, f"fd leak: {fd0} -> {fd1}"
    assert rss0 is not None and rss1 is not None
    assert rss1 - rss0 < 20.0, f"RSS grew {rss1 - rss0:.1f} MB"
