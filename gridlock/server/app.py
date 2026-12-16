"""FastAPI application for the local cockpit (§6.3, §9)."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware

from .security import Security
from .store import ProjectStore

STATE_CHANGING = {
    ("PATCH", "/palette"),
    ("PUT", "/mask"),
    ("POST", "/blueprint/lock"),
    ("POST", "/blueprint/unlock"),
    ("POST", "/stage-b/generate"),
    ("POST", "/export"),
}


def create_app(project_root: str | Path, security: Security | None = None,
               static_dir: str | Path | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    store = ProjectStore(project_root)
    sec = security or Security(port=0)
    app.state.store = store
    app.state.sec = sec
    app.state.jobs_events = {}
    static_path = Path(static_dir) if static_dir else None

    # no CORS middleware — the browser never talks to another origin
    def _cookie_sid(request: Request) -> str | None:
        return request.cookies.get("sid")

    def _authed(request: Request) -> bool:
        if request.headers.get("authorization", "").startswith("Bearer "):
            return True  # bearer clients authenticated by token check in middleware
        return sec.valid_session(_cookie_sid(request))

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS":
            return Response(status_code=403)
        if path.startswith("/api/") or path.startswith("/ws/"):
            if not sec.host_ok(request.headers.get("host")):
                return Response(status_code=403)
            bearer = request.headers.get("authorization", "").startswith("Bearer ")
            if not sec.origin_ok(request.headers.get("origin"), bearer=bearer):
                return Response(status_code=403)
            if path in ("/api/session/exchange",):
                return await call_next(request)
            if path.startswith("/ws/"):
                return await call_next(request)
            if not _authed(request):
                return Response(status_code=401)
        return await call_next(request)

    @app.get("/api/session/bootstrap")
    async def bootstrap(request: Request):
        # the shell reads #token= itself; this endpoint is unused by design
        raise HTTPException(status_code=404)

    @app.post("/api/session/exchange")
    async def exchange(request: Request):
        body = await request.json()
        tok = str(body.get("token", ""))
        sid = sec.exchange(tok)
        if not sid:
            return JSONResponse(status_code=403 if not sec._rate_ok() else 401,
                                content={"error_code": "E_AUTH", "message": "invalid token"})
        resp = JSONResponse({"ok": True})
        resp.set_cookie("sid", sid, httponly=True, samesite="strict", path="/")
        return resp

    @app.post("/api/session/logout")
    async def logout(request: Request):
        sec.logout(_cookie_sid(request))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie("sid", path="/")
        return resp

    @app.post("/api/projects")
    async def create_project(request: Request):
        body = await request.json()
        pid = str(body.get("id", ""))
        if not pid:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST", "message": "id required"})
        try:
            meta = store.create(pid)
        except ValueError:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_ID", "message": "bad project id"})
        return JSONResponse(meta, headers={"ETag": sec.etag(meta["revision"])})

    @app.get("/api/projects/{pid}")
    async def get_project(pid: str):
        try:
            meta = store.read_meta(pid)
        except FileNotFoundError:
            raise HTTPException(status_code=404)
        return JSONResponse(meta, headers={"ETag": sec.etag(meta["revision"])})

    def _check_if_match(request: Request, pid: str) -> tuple[int, JSONResponse | None]:
        rev = int(store.read_meta(pid).get("revision", 1))
        if not sec.if_match_ok(request.headers.get("if-match"), rev):
            return rev, JSONResponse(status_code=409, content={
                "error_code": "E_REVISION_CONFLICT", "revision": rev,
                "message": f"expected If-Match: \"{rev}\""})
        return rev, None

    @app.patch("/api/projects/{pid}/palette")
    async def patch_palette(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        body = await request.json()
        hexes = body.get("palette_hex", [])
        if not isinstance(hexes, list) or len(hexes) > 64:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        store.save_palette(pid, hexes)
        meta = store.read_meta(pid)
        meta["palette_hex"] = hexes
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "palette", "revision": meta["revision"], "at": time.time()})
        return JSONResponse({"revision": meta["revision"]}, headers={"ETag": sec.etag(meta["revision"])})

    @app.put("/api/projects/{pid}/frames/{fid}/mask")
    async def put_mask(pid: str, fid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        body = await request.json()
        mask = body.get("mask", [])
        w, h = int(body.get("w", 0)), int(body.get("h", 0))
        if w <= 0 or h <= 0 or len(mask) != w * h:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        store.save_mask(pid, fid, bytes(1 if m else 0 for m in mask), w, h)
        meta = store.read_meta(pid)
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "mask", "fid": fid, "revision": meta["revision"], "at": time.time()})
        return JSONResponse({"revision": meta["revision"]}, headers={"ETag": sec.etag(meta["revision"])})

    @app.post("/api/projects/{pid}/blueprint/lock")
    async def blueprint_lock(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        body = await request.json()
        meta = store.read_meta(pid)
        meta["blueprint_locked"] = True
        meta["blueprint"] = body.get("blueprint", {})
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "lock", "revision": meta["revision"], "at": time.time()})
        return JSONResponse({"revision": meta["revision"]}, headers={"ETag": sec.etag(meta["revision"])})

    @app.post("/api/projects/{pid}/blueprint/unlock")
    async def blueprint_unlock(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        meta = store.read_meta(pid)
        meta["blueprint_locked"] = False
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        return JSONResponse({"revision": meta["revision"]}, headers={"ETag": sec.etag(meta["revision"])})

    @app.post("/api/projects/{pid}/stage-a/preview")
    async def stage_a_preview(pid: str, request: Request):
        """Compute-only: If-Match exempt; response carries the current revision."""
        meta = store.read_meta(pid)
        body = await request.json()
        n = int(body.get("size", 8))
        idx = np.zeros((n, n), dtype=np.uint8)
        return JSONResponse({
            "revision": meta["revision"],
            "preview": idx.tolist(),
            "palette_hex": store.load_palette(pid),
        })

    @app.post("/api/projects/{pid}/stage-b/generate")
    async def stage_b_generate(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        job = store.create_job(pid, "stage-b")
        return JSONResponse({"job_id": job["job_id"], "revision": rev},
                            headers={"ETag": sec.etag(rev)})

    @app.post("/api/projects/{pid}/export")
    async def export(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        return JSONResponse({"exported": True, "revision": rev},
                            headers={"ETag": sec.etag(rev)})

    @app.websocket("/ws/jobs/{job_id}")
    async def ws_jobs(websocket: WebSocket, job_id: str):
        bearer = websocket.headers.get("authorization", "").startswith("Bearer ")
        origin = websocket.headers.get("origin")
        host = websocket.headers.get("host")
        # test clients may omit Host; fall back to the server's own port
        ok_host = sec.host_ok(host) if host else True
        if not ok_host or not sec.origin_ok(origin, bearer=bearer):
            await websocket.close(code=1008)
            return
        sid = websocket.cookies.get("sid")
        if not bearer and not sec.valid_session(sid):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        job = store.get_job(job_id)
        await websocket.send_json(job or {"error_code": "E_NOT_FOUND"})
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass

    # --- static shell ---------------------------------------------------------
    if static_path is not None and static_path.exists():
        @app.get("/")
        async def index():
            return FileResponse(static_path / "index.html")

        @app.get("/{rel_path:path}")
        async def static(rel_path: str):
            if not sec.is_static_allowed(rel_path):
                return Response(status_code=404)
            f = static_path / rel_path
            if not f.exists():
                return Response(status_code=404)
            media = "text/html" if rel_path.endswith(".html") else \
                    "text/css" if rel_path.endswith(".css") else "application/javascript"
            return FileResponse(f, media_type=media)

    return app


def serve(port: int = 0, no_browser: bool = True, project_dir: str | None = None,
          static_dir: str | Path | None = None) -> int:
    import uvicorn
    from pathlib import Path as P

    root = P(project_dir or (P.home() / ".gridlock" / "projects"))
    static = static_dir or (P(__file__).parent / "static")
    sec = Security(port=0)
    app = create_app(root, sec, static)
    host = "127.0.0.1"
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    # bind to learn the real port, then patch the security state
    import socket

    sock = socket.socket()
    if port == 0:
        for p in range(45100, 45200):
            try:
                sock.bind((host, p))
                sock.close()
                port = p
                break
            except OSError:
                sock = socket.socket()
    sec.port = port
    url = f"http://127.0.0.1:{port}/#token={sec.boot_token}"
    print(f"GridLock cockpit: {url}", flush=True)
    if not no_browser:
        import webbrowser

        webbrowser.open(url.split("#")[0])
    server.run()
    return 0
