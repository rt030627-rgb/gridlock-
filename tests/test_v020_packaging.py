"""A-19 (v0.2.0) packaging tests: labeler, socket-first serve, save bridge,
version check, smoke test, entrypoint instance lock, packaging assets."""

from __future__ import annotations

import base64
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


# --- P0-3: connected-component labeler (no scipy) ----------------------------


def test_label_components_4_and_8_connectivity():
    from gridlock.topology import label_components

    m = np.array([
        [1, 0, 0, 1],
        [1, 0, 1, 0],
        [0, 0, 1, 1],
    ], dtype=bool)
    lab4, n4 = label_components(m, conn8=False)
    lab8, n8 = label_components(m, conn8=True)
    assert n4 == 3          # (0,0)-(1,0), (0,3), (1,2)-(2,2)-(2,3)
    assert n8 == 2          # (0,0),(1,0),(0,3),(1,2),(2,2),(2,3) linked diagonally? no:
    # diagonal at (1,0)-(2,1)? 0. (0,3)-(1,2) is diagonal -> connects the two components.
    # So 8-connectivity: component A {(0,0),(1,0)}, component B {(0,3),(1,2),(2,2),(2,3)}
    # plus the diagonal (0,3)-(1,2) is inside B. => 2.
    assert lab4[0, 0] == lab4[1, 0]
    assert lab4[0, 0] != lab4[2, 2]
    assert lab8[0, 3] == lab8[1, 2]


def test_label_components_edge_cases():
    from gridlock.topology import label_components

    empty = np.zeros((4, 4), dtype=bool)
    lab, n = label_components(empty)
    assert n == 0 and lab.max() == 0
    full = np.ones((3, 3), dtype=bool)
    _, n = label_components(full, conn8=False)
    assert n == 1
    _, n = label_components(np.ones((1, 1), dtype=bool))
    assert n == 1


def test_topology_stats_uses_internal_labeler(monkeypatch):
    """topology_stats/count_holes must not import scipy at all."""
    import gridlock.topology as topo

    src = (ROOT / "gridlock" / "topology.py").read_text(encoding="utf-8")
    assert "import scipy" not in src and "from scipy" not in src
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "scipy" not in pyproject
    idx = np.array([[1, 0, 0, 1], [1, 0, 0, 0], [0, 0, 0, 1]], dtype=np.uint8)
    same, alpha_cc, holes = topo.topology_stats(idx)
    assert alpha_cc == 3       # (0,0)-(1,0), (0,3), (2,3) — 8-connected, all separate
    assert holes == 0
    box = np.array([[0, 0, 0, 0, 0], [0, 1, 1, 1, 0], [0, 1, 0, 1, 0], [0, 1, 1, 1, 0], [0, 0, 0, 0, 0]], dtype=np.uint8)
    assert topo.count_holes(box == 0) == 1   # only the enclosed hole (border is excluded)


# --- P0-2: socket-first port binding ------------------------------------------


def test_bind_socket_returns_real_port():
    from gridlock.server.app import _bind_socket

    sock, port = _bind_socket("127.0.0.1", 0)
    try:
        assert 45100 <= port < 45200
        assert sock.getsockname()[1] == port
        # the socket is already listening: connecting works
        import socket

        c = socket.create_connection(("127.0.0.1", port), timeout=2)
        c.close()
    finally:
        sock.close()


def test_serve_uses_bound_socket(monkeypatch):
    """serve(app_mode=True) hands the same socket to uvicorn and the URL port matches."""
    import gridlock.server.app as appmod

    calls = {}

    class FakeServer:
        def __init__(self, config):
            self.started = False
            self.should_exit = False
            self.force_exit = False

        def run(self, sockets=None):
            calls["sockets"] = sockets
            assert sockets and len(sockets) == 1
            calls["sock_port"] = sockets[0].getsockname()[1]
            self.started = True
            time.sleep(0.1)

    class FakeConfig:
        def __init__(self, *a, **kw):
            calls["port"] = kw.get("port")

    def fake_deliver(url, **kw):
        calls["url"] = url
        calls["shutdown"] = kw.get("shutdown")
        calls["allow_fallback"] = kw.get("allow_fallback")
        return "pywebview"

    monkeypatch.setattr("uvicorn.Config", FakeConfig)
    monkeypatch.setattr("uvicorn.Server", FakeServer)
    monkeypatch.setattr(appmod, "deliver_app_window", fake_deliver)
    rc = appmod.serve(port=0, no_browser=True, project_dir="/tmp/gl_test_app_sock", app_mode=True)
    assert rc == 0
    assert calls["port"] == calls["sock_port"]
    assert f":{calls['port']}/#token=" in calls["url"]
    assert calls["allow_fallback"] is True
    assert callable(calls["shutdown"])


# --- A-19: SAVE_DIALOG bridge --------------------------------------------------


def test_bridge_sanitize_and_whitelist():
    from gridlock.server.bridge import SaveFileError, sanitize_filename

    assert sanitize_filename("../../evil.png") == "evil.png"
    assert sanitize_filename("C:\\Users\\x\\sprite.PNG") == "sprite.png"
    assert sanitize_filename("my sprite (2).zip") == "my_sprite_2_.zip"
    assert sanitize_filename("cat.gpl") == "cat.gpl"
    assert sanitize_filename("cat.json") == "cat.json"
    with pytest.raises(SaveFileError):
        sanitize_filename("evil.exe")
    with pytest.raises(SaveFileError):
        sanitize_filename("noext")


def test_bridge_save_file_uses_dialog_path(tmp_path):
    from gridlock.server.bridge import StudioBridge

    class FakeWebview:
        SAVE_DIALOG = 1

    class FakeWindow:
        def __init__(self, result):
            self.result = result
            self.calls = []

        def create_file_dialog(self, kind, save_filename=None, **kw):
            self.calls.append((kind, save_filename))
            return self.result

    import types

    fake_mod = types.SimpleNamespace(SAVE_DIALOG=1)
    sys.modules["webview"] = fake_mod
    try:
        target = tmp_path / "out" / "chosen.png"
        win = FakeWindow([str(target)])
        b = StudioBridge()
        b.set_window(win)
        payload = b"PNGDATA"
        res = b.save_file("../pick me.png", base64.b64encode(payload).decode())
        assert res["status"] == "saved"
        assert Path(res["path"]) == target
        assert target.read_bytes() == payload
        # the sanitized name reached the dialog, not the traversal path
        assert win.calls[0][1] == "pick_me.png"

        # cancelled dialog -> nothing written
        win2 = FakeWindow(None)
        b.set_window(win2)
        res2 = b.save_file("a.png", base64.b64encode(payload).decode())
        assert res2["status"] == "cancelled"

        # bad extension rejected before any dialog
        win3 = FakeWindow([str(tmp_path / "x.exe")])
        b.set_window(win3)
        res3 = b.save_file("x.exe", base64.b64encode(payload).decode())
        assert res3["status"] == "error" and res3["code"] == "E_EXT"
        assert win3.calls == []
    finally:
        sys.modules.pop("webview", None)


def test_bridge_saves_parts_aseprite_export(tmp_path):
    """v0.7.5 fix: the parts .aseprite export was rejected by the extension whitelist."""
    import types

    from gridlock.server.bridge import StudioBridge

    class FakeWindow:
        def __init__(self, result):
            self.result = result
            self.calls = []

        def create_file_dialog(self, kind, save_filename=None, **kw):
            self.calls.append((kind, save_filename))
            return self.result

    fake_mod = types.SimpleNamespace(SAVE_DIALOG=1)
    sys.modules["webview"] = fake_mod
    try:
        target = tmp_path / "dragon.aseprite"
        win = FakeWindow([str(target)])
        b = StudioBridge()
        b.set_window(win)
        payload = b"ASEPRITE-BYTES"
        res = b.save_file("dragon.aseprite", base64.b64encode(payload).decode())
        assert res["status"] == "saved", res
        assert target.read_bytes() == payload
        assert win.calls[0][1] == "dragon.aseprite"
    finally:
        sys.modules.pop("webview", None)


def test_parts_export_toast_shows_the_bridge_cause():
    """The desktop toast must show the bridge's message/code, not a bare 'error'."""
    app = (Path(__file__).resolve().parents[1] / "gridlock" / "server" / "static"
           / "js" / "app.js").read_text(encoding="utf-8")
    assert 'res.message || res.code || "error"' in app


def test_bridge_size_cap_and_bad_data():
    from gridlock.server.bridge import MAX_B64_CHARS, StudioBridge

    b = StudioBridge()
    r = b.save_file("a.png", "x" * (MAX_B64_CHARS + 4))
    assert r["status"] == "error" and r["code"] == "E_TOO_LARGE"
    r2 = b.save_file("a.png", "!!!notbase64!!!")
    assert r2["status"] == "error" and r2["code"] == "E_BAD_DATA"
    r3 = b.save_file("a.png", base64.b64encode(b"x").decode())
    assert r3["status"] == "error" and r3["code"] == "E_NO_WINDOW"


# --- A-19: version single source ------------------------------------------------


def test_version_check_scripts():
    import subprocess

    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_version.py")],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "OK: version single source consistent" in p.stdout
    # mismatching explicit tag fails
    p2 = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_version.py"),
                         "--tag", "v9.9.9"], capture_output=True, text=True)
    assert p2.returncode == 1


# --- A-19: smoke test ----------------------------------------------------------


def test_smoke_test_passes(tmp_path):
    from gridlock.server.smoke import run_smoke_test

    out = tmp_path / "smoke.json"
    rc = run_smoke_test(out, timeout_s=60)
    assert rc == 0
    j = json.loads(out.read_text())
    assert j["ok"] is True
    assert j["steps"]["static"]["status"] == 200
    assert j["steps"]["exchange"]["status"] == 200
    assert j["steps"]["upload"]["status"] == 200
    assert j["steps"]["export"]["status"] == 200


# --- A-19: instance lock & no browser fallback --------------------------------


def test_instance_lock_rejects_live_and_reclaims_stale(tmp_path):
    import os

    import importlib.util

    spec = importlib.util.spec_from_file_location("gl_entrypoint", ROOT / "packaging" / "entrypoint.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    import subprocess

    lock_path = tmp_path / "app.lock"
    # stale lock (dead pid)
    lock_path.write_text("999999")
    l1 = mod.InstanceLock(lock_path)
    assert l1.acquire() is True
    assert lock_path.read_text() == str(os.getpid())
    l1.release()
    assert not lock_path.exists()

    # a live other process holds the lock -> second instance is refused
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        lock_path.write_text(str(proc.pid))
        l2 = mod.InstanceLock(lock_path)
        assert l2.acquire() is False
        proc.kill(); proc.wait()
        # now stale -> reclaimed
        assert l2.acquire() is True
        assert lock_path.read_text() == str(os.getpid())
        l2.release()
    finally:
        if proc.poll() is None:
            proc.kill()


def test_deliver_app_window_no_fallback_in_package_mode(monkeypatch):
    import gridlock.server.app as appmod

    monkeypatch.setenv("GRIDLOCK_NO_PYWEBVIEW", "1")
    assert appmod.deliver_app_window("http://127.0.0.1:1/x", allow_fallback=False) == "error"
    opened = []
    monkeypatch.setenv("GRIDLOCK_NO_APP_CHROME", "1")  # CI runners have a Chrome binary
    monkeypatch.setattr("webbrowser.open", lambda u: opened.append(u))
    assert appmod.deliver_app_window("http://127.0.0.1:1/x", allow_fallback=True) == "browser"
    assert opened  # legacy mode still falls back

    # and with a Chrome binary present the legacy path prefers a --app= window
    monkeypatch.delenv("GRIDLOCK_NO_APP_CHROME", raising=False)
    monkeypatch.setattr(appmod, "_find_app_browser", lambda: "/usr/bin/google-chrome")
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: spawned.append(a))
    assert appmod.deliver_app_window("http://127.0.0.1:1/x", allow_fallback=True) == "chrome-app"
    assert spawned and "--app=http://127.0.0.1:1/x" in spawned[0][0]


# --- A-19: packaging assets sanity ---------------------------------------------


def test_packaging_assets_exist_and_icons_valid():
    from PIL import Image

    spec = ROOT / "packaging" / "gridlock.spec"
    assert spec.exists()
    assert (ROOT / "packaging" / "entrypoint.py").exists()
    assert (ROOT / "packaging" / "constraints-release.txt").exists()
    ico = ROOT / "packaging" / "icon.ico"
    icns = ROOT / "packaging" / "icon.icns"
    if not ico.exists() or not icns.exists():
        import subprocess

        subprocess.run([sys.executable, str(ROOT / "packaging" / "make_icons.py")], check=True)
    im = Image.open(ico)
    assert sorted(im.info.get("sizes")) == [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    ic = Image.open(icns)
    assert ic.size == (1024, 1024)
    spec_text = spec.read_text(encoding="utf-8")
    assert "websockets" in spec_text and "scipy" in spec_text  # explicit excludes


def test_release_workflow_has_required_pieces():
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for needle in ("permissions:", "contents: write", "scripts/check_version.py",
                   "check_licenses.py", "make_icons.py", "pyinstaller packaging/gridlock.spec",
                   "--smoke-test", "codesign --verify", "ditto -c -k --keepParent",
                   "SHA256SUMS.txt", "windows-2022", "macos-15"):
        assert needle in text, needle
