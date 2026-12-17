"""Studio stress test (v0.2.5 Step 4).

Runs the real server (uvicorn, real socket, real HTTP) and hammers the studio
endpoints the way the UI does:

  * 50 uploads, mixed sizes from 32 px to 4K UHD (3840x2160)
  * 100 preview round-trips (slider / palette-size / mode changes)
  * 20 exports (1x / 4x / 8x; png / gpl / aseprite_json / zip)

After the run it checks the two budgets this step asks for:
  * process RSS growth < 20 MB (VmRSS before the workload vs after)
  * open file descriptor leak == 0 (counted before / after the workload)

Usage:  python3 scripts/stress_studio.py [--out reports/stress_studio.json]
Exit code 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

RSS_BUDGET_MB = 20.0
FD_LEAK_BUDGET = 0


def _save(path: str, result: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _rss_mb() -> float:
    with open("/proc/self/status", encoding="utf-8") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024.0
    return 0.0


def _fd_count() -> int:
    return len(os.listdir("/proc/self/fd"))


def _png(cols: int, rows: int, scale: int, seed: int) -> bytes:
    """Pixel-art test image: `cols` x `rows` logical cells, each `scale` px.

    Cells are painted in 6x6 blocks like real sprite art (a purely random
    per-pixel grid is not what the studio is for: its top-3 candidates are all
    wrong and clean_topology's invariant check takes minutes).
    """
    from PIL import Image

    rng = np.random.default_rng(seed)
    grid = np.zeros((rows, cols), dtype=np.uint8)
    bh, bw = max(1, rows // 6), max(1, cols // 6)
    for by in range(0, rows, bh):
        for bx in range(0, cols, bw):
            grid[by:by + bh, bx:bx + bw] = rng.integers(1, 6)
    pal = np.array([[0, 0, 0], [220, 60, 60], [60, 220, 90], [60, 110, 220],
                    [220, 200, 60], [140, 70, 200]], dtype=np.uint8)
    big = np.kron(pal[grid], np.ones((scale, scale, 1), dtype=np.uint8))
    im = Image.fromarray(big, "RGB")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


# (cols, rows, scale) -> pixel size: 32 -> 128 -> 512 -> 2048 -> 4K (3840x2160)
# Weighted mix for 50 uploads: mostly small/medium, a few large, one 4K.
# A 4K upload runs Stage A three times (top-3 candidates) and takes ~3 min on
# this 1.5-core VM, so it appears once in the 50-upload mix.
SIZES_50 = (
    [(32, 32, 1)] * 20 +
    [(64, 32, 2)] * 15 +
    [(128, 128, 4)] * 11 +
    [(256, 256, 8)] * 3 +
    [(480, 270, 8)] * 1
)
# pids used for the preview/export hammering: the 20 tiny 32px projects, so
# 100 preview round-trips stay inside one stress run
CHEAP_PIDS = 20


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "reports", "stress_studio.json"))
    ap.add_argument("--uploads", type=int, default=50)
    ap.add_argument("--previews", type=int, default=100)
    ap.add_argument("--exports", type=int, default=20)
    args = ap.parse_args()

    import tempfile
    import uvicorn
    from gridlock.server.app import create_app, default_static_dir, _bind_socket
    from gridlock.server.security import Security

    tmpdir = tempfile.TemporaryDirectory(prefix="gridlock_stress_")
    result: dict = {"ok": False, "steps": {}, "checks": {}, "errors": []}
    server = None
    thread = None
    sock = None

    try:
        host = "127.0.0.1"
        sock, port = _bind_socket(host, 0)
        sec = Security(port)
        app = create_app(os.path.join(tmpdir.name, "projects"), sec, default_static_dir())
        config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=None)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = time.time() + 15.0
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("server did not start")

        base = f"http://{host}:{port}"
        origin = {"Origin": base}
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())

        def req(method: str, path: str, *, body: bytes | None = None,
                headers: dict | None = None, timeout: float = 600.0):
            r = urllib.request.Request(base + path, data=body, method=method)
            for k, v in (headers or {}).items():
                r.add_header(k, v)
            try:
                with opener.open(r, timeout=timeout) as resp:
                    return resp.status, resp.read(), {k.lower(): v for k, v in resp.headers.items()}
            except urllib.error.HTTPError as e:
                return e.code, e.read(), {k.lower(): v for k, v in e.headers.items()}

        def jbody(obj: dict) -> bytes:
            return json.dumps(obj).encode("utf-8")

        def multipart(filename: str, data: bytes) -> tuple[bytes, str]:
            b = "----gridlock-stress-boundary"
            head = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; "
                    f"filename=\"{filename}\"\r\nContent-Type: image/png\r\n\r\n").encode("utf-8")
            tail = f"\r\n--{b}--\r\n".encode("utf-8")
            return head + data + tail, f"multipart/form-data; boundary={b}"

        # session exchange
        st, _, _ = req("POST", "/api/session/exchange", body=jbody({"token": sec.boot_token}),
                       headers={**origin, "Content-Type": "application/json"})
        if st != 200:
            raise RuntimeError(f"exchange -> {st}")

        # warm one request path so lazy imports/threads are already allocated
        st, _, _ = req("POST", "/api/projects", body=jbody({"id": "warm"}),
                       headers={**origin, "Content-Type": "application/json"})
        if st != 200:
            raise RuntimeError(f"create warm -> {st}")
        mp, ctype = multipart("warm.png", _png(32, 32, 1, 7))
        st, _, _ = req("POST", "/api/projects/warm/image", body=mp,
                       headers={**origin, "Content-Type": ctype})
        if st != 200:
            raise RuntimeError(f"warm upload -> {st}")

        rss_base = _rss_mb()
        fd_base = _fd_count()

        # ---- uploads --------------------------------------------------------
        upload_times = []
        for i in range(args.uploads):
            cols, rows, scale = SIZES_50[i % len(SIZES_50)]
            pid = f"s{i:02d}"
            st, _, _ = req("POST", "/api/projects", body=jbody({"id": pid}),
                           headers={**origin, "Content-Type": "application/json"})
            if st != 200:
                raise RuntimeError(f"create {pid} -> {st}")
            png = _png(cols, rows, scale, seed=1000 + i)
            mp, ctype = multipart(f"img{i}.png", png)
            t0 = time.perf_counter()
            st, body, _ = req("POST", f"/api/projects/{pid}/image", body=mp,
                              headers={**origin, "Content-Type": ctype})
            upload_times.append(round(time.perf_counter() - t0, 2))
            if st != 200:
                raise RuntimeError(f"upload {i} -> {st}: {body[:200]!r}")
        result["steps"]["uploads"] = {"count": args.uploads,
                                       "total_s": round(sum(upload_times), 1),
                                       "max_s": max(upload_times), "min_s": min(upload_times)}
        _save(args.out, result)

        # ---- previews -------------------------------------------------------
        preview_times = []
        for i in range(args.previews):
            pid = f"s{i % min(CHEAP_PIDS, args.uploads):02d}"
            mode = "pixelize" if i % 5 == 4 else "snap"
            payload = {"mode": mode}
            if mode == "pixelize":
                payload["target_size"] = 24
            else:
                payload["palette_size"] = (8, 16, 32)[i % 3]
                payload["phase_dx"] = 0.25 if i % 2 else -0.25
            t0 = time.perf_counter()
            st, body, _ = req("POST", f"/api/projects/{pid}/stage-a/preview",
                              body=jbody(payload), headers={**origin, "Content-Type": "application/json"})
            preview_times.append(round(time.perf_counter() - t0, 3))
            if st != 200:
                raise RuntimeError(f"preview {i} -> {st}: {body[:200]!r}")
        result["steps"]["previews"] = {"count": args.previews,
                                        "total_s": round(sum(preview_times), 1),
                                        "max_s": max(preview_times)}
        _save(args.out, result)

        # ---- exports (1x / 4x / 8x) ----------------------------------------
        fmts = ["png", "gpl", "aseprite_json", "zip"]
        exp_bytes = 0
        for i in range(args.exports):
            pid = f"s{i % min(CHEAP_PIDS, args.uploads):02d}"
            fmt = fmts[i % 4]
            scale = (1, 4, 8)[(i // 4) % 3]
            st, body, _ = req("POST", f"/api/projects/{pid}/export?format={fmt}&scale={scale}",
                              headers={**origin, "if-match": "\"1\""})
            if st != 200:
                raise RuntimeError(f"export {i} -> {st}: {body[:200]!r}")
            exp_bytes += len(body)
        result["steps"]["exports"] = {"count": args.exports, "bytes": exp_bytes}
        _save(args.out, result)

        # ---- budgets --------------------------------------------------------
        # let the server close any finished response sockets before counting
        time.sleep(0.5)
        rss_after = _rss_mb()
        fd_after = _fd_count()
        try:
            result["checks"]["fd_list"] = sorted(os.listdir("/proc/self/fd"))
            result["checks"]["fd_targets"] = {
                fd: os.readlink(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd")
            }
        except OSError:
            pass
        rss_growth = round(rss_after - rss_base, 1)
        fd_leak = fd_after - fd_base
        result["checks"] = {
            "rss_base_mb": round(rss_base, 1),
            "rss_after_mb": round(rss_after, 1),
            "rss_growth_mb": rss_growth,
            "rss_budget_mb": RSS_BUDGET_MB,
            "rss_ok": rss_growth < RSS_BUDGET_MB,
            "fd_base": fd_base,
            "fd_after": fd_after,
            "fd_leak": fd_leak,
            "fd_ok": fd_leak <= FD_LEAK_BUDGET,
        }
        result["ok"] = bool(result["checks"]["rss_ok"] and result["checks"]["fd_ok"])
    except Exception as e:  # report and exit non-zero
        result["errors"].append(f"{type(e).__name__}: {e}")
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=5.0)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        tmpdir.cleanup()

    _save(args.out, result)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
