"""FastAPI application for the local cockpit (§6.3, §9)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import JSONResponse, FileResponse

from .security import Security
from ..filename_safety import content_disposition
from .store import ProjectStore
from . import sheet as sheet_mod
from . import studio


def default_static_dir() -> Path:
    """Locate the bundled static shell, including a PyInstaller one-file build.

    A-18: in a ``--onefile`` bundle ``gridlock/server/static`` lives under
    ``sys._MEIPASS``; check that first so v0.2.0 standalone builds find the UI.
    """
    import sys

    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "gridlock" / "server" / "static")
        candidates.append(Path(meipass) / "static")
    candidates.append(Path(__file__).resolve().parent / "static")
    for c in candidates:
        if (c / "index.html").exists():
            return c
    return candidates[-1]


from .errors import UPLOAD_ERRORS, upload_error_body  # noqa: E402,F401  (v0.5.9 shared)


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
            # A-17: §9.1 limits the Origin check to state-changing requests and WS
            # handshakes. Browsers do not send Origin on same-origin GET/HEAD, so
            # the studio's GET /api/projects/{pid} would otherwise get 403.
            if request.method not in ("GET", "HEAD"):
                if not sec.origin_ok(request.headers.get("origin"), bearer=bearer):
                    return Response(status_code=403)
            elif request.headers.get("origin") is not None:
                if not sec.origin_ok(request.headers.get("origin"), bearer=bearer):
                    return Response(status_code=403)
            if path in ("/api/session/exchange",):
                return await call_next(request)
            if path.startswith("/ws/"):
                return await call_next(request)
            if not _authed(request):
                return Response(status_code=401)
        return await call_next(request)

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
        # v0.4.1: per-frame palette — a PATCH on frame f1 never touches frame 0
        fid = str(body.get("frame_id") or request.query_params.get("frame_id") or "0")
        from . import frames as frames_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        if fid == "0":
            store.save_palette(pid, hexes)
        else:
            st = frames_mod.load_state(store, pid, fid)
            if st is None:
                raise HTTPException(status_code=404)
            frames_mod.set_edited_palette(store, pid, fid, hexes, st)
            frames_mod.save_state(store, pid, fid, st)
        meta = store.read_meta(pid)
        meta["palette_hex"] = hexes
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "palette", "fid": fid, "revision": meta["revision"],
                                 "at": time.time()})
        return JSONResponse({"revision": meta["revision"], "frame_id": fid},
                            headers={"ETag": sec.etag(meta["revision"])})

    @app.put("/api/projects/{pid}/frames/{fid}/mask")
    async def put_mask(pid: str, fid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        from . import sheet as sheet_mod

        if not sheet_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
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

    # --- v0.3.0 Step 3: multi-frame sheet workflow -----------------------------
    @app.get("/api/projects/{pid}/sheet")
    async def sheet_get(pid: str):
        try:
            store.read_meta(pid)
        except (FileNotFoundError, ValueError):
            raise HTTPException(status_code=404)
        return JSONResponse(sheet_mod.sheet_summary(store, pid))

    @app.post("/api/projects/{pid}/sheet/frames")
    async def sheet_add_frames(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        from ..preprocess import InputError, MAX_FILE_BYTES

        try:
            form = await request.form()
        except Exception as e:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": str(e)[:200]})
        ups = form.getlist("files") or form.getlist("file")
        if not ups:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "files field required"})
        files = []
        for up in ups:
            data = await up.read()
            if len(data) > MAX_FILE_BYTES:
                return JSONResponse(status_code=413, content=upload_error_body("E_INPUT_TOO_LARGE"))
            if not data:
                continue
            files.append((data, getattr(up, "filename", None) or "frame.png",
                          getattr(up, "content_type", None) or "image/png"))
        import asyncio

        from . import compute as compute_mod

        # v0.4.5: mode=pixelize&target_size=N → frames added by the one-click
        # Pixelize retry run the aspect-kept Pixelize pipeline instead of Snap
        add_mode = request.query_params.get("mode", "snap")
        if add_mode not in ("snap", "pixelize"):
            add_mode = "snap"
        try:
            add_ts = int(request.query_params["target_size"]) if request.query_params.get("target_size") else None
        except ValueError:
            add_ts = None
        add_force_snap = request.query_params.get("force_snap") in ("1", "true", "yes")
        add_kw = {"force_snap": True} if add_force_snap else {}
        job = await asyncio.to_thread(
            compute_mod.run, pid, "add-frames",
            lambda ev: sheet_mod.add_frames(store, pid, files, cancel_event=ev,
                                            mode=add_mode, target_size=add_ts, **add_kw),
            job_id=request.query_params.get("job_id"))
        if job["status"] == "cancelled":
            return JSONResponse(status_code=409, content={
                "error_code": "E_CANCELLED", "job_id": job["job_id"],
                "message": "작업을 취소했어요."})
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            return JSONResponse(status_code=400, content=upload_error_body(code, job.get("error") or "",
                                                                           budget=job.get("budget")))
        out = dict(job["result"])
        out["job_id"] = job["job_id"]
        meta = store.read_meta(pid)
        rev2 = int(meta.get("revision", 1)) + 1
        meta["revision"] = rev2
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "sheet_frames", "revision": rev2, "at": time.time()})
        return JSONResponse({**out, "revision": rev2}, headers={"ETag": sec.etag(rev2)})

    @app.get("/api/projects/{pid}/sheet/frames/{fid}")
    async def sheet_frame_get(pid: str, fid: str):
        payload = sheet_mod.frame_payload(store, pid, fid)
        if payload is None:
            raise HTTPException(status_code=404)
        return JSONResponse(payload)

    @app.delete("/api/projects/{pid}/sheet/frames/{fid}")
    async def sheet_frame_delete(pid: str, fid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        if fid == "0":
            return JSONResponse(status_code=400, content={"error_code": "E_CANNOT_DELETE_MAIN"})
        try:
            ok = sheet_mod.delete_frame(store, pid, fid)
        except ValueError as e:
            return JSONResponse(status_code=409, content={"error_code": str(e)[:60]})
        if not ok:
            raise HTTPException(status_code=404)
        meta = store.read_meta(pid)
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        return JSONResponse({"revision": rev + 1, "frames": sheet_mod.sheet_summary(store, pid)["frames"]},
                            headers={"ETag": sec.etag(rev + 1)})

    @app.post("/api/projects/{pid}/sheet/order")
    async def sheet_reorder(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        body = await request.json()
        order = body.get("order", [])
        if not isinstance(order, list):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        try:
            new = sheet_mod.reorder_frames(store, pid, [str(x) for x in order])
        except ValueError as e:
            return JSONResponse(status_code=409, content={"error_code": str(e)[:60]})
        meta = store.read_meta(pid)
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        return JSONResponse({"revision": rev + 1, "order": new},
                            headers={"ETag": sec.etag(rev + 1)})

    @app.post("/api/projects/{pid}/sheet/apply-lock")
    async def sheet_apply_lock(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        try:
            raw = await request.body()
            body = json.loads(raw) if raw else {}
        except Exception:
            body = {}
        pal = body.get("palette_hex") if isinstance(body, dict) else None
        try:
            job = sheet_mod.start_apply_lock(store, pid, pal)
        except ValueError as e:
            code = str(e)[:60]
            status = 409 if code == "E_LOCK_RUNNING" else 400
            return JSONResponse(status_code=status, content={"error_code": code})
        return JSONResponse({"job_id": job["job_id"], "total": job["total"],
                             "revision": rev}, headers={"ETag": sec.etag(rev)})

    def _any_job(job_id: str):
        j = sheet_mod.get_job(job_id)
        if j is not None:
            return j, "sheet"
        from . import compute as compute_mod

        j = compute_mod.get_job(job_id)
        return (j, "compute") if j is not None else (None, None)

    @app.get("/api/projects/{pid}/jobs/{job_id}")
    async def sheet_job_get(pid: str, job_id: str):
        j, _src = _any_job(job_id)
        if j is None or j.get("project_id") != pid:
            raise HTTPException(status_code=404)
        return JSONResponse(j)

    @app.post("/api/projects/{pid}/jobs/{job_id}/cancel")
    async def sheet_job_cancel(pid: str, job_id: str, request: Request):
        from . import compute as compute_mod

        j, src = _any_job(job_id)
        if j is None or j.get("project_id") != pid:
            raise HTTPException(status_code=404)
        ok = sheet_mod.cancel_job(job_id) if src == "sheet" else compute_mod.cancel_job(job_id)
        j2, _ = _any_job(job_id)
        return JSONResponse({"cancel_requested": ok, **(j2 or {})})

    @app.post("/api/projects/{pid}/sheet/export")
    async def sheet_export(pid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        scale_raw = request.query_params.get("scale", "1")
        if scale_raw not in ("1", "4", "8"):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_SCALE",
                                                          "message": "scale must be 1, 4 or 8"})
        scale = int(scale_raw)
        atlas_mode = request.query_params.get("atlas_palette_mode", "shared")
        if atlas_mode not in sheet_mod.ATLAS_PALETTE_MODES:
            return JSONResponse(status_code=400, content={
                "error_code": "E_BAD_ATLAS_PALETTE_MODE",
                "message": "atlas_palette_mode must be shared, per_frame or shared_order"})
        lock_grid = request.query_params.get("lock_grid") in ("1", "true", "yes")
        try:
            data, fname = sheet_mod.sheet_export_bytes(store, pid, scale,
                                                       atlas_palette_mode=atlas_mode,
                                                       lock_grid=lock_grid)
        except ValueError as e:
            code = str(e)[:60]
            status = 413 if code == "E_EXPORT_TOO_LARGE" else 400
            return JSONResponse(status_code=status, content={"error_code": code,
                                                             "message": str(e)[:200]})
        store.save_exported(pid, fname, data)
        store.append_event(pid, {"type": "sheet_export", "scale": scale,
                                 "atlas_palette_mode": atlas_mode,
                                 "lock_grid": bool(lock_grid), "at": time.time()})
        return Response(content=data, media_type="application/zip", headers={
            "Content-Disposition": content_disposition(fname),
            "ETag": sec.etag(rev)})

    # --- A-17 studio: upload / preview / export / source ------------------------
    @app.post("/api/projects/{pid}/image")
    async def upload_image(pid: str, request: Request):
        """Upload the source image (multipart 'file' or raw body) and run Stage A."""
        from ..preprocess import InputError, MAX_FILE_BYTES

        ctype = request.headers.get("content-type", "")
        filename, mime = "upload.png", ctype.split(";")[0] or "application/octet-stream"
        qs = request.query_params
        try:
            if ctype.startswith("multipart/form-data"):
                form = await request.form()
                up = form.get("file")
                if up is None:
                    return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                                  "message": "file field required"})
                filename = getattr(up, "filename", None) or filename
                mime = getattr(up, "content_type", None) or mime
                data = await up.read()
            else:
                data = await request.body()
        except Exception as e:  # malformed multipart
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": str(e)[:200]})
        if len(data) > MAX_FILE_BYTES:
            return JSONResponse(status_code=413, content=upload_error_body("E_INPUT_TOO_LARGE"))
        if not data:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "빈 파일이에요."})
        try:
            ps = int(qs["palette_size"]) if qs.get("palette_size") else None
        except ValueError:
            ps = None
        try:
            orph = float(qs.get("orphan_max_delta_e", 0.15))
        except ValueError:
            orph = 0.15
        up_mode = qs.get("mode", "snap")
        if up_mode not in ("snap", "pixelize"):
            up_mode = "snap"
        try:
            up_ts = int(qs["target_size"]) if qs.get("target_size") else None
        except ValueError:
            up_ts = None
        import asyncio

        from . import compute as compute_mod

        up_force_snap = qs.get("force_snap") in ("1", "true", "yes")
        up_kw = {"force_snap": True} if up_force_snap else {}
        job_id = qs.get("job_id")
        job = await asyncio.to_thread(
            compute_mod.run, pid, "upload",
            lambda ev: studio.handle_upload(store, pid, data, filename, mime,
                                            palette_size=ps, orphan_max_delta_e=orph,
                                            mode=up_mode, target_size=up_ts,
                                            cancel_event=ev, **up_kw),
            job_id=job_id)
        if job["status"] == "cancelled":
            return JSONResponse(status_code=409, content={
                "error_code": "E_CANCELLED", "job_id": job["job_id"],
                "message": "작업을 취소했어요."})
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            status = 413 if code == "E_INPUT_TOO_LARGE" else 400
            return JSONResponse(status_code=status,
                                content=upload_error_body(code, job.get("error") or "",
                                                          budget=job.get("budget")))
        res = dict(job["result"])
        res["job_id"] = job["job_id"]
        return JSONResponse(res)

    @app.get("/api/projects/{pid}/stage-a")
    async def stage_a_state(pid: str):
        try:
            state = store.load_stage_a(pid)
        except Exception:
            state = None
        if state is None:
            return JSONResponse(status_code=404, content={"error_code": "E_NOT_FOUND"})
        return JSONResponse({"revision": int(store.read_meta(pid).get("revision", 1)),
                             **studio.state_summary(state)})

    @app.get("/api/projects/{pid}/progress")
    async def stage_a_progress(pid: str):
        """v0.4.0: live Stage A step/% for the studio loading overlay (cheap poll)."""
        from . import progress as progress_mod

        return JSONResponse(progress_mod.get_progress(pid))

    @app.get("/api/projects/{pid}/frames/{fid}/source")
    async def frame_source(pid: str, fid: str):
        """v0.4.0: the original image of a sheet frame (fid 0 = main source)."""
        from . import sheet as sheet_mod

        if not sheet_mod.valid_fid(fid):
            raise HTTPException(status_code=404)
        if fid == "0":
            p = store.source_image_path(pid)
        else:
            p = sheet_mod.frame_source_path(store, pid, fid)
        if p is None or not p.exists():
            raise HTTPException(status_code=404)
        mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/webp"
        return FileResponse(p, media_type=mime, headers={"Cache-Control": "no-store"})

    @app.get("/api/projects/{pid}/source")
    async def source_image(pid: str):
        p = store.source_image_path(pid)
        if p is None:
            raise HTTPException(status_code=404)
        mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/webp"
        return FileResponse(p, media_type=mime)

    # --- v0.5.5: A0 HITL suggestion apply / ignore / undo -----------------------
    @app.post("/api/projects/{pid}/frames/{fid}/a0-suggestions/apply")
    async def a0_suggestion_apply(pid: str, fid: str, request: Request):
        """Apply one A0 suggestion (watermark / double bg / reflection): pushes the
        suggestion mask on this frame's undo stack, then re-renders the frame."""
        from . import frames as frames_mod
        from . import hitl as hitl_mod
        from . import studio as studio_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        body = await request.json()
        kind = str((body or {}).get("kind") or "")
        if kind not in hitl_mod.KINDS:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "unknown suggestion kind"})
        import asyncio

        from . import compute as compute_mod

        scope_raw = (body or {}).get("scope", 0)
        try:
            scope = int(scope_raw or 0)
        except (TypeError, ValueError):
            scope = 0
        if scope < 0 or scope > 16:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "scope out of range"})

        def _do(ev):
            entry = studio_mod.apply_a0_suggestion(store, pid, fid, kind, scope=scope)
            if entry is None:
                raise HTTPException(status_code=404)
            return _render_after_hitl(store, pid, fid, ev)

        job = await asyncio.to_thread(compute_mod.run, pid, "preview", _do, None, None, fid)
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            return JSONResponse(status_code=400,
                                content=upload_error_body(code, job.get("error") or "",
                                                          budget=job.get("budget")))
        return JSONResponse(job["result"])

    @app.post("/api/projects/{pid}/frames/{fid}/a0-suggestions/ignore")
    async def a0_suggestion_ignore(pid: str, fid: str, request: Request):
        """Remember that this frame's user dismissed one suggestion kind."""
        from . import frames as frames_mod
        from . import hitl as hitl_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        body = await request.json()
        kind = str((body or {}).get("kind") or "")
        if kind not in hitl_mod.KINDS:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        hitl_mod.add_ignored(store, pid, fid, kind)
        st = frames_mod.load_state(store, pid, fid)
        if st and isinstance(st.get("result"), dict):
            st["result"]["a0_suggestions"] = [
                s for s in (st["result"].get("a0_suggestions") or []) if s.get("kind") != kind
            ]
            frames_mod.save_state(store, pid, fid, st)
        return JSONResponse({"ignored": hitl_mod.load(store, pid, fid).get("ignored", []),
                             "frame_id": fid})

    @app.post("/api/projects/{pid}/frames/{fid}/a0-suggestions/undo")
    async def a0_suggestion_undo(pid: str, fid: str, request: Request):
        """Undo the last applied A0 suggestion (one Undo restores the frame)."""
        from . import frames as frames_mod
        from . import hitl as hitl_mod
        from . import studio as studio_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        if hitl_mod.undo_depth(store, pid, fid) == 0:
            return JSONResponse(status_code=409, content={"error_code": "E_NOTHING_TO_UNDO"})
        hitl_mod.pop_applied(store, pid, fid)
        import asyncio

        from . import compute as compute_mod

        job = await asyncio.to_thread(compute_mod.run, pid, "preview",
                                      lambda ev: _render_after_hitl(store, pid, fid, ev),
                                      None, None, fid)
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            return JSONResponse(status_code=400, content=upload_error_body(code, job.get("error") or ""))
        return JSONResponse(job["result"])

    @app.post("/api/projects/{pid}/frames/{fid}/a0-wand")
    async def a0_wand(pid: str, fid: str, request: Request):
        """v0.5.7: one-click background eraser — erase the 4-connected region
        around the clicked source pixel (OKLab ΔE <= 0.08), on the undo stack."""
        from . import frames as frames_mod
        from . import studio as studio_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        body = await request.json()
        body = body or {}
        try:
            x = int(body.get("x"))
            y = int(body.get("y"))
        except (TypeError, ValueError):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "x and y required"})
        try:
            de = float(body.get("delta_e", 0.08))
        except (TypeError, ValueError):
            de = 0.08
        if not (0.0 < de <= 0.5):
            de = 0.08
        st = frames_mod.load_state(store, pid, fid)
        src = frames_mod.source_path(store, pid, fid)
        img = (st or {}).get("image") or {}
        iw, ih = int(img.get("w") or 0), int(img.get("h") or 0)
        if st is None or src is None:
            return JSONResponse(status_code=404, content={"error_code": "E_NO_IMAGE"})
        if iw <= 0 or ih <= 0:
            # v0.5.7: a sheet frame's image dict may lack w/h — read the source
            from ..preprocess import load_rgba

            try:
                shp = load_rgba(src).shape
                ih, iw = int(shp[0]), int(shp[1])
            except Exception:
                iw = ih = 0
        if iw <= 0 or ih <= 0 or not (0 <= x < iw and 0 <= y < ih):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "coordinates outside the image"})
        import asyncio

        from . import compute as compute_mod

        def _do(ev):
            entry = studio_mod.apply_wand(store, pid, fid, x, y, de)
            if entry is None:
                return None
            return _render_after_hitl(store, pid, fid, ev)

        job = await asyncio.to_thread(compute_mod.run, pid, "preview", _do, None, None, fid)
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            return JSONResponse(status_code=400, content=upload_error_body(code, job.get("error") or ""))
        res = dict(job["result"])
        res["hitl_undo"] = int(res.get("hitl_undo", 0))
        return JSONResponse(res)

    def _render_after_hitl(store, pid: str, fid: str, ev):
        return studio.render_after_hitl(store, pid, fid, ev)

    @app.post("/api/projects/{pid}/stage-a/preview")
    async def stage_a_preview(pid: str, request: Request):
        """Compute-only: If-Match exempt; response carries the current revision.

        v0.4.1: body.frame_id selects the frame (default "0"); the computation
        runs in the caller's thread but writes state only for that frame.
        """
        body = await request.json()
        body = body or {}
        from ..cancel import BudgetExceeded
        from ..preprocess import InputError

        fid = str(body.get("frame_id") or request.query_params.get("frame_id") or "0")
        import asyncio

        from . import compute as compute_mod

        job = await asyncio.to_thread(
            compute_mod.run, pid, "preview",
            lambda ev: studio.handle_preview(store, pid, body, fid=fid, cancel_event=ev),
            job_id=body.get("job_id") or request.query_params.get("job_id"),
            scope=fid)
        # keep job_id visible to callers: the body may also carry "job_id_pre" for
        # cancel-before-start; the real id is in the response.
        if job["status"] == "cancelled":
            return JSONResponse(status_code=409, content={
                "error_code": "E_CANCELLED", "job_id": job["job_id"],
                "message": "작업을 취소했어요."})
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            return JSONResponse(status_code=400,
                                content=upload_error_body(code, job.get("error") or "",
                                                          budget=job.get("budget")))
        res = dict(job["result"])
        res["job_id"] = job["job_id"]
        return JSONResponse(res)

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
        fmt = request.query_params.get("format")
        if not fmt:
            try:
                raw = await request.body()
                body = json.loads(raw) if raw else {}
                fmt = body.get("format") if isinstance(body, dict) else None
            except Exception:
                fmt = None
        scale_raw = request.query_params.get("scale", "1")
        if scale_raw not in ("1", "4", "8"):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_SCALE",
                                                          "message": "scale must be 1, 4 or 8"})
        scale = int(scale_raw)
        if fmt:
            fid = str(request.query_params.get("frame_id") or "0")
            try:
                data, fname, media = studio.export_bytes(store, pid, str(fmt), scale=scale, fid=fid)
            except ValueError as e:
                return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                              "message": str(e)[:200]})
            store.save_exported(pid, fname, data)
            store.append_event(pid, {"type": "export", "format": fmt, "at": time.time()})
            return Response(content=data, media_type=media, headers={
                "Content-Disposition": content_disposition(fname),
                "ETag": sec.etag(rev)})
        store.append_event(pid, {"type": "export", "format": "json", "at": time.time()})
        return JSONResponse({"exported": True, "revision": rev},
                            headers={"ETag": sec.etag(rev)})

    # --- v2.0 Step 4: Parts Split (Beta) ------------------------------------
    @app.get("/api/projects/{pid}/frames/{fid}/parts")
    async def parts_get(pid: str, fid: str):
        from . import parts_state as parts_mod

        if not sheet_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        try:
            return JSONResponse(parts_mod.payload(store, pid, fid))
        except ValueError as e:
            return JSONResponse(status_code=400, content={"error_code": str(e)[:60],
                                                          "message": str(e)[:200]})

    @app.post("/api/projects/{pid}/frames/{fid}/parts/propose")
    async def parts_propose(pid: str, fid: str, request: Request):
        from . import parts_state as parts_mod

        rev, err = _check_if_match(request, pid)
        if err:
            return err
        if not sheet_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        raw = await request.body()
        body = json.loads(raw) if raw else {}
        if not isinstance(body, dict):
            body = {}
        try:
            out = parts_mod.propose(store, pid, fid, body)
        except ValueError as e:
            return JSONResponse(status_code=400, content={"error_code": str(e)[:60],
                                                          "message": str(e)[:200]})
        meta = store.read_meta(pid)
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "parts_propose", "fid": fid, "revision": meta["revision"],
                                 "count": out.get("count"), "at": time.time()})
        return JSONResponse({**out, "revision": meta["revision"]},
                            headers={"ETag": sec.etag(meta["revision"])})

    @app.post("/api/projects/{pid}/frames/{fid}/parts/edit")
    async def parts_edit(pid: str, fid: str, request: Request):
        from . import parts_state as parts_mod

        rev, err = _check_if_match(request, pid)
        if err:
            return err
        if not sheet_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        raw = await request.body()
        try:
            body = json.loads(raw) if raw else {}
        except Exception:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        if not isinstance(body, dict):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        op = str(body.get("op") or "")
        try:
            out = parts_mod.edit(store, pid, fid, op, body)
        except ValueError as e:
            code = str(e)[:60]
            status = 409 if code in ("E_NOTHING_TO_UNDO", "E_NOTHING_TO_REDO") else 400
            return JSONResponse(status_code=status, content={"error_code": code,
                                                             "message": str(e)[:200]})
        meta = store.read_meta(pid)
        meta["revision"] = rev + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "parts_edit", "fid": fid, "op": op,
                                 "revision": meta["revision"], "at": time.time()})
        return JSONResponse({**out, "revision": meta["revision"]},
                            headers={"ETag": sec.etag(meta["revision"])})

    @app.post("/api/projects/{pid}/frames/{fid}/parts/export")
    async def parts_export(pid: str, fid: str, request: Request):
        from . import parts_state as parts_mod

        rev, err = _check_if_match(request, pid)
        if err:
            return err
        if not sheet_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        fmt = request.query_params.get("format", "aseprite")
        if fmt not in ("aseprite", "zip"):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_PARTS_FORMAT",
                                                          "message": "format must be aseprite or zip"})
        try:
            if fmt == "aseprite":
                data, fname = parts_mod.export_aseprite(store, pid, fid)
                media = "application/octet-stream"
            else:
                data, fname = parts_mod.export_parts_zip(store, pid, fid)
                media = "application/zip"
        except ValueError as e:
            return JSONResponse(status_code=400, content={"error_code": str(e)[:60],
                                                          "message": str(e)[:200]})
        store.save_exported(pid, fname, data)
        store.append_event(pid, {"type": "parts_export", "fid": fid, "format": fmt, "at": time.time()})
        return Response(content=data, media_type=media, headers={
            "Content-Disposition": content_disposition(fname),
            "ETag": sec.etag(rev)})

    # --- v2.5 (2.0 Step 5): 3D face-mapping preview -----------------------------
    @app.get("/api/projects/{pid}/frames/{fid}/view3d")
    async def view3d_preview(pid: str, fid: str, request: Request):
        try:
            shape = request.query_params.get("shape", "cube")
            yaw = float(request.query_params.get("yaw", "0"))
            pitch = float(request.query_params.get("pitch", "20"))
            size = int(request.query_params.get("size", "256"))
        except ValueError:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        try:
            rgba, media = studio.view3d_render(store, pid, fid, shape=shape,
                                               yaw=yaw, pitch=pitch, size=size)
        except ValueError as e:
            code = str(e).split(":", 1)[0][:60] or "E_BAD_REQUEST"
            return JSONResponse(status_code=400, content={"error_code": code,
                                                          "message": str(e)[:200]})
        from PIL import Image

        buf = __import__("io").BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type=media)

    @app.get("/api/projects/{pid}/frames/{fid}/view3d/faces")
    async def view3d_faces_list(pid: str, fid: str):
        from . import frames as frames_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        return JSONResponse({"faces": studio.list_view3d_faces(store, pid, fid)})

    @app.post("/api/projects/{pid}/frames/{fid}/view3d/faces/{face}")
    async def view3d_face_upload(pid: str, fid: str, face: str, request: Request):
        """v2.5 re-check 9: upload one per-face texture (Stage A snap → 1× dots)."""
        import asyncio

        from ..cancel import BudgetExceeded
        from ..preprocess import InputError
        from . import frames as frames_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        data = await request.body()
        if not data:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST",
                                                          "message": "empty face image"})
        fname = request.query_params.get("filename")
        try:
            meta = await asyncio.to_thread(studio.save_view3d_face, store, pid, fid,
                                           face, data, fname)
        except InputError as e:
            return JSONResponse(status_code=400, content=upload_error_body(e.code, str(e)))
        except BudgetExceeded as e:
            return JSONResponse(status_code=400,
                                content=upload_error_body("E_DENSE_GRID_BUDGET", str(e),
                                                          budget=e.details()))
        return JSONResponse(meta)

    @app.delete("/api/projects/{pid}/frames/{fid}/view3d/faces/{face}")
    async def view3d_face_clear(pid: str, fid: str, face: str):
        from ..preprocess import InputError
        from . import frames as frames_mod

        if not frames_mod.valid_fid(fid):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_FRAME_ID"})
        try:
            removed = studio.clear_view3d_face(store, pid, fid, face)
        except InputError as e:
            return JSONResponse(status_code=400, content={"error_code": e.code,
                                                          "message": str(e)})
        return JSONResponse({"face": face, "removed": bool(removed)})

    @app.post("/api/projects/{pid}/frames/{fid}/view3d/export")
    async def view3d_export(pid: str, fid: str, request: Request):
        rev, err = _check_if_match(request, pid)
        if err:
            return err
        qs = request.query_params
        fmt = qs.get("format", "png")
        if fmt not in ("png", "gif", "obj"):
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_VIEW3D_FORMAT"})
        # v2.5 weekend check 3: parse errors used to surface a raw Python message
        # ("could not convert string to float: 'abc'") as the error_code.
        try:
            yaw_f = float(qs.get("yaw", "0"))
            pitch_f = float(qs.get("pitch", "20"))
            size_i = int(qs.get("size", "256"))
            frames_i = int(qs.get("frames", "24"))
            fps_f = float(qs.get("fps", "12"))
        except ValueError:
            return JSONResponse(status_code=400, content={"error_code": "E_BAD_REQUEST"})
        try:
            data, fname, media = studio.view3d_bytes(
                store, pid, fid, fmt,
                shape=qs.get("shape", "cube"),
                yaw=yaw_f, pitch=pitch_f, size=size_i,
                frames=frames_i, fps=fps_f)
        except ValueError as e:
            code = str(e).split(":", 1)[0][:60] or "E_BAD_REQUEST"
            return JSONResponse(status_code=400, content={"error_code": code,
                                                          "message": str(e)[:200]})
        store.save_exported(pid, fname, data)
        store.append_event(pid, {"type": "view3d_export", "fid": fid, "format": fmt,
                                 "shape": qs.get("shape", "cube"), "at": time.time()})
        return Response(content=data, media_type=media, headers={
            "Content-Disposition": content_disposition(fname),
            "ETag": sec.etag(rev)})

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
    _NO_STORE = {"Cache-Control": "no-store, max-age=0"}
    if static_path is not None and static_path.exists():
        @app.get("/")
        async def index():
            return FileResponse(static_path / "index.html", headers=_NO_STORE)

        @app.get("/{rel_path:path}")
        async def static(rel_path: str):
            if not sec.is_static_allowed(rel_path):
                return Response(status_code=404)
            f = static_path / rel_path
            if not f.exists():
                return Response(status_code=404)
            media = "text/html" if rel_path.endswith(".html") else \
                    "text/css" if rel_path.endswith(".css") else "application/javascript"
            # v0.6.5: the shell is updated in place between builds — never let a
            # webview reuse a cached app.js/i18n.js from the previous version
            # (an old dictionary with a new app.js shows raw i18n keys).
            return FileResponse(f, media_type=media, headers=_NO_STORE)

    return app


def _bind_socket(host: str, port: int):
    """Bind the listening socket first so the real port is known before the URL is built.

    A-19 (P0-2): previously ``port=0`` did bind -> close -> rebind, which raced with
    other processes and could hand uvicorn a different port than ``sec.port``/the URL.
    """
    import socket

    if port == 0:
        for p in range(45100, 45200):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind((host, p))
                sock.listen(128)
                return sock, p
            except OSError:
                sock.close()
        raise OSError("no free port in 45100-45200")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((host, port))
    sock.listen(128)
    return sock, sock.getsockname()[1]


def serve(port: int = 0, no_browser: bool = True, project_dir: str | None = None,
          static_dir: str | Path | None = None, app_mode: bool = False,
          allow_browser_fallback: bool = True, json_out: bool = False) -> int:
    import threading
    import uvicorn
    from pathlib import Path as P

    root = P(project_dir or (P.home() / ".gridlock" / "projects"))
    static = static_dir or default_static_dir()
    sec = Security(port=0)
    app = create_app(root, sec, static)
    host = "127.0.0.1"
    sock, real_port = _bind_socket(host, port)
    sec.port = real_port
    config = uvicorn.Config(app, host=host, port=real_port, log_level="warning",
                            log_config=None)
    server = uvicorn.Server(config)
    url = f"http://127.0.0.1:{real_port}/#token={sec.boot_token}"
    if json_out:
        # --json: one machine-readable line when the server is bound. The token is
        # left out of the JSON (it is in the URL line only for the local browser).
        import json as _json
        print(_json.dumps({"ok": True, "command": "app" if app_mode else "serve",
                           "exit_code": 0, "url": f"http://127.0.0.1:{real_port}/",
                           "port": real_port, "app_mode": bool(app_mode)},
                          ensure_ascii=False, sort_keys=True), flush=True)
    else:
        print(f"GridLock cockpit: {url}", flush=True)

    if app_mode:
        # A-19: run uvicorn in a daemon thread on the already-bound socket, open
        # the native app window, then stop the server.
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        import time as _time

        for _ in range(100):  # up to 5 s
            if server.started:
                break
            _time.sleep(0.05)
        if not server.started:
            if json_out:
                print('{"error": {"code": "E_SERVER_START", "message": "server did not start"}, '
                      '"exit_code": 1, "ok": false, "warnings": []}', flush=True)
            else:
                print("GridLock: server did not start; not opening a window", flush=True)
            server.should_exit = True
            try:
                sock.close()
            except OSError:
                pass
            return 1

        def _shutdown() -> None:
            server.should_exit = True

        mode = deliver_app_window(url, shutdown=_shutdown,
                                  allow_fallback=allow_browser_fallback)
        if not json_out:
            print(f"GridLock app window: {mode}", flush=True)
        if mode in ("pywebview", "none", "error"):
            server.should_exit = True
            try:
                thread.join(timeout=3.0)
            except Exception:
                pass
            if thread.is_alive():
                # A-19: never leave a zombie server behind
                server.force_exit = True
                _time.sleep(0.2)
                import os
                os._exit(0)
            try:
                sock.close()
            except OSError:
                pass
            return 0 if mode != "error" else 1
        # chrome-app / browser: the server keeps serving until Ctrl+C
        try:
            thread.join()
        except KeyboardInterrupt:
            server.should_exit = True
        return 0

    if not no_browser:
        import webbrowser

        # A-17: the fragment token must reach app.js, which exchanges it and strips
        # it with history.replaceState (previously the #token= was dropped here).
        webbrowser.open(url)
    server.run(sockets=[sock])
    return 0


def _find_app_browser() -> str | None:
    """Return a Chrome/Edge/Chromium binary if present (for --app= windows)."""
    import shutil

    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "microsoft-edge", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    return None


def _run_pywebview(url: str, title: str = "GridLock", width: int = 1280, height: int = 800,
                   shutdown=None, js_api=None) -> bool | None:
    """Open a native OS window via pywebview (optional dependency).

    Returns True if the window was shown, None if pywebview is missing.
    ``shutdown`` is called after the window closes (A-19: real server shutdown).
    """
    try:
        import webview  # type: ignore
    except Exception as exc:  # noqa: BLE001
        # A blocked Python.Runtime.dll (Mark-of-the-Web) raises RuntimeError here;
        # let it reach the entry point so the user gets the Unblock hint, not the
        # generic "webview missing" message.
        if "Python.Runtime" in f"{type(exc).__name__}: {exc}":
            raise
        return None
    bridge = js_api
    if bridge is None:
        try:
            from .bridge import StudioBridge

            bridge = StudioBridge()
        except Exception:
            bridge = None
    try:
        window = webview.create_window(title, url, width=width, height=height,
                                       min_size=(960, 600), js_api=bridge)
        if bridge is not None and hasattr(bridge, "set_window"):
            bridge.set_window(window)
        webview.start()
        return True
    finally:
        if shutdown is not None:
            shutdown()


def deliver_app_window(url: str, *, no_window: bool = False, shutdown=None,
                       allow_fallback: bool = True, js_api=None) -> str:
    """Open the studio as a desktop app window; returns the mode used.

    Mode order: pywebview native window -> Chrome/Edge ``--app=`` -> default browser.
    With ``allow_fallback=False`` (packaged app, A-19) a failed pywebview returns
    ``"error"`` instead of silently opening a browser with a hidden server.
    """
    if no_window:
        return "none"
    import os
    import subprocess
    import webbrowser

    if os.environ.get("GRIDLOCK_NO_PYWEBVIEW") != "1":
        if _run_pywebview(url, shutdown=shutdown, js_api=js_api) is True:
            return "pywebview"
    if not allow_fallback:
        return "error"
    if os.environ.get("GRIDLOCK_NO_APP_CHROME") != "1":
        exe = _find_app_browser()
        if exe:
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1280,800",
                                  "--user-data-dir", str(Path.home() / ".gridlock" / "app-profile")],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return "chrome-app"
            except Exception:
                pass
    webbrowser.open(url)
    return "browser"
