"""v0.5.9: in-memory / Pyodide-compatible backend for the zero-server web demo.

The studio UI talks to the same ``/api/...`` routes in both modes:

* Desktop / local server: FastAPI (``gridlock.server.app``) over HTTP.
* Web (GitHub Pages + Pyodide): a Web Worker calls :class:`WebBridge` directly
  with the same route paths and receives the same JSON / binary payloads.

No sockets, no FastAPI, no threading.Thread (Pyodide cannot start threads):
every handler runs synchronously on the worker thread.  The pure-Python
engine (``studio``, ``sheet``, ``frames``, ``hitl``, ``ProjectStore``) is the
same code the desktop app runs, so the numbers match.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .cancel import WEB_SNAP_MAX_PIXELS
from .server import compute as compute_mod
from .server import frames as frames_mod
from .server import hitl as hitl_mod
from .server import progress as progress_mod
from .server import sheet as sheet_mod
from .server import studio
from .server.errors import upload_error_body
from .server.store import ProjectStore

PROJECT_ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")


class BridgeError(Exception):
    def __init__(self, status: int, body: dict[str, Any]):
        super().__init__(body.get("error_code") or str(status))
        self.status = status
        self.body = body


def _err(status: int, code: str, **extra: Any) -> BridgeError:
    body = {"error_code": code, **extra}
    return BridgeError(status, body)


def _json(status: int, obj: Any, headers: dict[str, str] | None = None) -> dict[str, Any]:
    return {"status": status, "json": json.dumps(obj, ensure_ascii=False),
            "body": b"", "headers": headers or {}}


class WebBridge:
    """Route table mirroring the FastAPI app, minus auth (all local to the tab)."""

    def __init__(self, data_dir: str = "/data/projects"):
        self.store = ProjectStore(data_dir)
        self._lock_jobs: dict[str, dict[str, Any]] = {}

    # --- helpers ------------------------------------------------------------
    def _meta_rev(self, pid: str) -> int:
        try:
            return int(self.store.read_meta(pid).get("revision", 1))
        except Exception:
            raise _err(404, "E_NOT_FOUND")

    def _check_if_match(self, headers: dict[str, str], pid: str) -> int:
        rev = self._meta_rev(pid)
        im = headers.get("if-match")
        if not im or im.strip() != f'"{rev}"':
            raise _err(409, "E_REVISION_CONFLICT", revision=rev)
        return rev

    def _bump_rev(self, pid: str) -> int:
        meta = self.store.read_meta(pid)
        meta["revision"] = int(meta.get("revision", 1)) + 1
        self.store.write_meta(pid, meta)
        return meta["revision"]

    @staticmethod
    def _job_or_400(job: dict[str, Any]) -> dict[str, Any]:
        if job["status"] == "cancelled":
            raise _err(409, "E_CANCELLED")
        if job["status"] != "done":
            code = job.get("error_code") or "E_BAD_REQUEST"
            status = 413 if code == "E_INPUT_TOO_LARGE" else 400
            body = upload_error_body(code, job.get("error") or "",
                                     budget=job.get("budget"))
            raise BridgeError(status, body)
        return dict(job["result"])

    # --- dispatch -----------------------------------------------------------
    def handle(self, method: str, path: str, headers: dict[str, str] | None = None,
               body: bytes = b"", form: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        parts = urlsplit(path)
        route = parts.path
        q = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        m = method.upper()
        try:
            return self._route(m, route, q, headers, body, form or [])
        except BridgeError as e:
            return _json(e.status, e.body)
        except Exception as e:  # noqa: BLE001 - never crash the worker
            code = getattr(e, "code", None) or "E_BAD_REQUEST"
            return _json(400, upload_error_body(str(code), str(e)[:200]))

    def _route(self, m: str, route: str, q: dict[str, str], headers: dict[str, str],
               body: bytes, form: list[dict[str, Any]]) -> dict[str, Any]:
        # session (no-op in the browser: everything is local to the tab)
        if m == "POST" and route == "/api/session/exchange":
            return _json(200, {"ok": True})
        if m == "POST" and route == "/api/session/logout":
            return _json(200, {"ok": True})

        if m == "POST" and route == "/api/projects":
            payload = self._json_body(body)
            pid = str(payload.get("id", ""))
            if not pid or not PROJECT_ID_RE.match(pid):
                raise _err(400, "E_BAD_ID")
            meta = self.store.create(pid)
            return _json(200, meta, {"etag": f'"{meta["revision"]}"'})

        mm = re.match(r"^/api/projects/([^/]+)$", route)
        if mm and m == "GET":
            pid = unquote(mm.group(1))
            try:
                meta = self.store.read_meta(pid)
            except Exception:
                raise _err(404, "E_NOT_FOUND")
            return _json(200, meta, {"etag": f'"{meta["revision"]}"'})

        if route.endswith("/palette") and m == "PATCH":
            pid = unquote(route.split("/")[3])
            rev = self._check_if_match(headers, pid)
            payload = self._json_body(body)
            hexes = payload.get("palette_hex", [])
            if not isinstance(hexes, list) or len(hexes) > 64:
                raise _err(400, "E_BAD_REQUEST")
            fid = str(payload.get("frame_id") or q.get("frame_id") or "0")
            if not frames_mod.valid_fid(fid):
                raise _err(400, "E_BAD_FRAME_ID")
            if fid == "0":
                self.store.save_palette(pid, hexes)
            else:
                st = frames_mod.load_state(self.store, pid, fid)
                if st is None:
                    raise _err(404, "E_NOT_FOUND")
                frames_mod.set_edited_palette(self.store, pid, fid, hexes, st)
                frames_mod.save_state(self.store, pid, fid, st)
            meta = self.store.read_meta(pid)
            meta["palette_hex"] = hexes
            meta["revision"] = rev + 1
            self.store.write_meta(pid, meta)
            return _json(200, {"revision": meta["revision"], "frame_id": fid},
                         {"etag": f'"{meta["revision"]}"'})

        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/mask$", route)
        if mm and m == "PUT":
            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            rev = self._check_if_match(headers, pid)
            payload = self._json_body(body)
            if not sheet_mod.valid_fid(fid):
                raise _err(400, "E_BAD_FRAME_ID")
            mask = payload.get("mask", [])
            w, h = int(payload.get("w", 0)), int(payload.get("h", 0))
            if w <= 0 or h <= 0 or len(mask) != w * h:
                raise _err(400, "E_BAD_REQUEST")
            self.store.save_mask(pid, fid, bytes(1 if x else 0 for x in mask), w, h)
            r2 = self._bump_rev(pid)
            return _json(200, {"revision": r2}, {"etag": f'"{r2}"'})

        mm = re.match(r"^/api/projects/([^/]+)/blueprint/(lock|unlock)$", route)
        if mm and m == "POST":
            pid, verb = unquote(mm.group(1)), mm.group(2)
            rev = self._check_if_match(headers, pid)
            meta = self.store.read_meta(pid)
            meta["blueprint_locked"] = (verb == "lock")
            if verb == "lock":
                meta["blueprint"] = self._json_body(body).get("blueprint", {})
            meta["revision"] = rev + 1
            self.store.write_meta(pid, meta)
            return _json(200, {"revision": meta["revision"]}, {"etag": f'"{meta["revision"]}"'})

        # --- sheet ---------------------------------------------------------
        mm = re.match(r"^/api/projects/([^/]+)/sheet$", route)
        if mm and m == "GET":
            pid = unquote(mm.group(1))
            self._meta_rev(pid)
            return _json(200, sheet_mod.sheet_summary(self.store, pid))

        mm = re.match(r"^/api/projects/([^/]+)/sheet/frames$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            rev = self._check_if_match(headers, pid)
            files = []
            for part in form:
                data = part.get("bytes") or b""
                if not data:
                    continue
                files.append((data, part.get("filename") or "frame.png",
                              part.get("content_type") or "image/png"))
            if not files:
                raise _err(400, "E_BAD_REQUEST")
            add_mode = q.get("mode", "snap")
            if add_mode not in ("snap", "pixelize"):
                add_mode = "snap"
            try:
                add_ts = int(q["target_size"]) if q.get("target_size") else None
            except ValueError:
                add_ts = None
            add_force = q.get("force_snap") in ("1", "true", "yes")
            kw = {"force_snap": True} if add_force else {}
            # v0.5.9 hotfix: WASM is slow/memory-capped — large Snap → Pixelize
            kw["snap_max_pixels"] = WEB_SNAP_MAX_PIXELS
            job = compute_mod.run(pid, "add-frames",
                                  lambda ev: sheet_mod.add_frames(self.store, pid, files,
                                                                  cancel_event=ev, mode=add_mode,
                                                                  target_size=add_ts, **kw))
            out = self._job_or_400(job)
            out["job_id"] = job["job_id"]
            r2 = self._bump_rev(pid)
            return _json(200, {**out, "revision": r2}, {"etag": f'"{r2}"'})

        mm = re.match(r"^/api/projects/([^/]+)/sheet/frames/([^/]+)$", route)
        if mm:
            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            if m == "GET":
                payload = sheet_mod.frame_payload(self.store, pid, fid)
                if payload is None:
                    raise _err(404, "E_NOT_FOUND")
                return _json(200, payload)
            if m == "DELETE":
                rev = self._check_if_match(headers, pid)
                if fid == "0":
                    raise _err(400, "E_CANNOT_DELETE_MAIN")
                try:
                    ok = sheet_mod.delete_frame(self.store, pid, fid)
                except ValueError as e:
                    raise _err(409, str(e)[:60])
                if not ok:
                    raise _err(404, "E_NOT_FOUND")
                meta = self.store.read_meta(pid)
                meta["revision"] = rev + 1
                self.store.write_meta(pid, meta)
                return _json(200, {"revision": rev + 1,
                                   "frames": sheet_mod.sheet_summary(self.store, pid)["frames"]},
                             {"etag": f'"{rev + 1}"'})

        mm = re.match(r"^/api/projects/([^/]+)/sheet/order$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            rev = self._check_if_match(headers, pid)
            order = self._json_body(body).get("order", [])
            if not isinstance(order, list):
                raise _err(400, "E_BAD_REQUEST")
            try:
                new = sheet_mod.reorder_frames(self.store, pid, [str(x) for x in order])
            except ValueError as e:
                raise _err(409, str(e)[:60])
            meta = self.store.read_meta(pid)
            meta["revision"] = rev + 1
            self.store.write_meta(pid, meta)
            return _json(200, {"revision": rev + 1, "order": new}, {"etag": f'"{rev + 1}"'})

        mm = re.match(r"^/api/projects/([^/]+)/sheet/apply-lock$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            rev = self._check_if_match(headers, pid)
            payload = self._json_body(body) if body else {}
            pal = payload.get("palette_hex") if isinstance(payload, dict) else None
            try:
                job = sheet_mod.apply_lock_sync(self.store, pid, pal)
            except ValueError as e:
                code = str(e)[:60]
                raise _err(409 if code == "E_LOCK_RUNNING" else 400, code)
            self._lock_jobs[job["job_id"]] = job
            return _json(200, {"job_id": job["job_id"], "total": job["total"], "revision": rev},
                         {"etag": f'"{rev}"'})

        mm = re.match(r"^/api/projects/([^/]+)/jobs/([^/]+)$", route)
        if mm and m == "GET":
            jid = unquote(mm.group(2))
            j = self._lock_jobs.get(jid) or sheet_mod.get_job(jid) or compute_mod.get_job(jid)
            if j is None:
                raise _err(404, "E_NOT_FOUND")
            return _json(200, j)

        mm = re.match(r"^/api/projects/([^/]+)/jobs/([^/]+)/cancel$", route)
        if mm and m == "POST":
            jid = unquote(mm.group(2))
            ok = sheet_mod.cancel_job(jid) or compute_mod.cancel_job(jid)
            j = self._lock_jobs.get(jid) or sheet_mod.get_job(jid) or {}
            return _json(200, {"cancel_requested": ok, **j})

        mm = re.match(r"^/api/projects/([^/]+)/sheet/export$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            rev = self._check_if_match(headers, pid)
            scale_raw = q.get("scale", "1")
            if scale_raw not in ("1", "4", "8"):
                raise _err(400, "E_BAD_SCALE")
            atlas_mode = q.get("atlas_palette_mode", "shared")
            if atlas_mode not in sheet_mod.ATLAS_PALETTE_MODES:
                raise _err(400, "E_BAD_ATLAS_PALETTE_MODE")
            lock_grid = q.get("lock_grid") in ("1", "true", "yes")
            try:
                data, fname = sheet_mod.sheet_export_bytes(self.store, pid, int(scale_raw),
                                                           atlas_palette_mode=atlas_mode,
                                                           lock_grid=lock_grid)
            except ValueError as e:
                raise _err(400, str(e)[:60])
            return self._file(data, "application/zip", fname, rev)

        # --- upload / preview ------------------------------------------------
        mm = re.match(r"^/api/projects/([^/]+)/image$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            filename, mime, data = "upload.png", headers.get("content-type", "application/octet-stream").split(";")[0], body
            if form:
                up = next((p for p in form if p.get("name") in ("file", "files")), form[0])
                filename = up.get("filename") or filename
                mime = up.get("content_type") or mime
                data = up.get("bytes") or b""
            if not data:
                raise _err(400, "E_BAD_REQUEST")
            try:
                ps = int(q["palette_size"]) if q.get("palette_size") else None
            except ValueError:
                ps = None
            try:
                orph = float(q.get("orphan_max_delta_e", 0.15))
            except ValueError:
                orph = 0.15
            up_mode = q.get("mode", "snap")
            if up_mode not in ("snap", "pixelize"):
                up_mode = "snap"
            try:
                up_ts = int(q["target_size"]) if q.get("target_size") else None
            except ValueError:
                up_ts = None
            up_force = q.get("force_snap") in ("1", "true", "yes")
            kw = {"force_snap": True} if up_force else {}
            # v0.5.9 hotfix: WASM is slow/memory-capped — large Snap → Pixelize
            kw["snap_max_pixels"] = WEB_SNAP_MAX_PIXELS
            job = compute_mod.run(pid, "upload",
                                  lambda ev: studio.handle_upload(self.store, pid, data, filename, mime,
                                                                  palette_size=ps, orphan_max_delta_e=orph,
                                                                  mode=up_mode, target_size=up_ts,
                                                                  cancel_event=ev, **kw),
                                  job_id=q.get("job_id"))
            res = self._job_or_400(job)
            res["job_id"] = job["job_id"]
            return _json(200, res)

        mm = re.match(r"^/api/projects/([^/]+)/stage-a$", route)
        if mm and m == "GET":
            pid = unquote(mm.group(1))
            try:
                state = self.store.load_stage_a(pid)
            except Exception:
                state = None
            if state is None:
                raise _err(404, "E_NOT_FOUND")
            return _json(200, {"revision": int(self.store.read_meta(pid).get("revision", 1)),
                               **studio.state_summary(state)})

        mm = re.match(r"^/api/projects/([^/]+)/progress$", route)
        if mm and m == "GET":
            return _json(200, progress_mod.get_progress(unquote(mm.group(1))))

        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/source$", route)
        if mm and m == "GET":
            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            if not sheet_mod.valid_fid(fid):
                raise _err(404, "E_NOT_FOUND")
            p = self.store.source_image_path(pid) if fid == "0" else sheet_mod.frame_source_path(self.store, pid, fid)
            if p is None or not p.exists():
                raise _err(404, "E_NOT_FOUND")
            return self._file_bytes(p.read_bytes(), self._mime_of(p))

        mm = re.match(r"^/api/projects/([^/]+)/source$", route)
        if mm and m == "GET":
            p = self.store.source_image_path(unquote(mm.group(1)))
            if p is None:
                raise _err(404, "E_NOT_FOUND")
            return self._file_bytes(p.read_bytes(), self._mime_of(p))

        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/a0-suggestions/(apply|ignore|undo)$", route)
        if mm and m == "POST":
            pid, fid, verb = unquote(mm.group(1)), unquote(mm.group(2)), mm.group(3)
            if not frames_mod.valid_fid(fid):
                raise _err(400, "E_BAD_FRAME_ID")
            if verb == "apply":
                kind = str(self._json_body(body).get("kind") or "")
                if kind not in hitl_mod.KINDS:
                    raise _err(400, "E_BAD_REQUEST")

                try:
                    scope = int(self._json_body(body).get("scope", 0) or 0)
                except (TypeError, ValueError):
                    scope = 0
                if scope < 0 or scope > 16:
                    raise _err(400, "E_BAD_REQUEST")

                def _do(ev):
                    entry = studio.apply_a0_suggestion(self.store, pid, fid, kind, scope=scope)
                    if entry is None:
                        raise _err(404, "E_NOT_FOUND")
                    return studio.render_after_hitl(self.store, pid, fid, ev)

                job = compute_mod.run(pid, "preview", _do)
                return _json(200, self._job_or_400(job))
            if verb == "ignore":
                kind = str(self._json_body(body).get("kind") or "")
                if kind not in hitl_mod.KINDS:
                    raise _err(400, "E_BAD_REQUEST")
                hitl_mod.add_ignored(self.store, pid, fid, kind)
                st = frames_mod.load_state(self.store, pid, fid)
                if st and isinstance(st.get("result"), dict):
                    st["result"]["a0_suggestions"] = [
                        s for s in (st["result"].get("a0_suggestions") or []) if s.get("kind") != kind
                    ]
                    frames_mod.save_state(self.store, pid, fid, st)
                return _json(200, {"ignored": hitl_mod.load(self.store, pid, fid).get("ignored", []),
                                   "frame_id": fid})
            if hitl_mod.undo_depth(self.store, pid, fid) == 0:
                raise _err(409, "E_NOTHING_TO_UNDO")
            hitl_mod.pop_applied(self.store, pid, fid)
            job = compute_mod.run(pid, "preview",
                                  lambda ev: studio.render_after_hitl(self.store, pid, fid, ev))
            return _json(200, self._job_or_400(job))

        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/a0-wand$", route)
        if mm and m == "POST":
            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            if not frames_mod.valid_fid(fid):
                raise _err(400, "E_BAD_FRAME_ID")
            payload = self._json_body(body)
            try:
                x, y = int(payload.get("x")), int(payload.get("y"))
            except (TypeError, ValueError):
                raise _err(400, "E_BAD_REQUEST")
            try:
                de = float(payload.get("delta_e", 0.08))
            except (TypeError, ValueError):
                de = 0.08
            if not (0.0 < de <= 0.5):
                de = 0.08
            st = frames_mod.load_state(self.store, pid, fid)
            src = frames_mod.source_path(self.store, pid, fid)
            img = (st or {}).get("image") or {}
            iw, ih = int(img.get("w") or 0), int(img.get("h") or 0)
            if st is None or src is None:
                raise _err(404, "E_NO_IMAGE")
            if iw <= 0 or ih <= 0:
                from .preprocess import load_rgba

                shp = load_rgba(src).shape
                ih, iw = int(shp[0]), int(shp[1])
            if not (0 <= x < iw and 0 <= y < ih):
                raise _err(400, "E_BAD_REQUEST")

            def _do(ev):
                entry = studio.apply_wand(self.store, pid, fid, x, y, de)
                if entry is None:
                    return None
                return studio.render_after_hitl(self.store, pid, fid, ev)

            job = compute_mod.run(pid, "preview", _do)
            res = self._job_or_400(job)
            res["hitl_undo"] = int(res.get("hitl_undo", 0))
            return _json(200, res)

        mm = re.match(r"^/api/projects/([^/]+)/stage-a/preview$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            payload = self._json_body(body)
            fid = str(payload.get("frame_id") or q.get("frame_id") or "0")
            job = compute_mod.run(pid, "preview",
                                  lambda ev: studio.handle_preview(self.store, pid, payload, fid=fid,
                                                                   cancel_event=ev),
                                  job_id=payload.get("job_id") or q.get("job_id"), scope=fid)
            res = self._job_or_400(job)
            res["job_id"] = job["job_id"]
            return _json(200, res)

        mm = re.match(r"^/api/projects/([^/]+)/export$", route)
        if mm and m == "POST":
            pid = unquote(mm.group(1))
            rev = self._check_if_match(headers, pid)
            fmt = q.get("format")
            if not fmt and body:
                try:
                    fmt = self._json_body(body).get("format")
                except Exception:
                    fmt = None
            scale_raw = q.get("scale", "1")
            if scale_raw not in ("1", "4", "8"):
                raise _err(400, "E_BAD_SCALE")
            scale = int(scale_raw)
            if fmt:
                fid = str(q.get("frame_id") or "0")
                try:
                    data, fname, media = studio.export_bytes(self.store, pid, str(fmt), scale=scale, fid=fid)
                except ValueError as e:
                    raise _err(400, "E_BAD_REQUEST", message=str(e)[:200])
                return self._file(data, media, fname, rev)
            return _json(200, {"exported": True, "revision": rev}, {"etag": f'"{rev}"'})

        # --- v2.5 (2.0 Step 5): 3D face-mapping preview -----------------------
        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/view3d$", route)
        if mm and m == "GET":
            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            try:
                shape = q.get("shape", "cube")
                yaw = float(q.get("yaw", "0"))
                pitch = float(q.get("pitch", "20"))
                size = int(q.get("size", "256"))
            except ValueError:
                raise _err(400, "E_BAD_REQUEST")
            try:
                rgba, media = studio.view3d_render(self.store, pid, fid, shape=shape,
                                                   yaw=yaw, pitch=pitch, size=size)
            except ValueError as e:
                raise _err(400, str(e).split(":", 1)[0][:60] or "E_BAD_REQUEST")
            from PIL import Image

            buf = __import__("io").BytesIO()
            Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
            return {"status": 200, "contentType": media, "b64": b64(buf.getvalue()),
                    "headers": {"Cache-Control": "no-store"}}

        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/view3d/export$", route)
        if mm and m == "POST":
            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            rev = self._check_if_match(headers, pid)
            fmt = q.get("format", "png")
            if fmt not in ("png", "gif", "obj"):
                raise _err(400, "E_BAD_VIEW3D_FORMAT")
            try:
                yaw_f = float(q.get("yaw", "0"))
                pitch_f = float(q.get("pitch", "20"))
                size_i = int(q.get("size", "256"))
                frames_i = int(q.get("frames", "24"))
                fps_f = float(q.get("fps", "12"))
            except ValueError:
                raise _err(400, "E_BAD_REQUEST")
            try:
                data, fname, media = studio.view3d_bytes(
                    self.store, pid, fid, fmt, shape=q.get("shape", "cube"),
                    yaw=yaw_f, pitch=pitch_f, size=size_i,
                    frames=frames_i, fps=fps_f)
            except ValueError as e:
                raise _err(400, str(e).split(":", 1)[0][:60] or "E_BAD_REQUEST")
            return self._file(data, media, fname, rev)

        # --- v2.0 Step 4: Parts Split (Beta) ----------------------------------
        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/parts$", route)
        if mm and m == "GET":
            from .server import parts_state as parts_mod

            pid, fid = unquote(mm.group(1)), unquote(mm.group(2))
            if not frames_mod.valid_fid(fid):
                raise _err(400, "E_BAD_FRAME_ID")
            try:
                return _json(200, parts_mod.payload(self.store, pid, fid))
            except ValueError as e:
                raise _err(400, str(e)[:60])

        mm = re.match(r"^/api/projects/([^/]+)/frames/([^/]+)/parts/(propose|edit|export)$", route)
        if mm and m == "POST":
            from .server import parts_state as parts_mod

            pid, fid, verb = unquote(mm.group(1)), unquote(mm.group(2)), mm.group(3)
            rev = self._check_if_match(headers, pid)
            if not frames_mod.valid_fid(fid):
                raise _err(400, "E_BAD_FRAME_ID")
            if verb == "export":
                fmt = q.get("format", "aseprite")
                if fmt not in ("aseprite", "zip"):
                    raise _err(400, "E_BAD_PARTS_FORMAT")
                try:
                    if fmt == "aseprite":
                        data, fname = parts_mod.export_aseprite(self.store, pid, fid)
                        media = "application/octet-stream"
                    else:
                        data, fname = parts_mod.export_parts_zip(self.store, pid, fid)
                        media = "application/zip"
                except ValueError as e:
                    raise _err(400, str(e)[:60])
                return self._file(data, media, fname, rev)
            body_obj = self._json_body(body) if body else {}
            try:
                if verb == "propose":
                    out = parts_mod.propose(self.store, pid, fid, body_obj)
                else:
                    out = parts_mod.edit(self.store, pid, fid, str(body_obj.get("op") or ""), body_obj)
            except ValueError as e:
                code = str(e)[:60]
                raise _err(409 if code in ("E_NOTHING_TO_UNDO", "E_NOTHING_TO_REDO") else 400, code)
            r2 = self._bump_rev(pid)
            return _json(200, {**out, "revision": r2}, {"etag": f'"{r2}"'})

        raise _err(404, "E_NOT_FOUND")

    # --- body helpers ---------------------------------------------------------
    @staticmethod
    def _json_body(body: bytes) -> dict[str, Any]:
        if not body:
            return {}
        try:
            obj = json.loads(body.decode("utf-8"))
        except Exception:
            raise _err(400, "E_BAD_REQUEST")
        return obj if isinstance(obj, dict) else {}

    @staticmethod
    def _mime_of(p) -> str:
        s = str(p).lower()
        if s.endswith(".png"):
            return "image/png"
        if s.endswith((".jpg", ".jpeg")):
            return "image/jpeg"
        return "image/webp"

    @staticmethod
    def _file_bytes(data: bytes, media: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        return {"status": 200, "json": None, "body": data,
                "headers": {"content-type": media, **(headers or {})}}

    def _file(self, data: bytes, media: str, fname: str, rev: int) -> dict[str, Any]:
        from .filename_safety import content_disposition

        return self._file_bytes(data, media, {
            "content-disposition": content_disposition(fname),
            "etag": f'"{rev}"',
        })


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# --- Pyodide entry point -----------------------------------------------------
_BRIDGE: WebBridge | None = None
_PROGRESS_HOOK = None


def set_progress_hook(fn) -> None:
    """v0.5.9: called as ``fn(pid, step, pct, label)`` whenever a step starts.

    The web worker forwards it to the page so the loading overlay shows the
    real stage name/percent while the single worker thread is busy.
    """
    global _PROGRESS_HOOK
    _PROGRESS_HOOK = fn
    if fn is None:
        return
    orig = progress_mod.set_progress

    def _wrapped(pid: str, step: str) -> None:
        orig(pid, step)
        try:
            st = progress_mod.get_progress(pid)
            fn(pid, st.get("step", step), st.get("pct", 0), st.get("label", ""))
        except Exception:
            pass

    progress_mod.set_progress = _wrapped


def _parse_form(desc: list[dict[str, Any]] | None, raw: bytes) -> list[dict[str, Any]]:
    out = []
    for p in desc or []:
        start, end = int(p.get("start", 0)), int(p.get("end", 0))
        out.append({"name": p.get("name", ""), "filename": p.get("filename") or "",
                    "content_type": p.get("content_type") or "application/octet-stream",
                    "bytes": raw[start:end]})
    return out


def _as_bytes(raw: Any) -> bytes:
    """v0.5.9: a JS Uint8Array arrives in Pyodide as a JsProxy, which has no
    slicing; turn it into real bytes (Pyodide's to_py gives a memoryview)."""
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return bytes(raw)
    if raw is None:
        return b""
    to_py = getattr(raw, "to_py", None)
    if to_py is not None:
        try:
            return bytes(to_py())
        except Exception:
            pass
    return bytes(raw)


def handle(req_json: str, raw: Any = b"") -> tuple[str, bytes]:
    """Single-call Pyodide entry: returns ``(response_json, response_bytes)``.

    ``req_json`` = {"method", "path", "headers", "body_type", "form": [...]};
    ``raw`` is the request body (or the concatenated multipart file bytes the
    ``form`` descriptors point into by start/end offsets).
    """
    global _BRIDGE
    if _BRIDGE is None:
        _BRIDGE = WebBridge("/data/projects")
    raw = _as_bytes(raw)
    req = json.loads(req_json)
    kind = req.get("body_type") or "none"
    body = raw if kind in ("bytes", "json") else b""
    form = _parse_form(req.get("form"), raw) if kind == "form" else []
    res = _BRIDGE.handle(req.get("method", "GET"), req.get("path", "/"),
                         req.get("headers") or {}, body, form)
    return json.dumps({"status": res["status"], "json": res["json"],
                       "headers": res["headers"]}), res["body"]
