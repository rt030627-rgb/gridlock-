"""Headless smoke test for the packaged desktop app (A-19 P0).

Runs the real server (same app factory, real socket, real HTTP) without opening
a window and walks the studio's critical path:

1. ``GET /`` returns 200 and serves the bundled shell;
2. ``POST /api/session/exchange`` with the boot token returns a session cookie;
3. a sample PNG is uploaded via multipart ``POST /api/projects/{pid}/image``
   and Stage A completes (result has ``size`` / ``idx_b64``);
4. ``POST /api/projects/{pid}/export?format=png`` returns a real Indexed PNG.

The outcome is written to ``result_path`` and the process exit code is 0 on
success, 1 on any failure.
"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


def _sample_png() -> bytes:
    from PIL import Image

    scale, cols, rows = 4, 8, 6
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


def run_smoke_test(result_path: str | Path, *, timeout_s: float = 120.0) -> int:
    from .app import create_app, default_static_dir, _bind_socket
    from .security import Security

    result: dict[str, Any] = {"ok": False, "steps": {}, "errors": []}
    out_path = Path(result_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    import uvicorn

    server = None
    thread = None
    sock = None
    tmpdir = tempfile.TemporaryDirectory(prefix="gridlock_smoke_")
    # Hard watchdog: a frozen build must never hang CI. If the smoke run has not
    # finished after timeout_s + 30 s, write a failure result and exit 1.
    import os as _os
    import threading as _threading

    def _watchdog() -> None:
        result["ok"] = False
        result["errors"].append(f"watchdog timeout after {timeout_s + 30:.0f}s")
        try:
            out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        _os._exit(1)

    _wd = _threading.Timer(timeout_s + 30.0, _watchdog)
    _wd.daemon = True
    _wd.start()
    try:
        host = "127.0.0.1"
        sock, port = _bind_socket(host, 0)
        sec = Security(port)
        app = create_app(Path(tmpdir.name) / "projects", sec, default_static_dir())
        config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=None)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = time.time() + 10.0
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("server did not start within 10s")
        result["port"] = port

        base = f"http://{host}:{port}"
        origin = {"Origin": base}
        # stdlib-only HTTP client: the frozen app bundle has no httpx, and a
        # proxy-free opener talks to 127.0.0.1 directly (ambient HTTP_PROXY
        # would otherwise break loopback requests).
        import urllib.request as _url

        opener = _url.build_opener(_url.ProxyHandler({}), _url.HTTPCookieProcessor())
        opener.addheaders = []

        def _req(method: str, path: str, *, body: bytes | None = None,
                 headers: dict | None = None, timeout: float = 60.0):
            req = _url.Request(base + path, data=body, method=method)
            for k, v in {**(headers or {})}.items():
                req.add_header(k, v)
            try:
                with opener.open(req, timeout=timeout) as r:
                    return r.status, bytes(r.read()), {k.lower(): v for k, v in r.headers.items()}
            except _url.HTTPError as e:
                raw = e.read() if hasattr(e, "read") else b""
                return e.code, raw, {k.lower(): v for k, v in e.headers.items()}

        def _json(body: dict) -> bytes:
            return json.dumps(body).encode("utf-8")

        def _multipart(field: str, filename: str, data: bytes, ctype: str) -> tuple[bytes, str]:
            boundary = "----gridlock-smoke-boundary"
            head = (f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                    f"Content-Type: {ctype}\r\n\r\n").encode()
            tail = f"\r\n--{boundary}--\r\n".encode()
            return head + data + tail, f"multipart/form-data; boundary={boundary}"

        # 1. static shell
        st, body, _h = _req("GET", "/")
        result["steps"]["static"] = {"status": st, "bytes": len(body)}
        if st != 200 or b"<html" not in body.lower():
            raise RuntimeError(f"GET / -> {st}")

        # 2. session exchange
        st, _b, _h = _req("POST", "/api/session/exchange", body=_json({"token": sec.boot_token}),
                          headers={**origin, "Content-Type": "application/json"})
        result["steps"]["exchange"] = {"status": st}
        if st != 200:
            raise RuntimeError(f"exchange -> {st}")

        # 3. upload + Stage A
        st, _b, _h = _req("POST", "/api/projects", body=_json({"id": "smoke"}),
                          headers={**origin, "Content-Type": "application/json"})
        if st != 200:
            raise RuntimeError(f"create project -> {st}")
        png = _sample_png()
        mp, mp_ctype = _multipart("file", "smoke.png", png, "image/png")
        st, body, hdr = _req("POST", "/api/projects/smoke/image", body=mp,
                             headers={**origin, "Content-Type": mp_ctype})
        if st != 200:
            raise RuntimeError(f"upload -> {st}: {body[:200]!r}")
        j = json.loads(body)
        result["steps"]["upload"] = {"status": st, "size": j.get("size"),
                                     "candidates": len(j.get("candidates") or [])}
        if not j.get("size") or not j.get("idx_b64"):
            raise RuntimeError("Stage A result missing size/idx_b64")
        etag = hdr.get("etag") or f'"{j.get("revision", 1)}"'

        # 4. export png
        st, body, _h = _req("POST", "/api/projects/smoke/export?format=png",
                            headers={**origin, "if-match": etag})
        result["steps"]["export"] = {"status": st, "bytes": len(body)}
        if st != 200 or not body.startswith(b"\x89PNG"):
            raise RuntimeError(f"export png -> {st}")
        result["ok"] = True
    except Exception as e:  # report any failure into the JSON result
        result["errors"].append(f"{type(e).__name__}: {e}")
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=3.0)
            if thread.is_alive() and server is not None:
                server.force_exit = True
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        tmpdir.cleanup()
        try:
            out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        try:
            _wd.cancel()
        except Exception:
            pass
    return 0 if result["ok"] else 1
