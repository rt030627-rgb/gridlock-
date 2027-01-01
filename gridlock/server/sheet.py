"""v0.3.0 Step 3: multi-frame sheet workflow for the studio.

* Per-project sheet index (up to MAX_SHEET_FRAMES frames).
* Frame 0 is the project's main image (the existing /image upload); extra
  frames live under ``sheet/frames/{fid}/source.*`` + ``result.npz`` + ``meta.json``.
* Atomic palette-lock job: every frame is recomputed into a staging dir with
  the locked palette; only when all frames succeed is staging committed
  (all-or-nothing). Cancel / failure discards staging.
* Sheet export ZIP: sheet.png + sheet.json (Aseprite array) + palette.gpl with
  every pixel coordinate multiplied by the same ``scale`` as sheet.png.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from .. import TOOL_VERSION
from ..cancel import CancelledError
from ..filename_safety import sanitize_filename
from ..memory_util import maybe_malloc_trim
from ..pipeline import StageAResult, run_stage_a
from ..png_io import encode_indexed_png, encode_rgba_png
from ..preprocess import InputError, load_rgba
from ..stage_b import pack_frames
from .store import _atomic_write

MAX_SHEET_FRAMES = 64
MAX_SHEET_ZIP_BYTES = 64 * 1024 * 1024  # v0.3.5: export size cap
MAX_FRAME_PIXELS_SIDE = 8192
FID_RE = re.compile(r"^(0|[A-Za-z0-9_-]{1,32})$")

_JOBS: dict[str, dict[str, Any]] = {}
_CANCEL: dict[str, threading.Event] = {}
_THREADS: dict[str, threading.Thread] = {}
_ACTIVE_LOCK: dict[str, str] = {}      # project id -> running job id (one lock job per project)
_COMMIT_LOCK = threading.Lock()        # serialises cancel flag check + commit
_JOBS_LOCK = threading.Lock()


def valid_fid(fid: Any) -> bool:
    """v0.3.5: a frame id is a path component; only letters/digits/_/- allowed."""
    return isinstance(fid, str) and bool(FID_RE.match(fid))


def active_lock_job(pid: str) -> str | None:
    return _ACTIVE_LOCK.get(pid)


# --- paths & index -----------------------------------------------------------

def sheet_dir(store, pid: str) -> Path:
    d = store.project_dir(pid) / "sheet"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _index_path(store, pid: str) -> Path:
    return sheet_dir(store, pid) / "index.json"


def load_index(store, pid: str) -> dict[str, Any]:
    p = _index_path(store, pid)
    if not p.exists():
        return {"frames": []}
    try:
        idx = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"frames": []}
    idx.setdefault("frames", [])
    return idx


def save_index(store, pid: str, idx: dict[str, Any]) -> None:
    _atomic_write(_index_path(store, pid), json.dumps(idx, ensure_ascii=False).encode())


def _frame_dir(store, pid: str, fid: str) -> Path:
    if not valid_fid(fid):
        raise ValueError("E_BAD_FRAME_ID")
    d = sheet_dir(store, pid) / "frames" / fid
    d.mkdir(parents=True, exist_ok=True)
    return d


def register_main(store, pid: str, filename: str) -> None:
    """Register the main uploaded image as sheet frame "0" (front of the order)."""
    idx = load_index(store, pid)
    frames = [f for f in idx["frames"] if f.get("fid") != "0"]
    frames.insert(0, {"fid": "0", "filename": sanitize_filename(filename, "upload.png"), "kind": "main"})
    idx["frames"] = frames
    save_index(store, pid, idx)


def _next_fid(idx: dict[str, Any]) -> str:
    used = {f.get("fid") for f in idx.get("frames", [])}
    n = 1
    while f"f{n}" in used:
        n += 1
    return f"f{n}"


# --- frame computation -------------------------------------------------------

def _thumb_png(idx: np.ndarray, pal_rgb: list[tuple[int, int, int]]) -> str:
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    return base64.b64encode(
        encode_indexed_png(cols, rows, pal_rgb, idx.tobytes(), deterministic=True)
    ).decode("ascii")


def compute_frame_result(rgba: np.ndarray, *, palette_lock: list[tuple[int, int, int]] | None = None,
                         cancel_event=None, mode: str = "snap", target_size: int | None = None):
    """v0.4.5: ``mode="pixelize"`` runs the Pixelize pipeline (aspect-kept,
    long edge = target_size) for a frame added through the one-click retry;
    the default Snap path is unchanged."""
    if str(mode) == "pixelize":
        ts = max(2, min(int(target_size or 32), 1024))
        return run_stage_a(rgba, mode="pixelize", target_size=ts,
                           palette_lock=palette_lock, cancel_event=cancel_event)
    from ..cancel import snap_time_budget

    budget = snap_time_budget(rgba.shape[1], rgba.shape[0])
    return run_stage_a(rgba, palette_lock=palette_lock, cancel_event=cancel_event,
                       time_budget_s=budget)


def _write_frame_result(dirpath: Path, res: StageAResult, filename: str,
                        candidates: list[dict[str, Any]] | None = None,
                        mode: str | None = None, target_size: int | None = None) -> dict[str, Any]:
    idx = np.ascontiguousarray(res.idx.astype(np.uint8))
    pal_rgb = [(int(r), int(g), int(b)) for r, g, b in res.palette.rgb]
    pal_hex = ["#%02X%02X%02X" % c for c in pal_rgb]
    np.savez_compressed(dirpath / "result.npz", idx=idx)
    rep = res.report
    meta = {
        "filename": filename,
        "cols": int(idx.shape[1]), "rows": int(idx.shape[0]),
        "pitch_x": float(res.grid.pitch_x), "pitch_y": float(res.grid.pitch_y),
        "phase_x": float(res.grid.phase_x), "phase_y": float(res.grid.phase_y),
        "palette_hex": pal_hex,
        "ambiguous": bool(res.grid.ambiguous),
        "warnings": list(rep.warnings),
        "thumb_b64": _thumb_png(idx, pal_rgb),
        # v0.4.2: a frame added to the sheet keeps its candidate cards, bg mode
        # and timings so the left panel and the info list are not empty on the
        # very first frame switch.
        "bg_mode": rep.bg_mode,
        "bg_confidence": float(rep.bg_confidence),
        "timings_ms": dict(rep.timings_ms),
        "mixel_warning": dict(rep.mixel_warning) if rep.mixel_warning else {"warn": False, "mixed_cells": 0, "fg_cells": 0, "ratio": 0.0},
        "candidates": list(candidates or []),
        # v0.4.5: a frame added in Pixelize mode remembers its mode/target
        "mode": mode or "snap",
        "target_size": int(target_size) if target_size else None,
    }
    _atomic_write(dirpath / "meta.json", json.dumps(meta, ensure_ascii=False).encode())
    return meta


def build_frame_candidates(rgba: np.ndarray, res: StageAResult,
                           cancel_event=None) -> list[dict[str, Any]]:
    """v0.4.2: top-3 candidate cards for a sheet frame (same shape as upload).

    Candidate 0 is the frame's own result (no recompute); the other grid pairs
    from A1's ``top_pairs`` are rendered with ``grid_override`` for thumbnails.
    """
    from ..cancel import check_cancel
    from ..pipeline import run_stage_a
    from ..cancel import CANDIDATE_AUTO_MAX_CELLS

    g = res.grid
    pairs = list(getattr(g, "top_pairs", []) or [])
    if not pairs:
        pairs = [{"score": float(g.score_dp), "pitch_x": float(g.pitch_x),
                  "pitch_y": float(g.pitch_y), "phase_x": float(g.phase_x),
                  "phase_y": float(g.phase_y),
                  "cols": int(res.idx.shape[1]), "rows": int(res.idx.shape[0])}]
    out: list[dict[str, Any]] = []
    for i, pair in enumerate(pairs[:3]):
        check_cancel(cancel_event)
        if i != 0:
            # v2.5 round 12: only the frame's own candidate is rendered; the
            # other pairs stay as "click to compute" placeholders (same shape
            # as the main upload's candidates).  v2.5 round 13: the same cell
            # count pre-judgment as the upload — a dense pair says so in
            # pending_reason and is never auto-attempted.
            dense = int(pair["cols"]) * int(pair["rows"]) > CANDIDATE_AUTO_MAX_CELLS
            out.append({
                "index": i,
                "pitch_x": float(pair["pitch_x"]), "pitch_y": float(pair["pitch_y"]),
                "phase_x": float(pair["phase_x"]), "phase_y": float(pair["phase_y"]),
                "cols": int(pair["cols"]), "rows": int(pair["rows"]),
                "score": float(pair.get("score", 0.0)),
                "thumb_b64": None, "pending": True,
                "pending_reason": "dense_grid" if dense else "click_to_compute",
            })
            continue
        r = res
        pal_rgb = [(int(a), int(b), int(c)) for a, b, c in r.palette.rgb]
        out.append({
            "index": i,
            "pitch_x": float(pair["pitch_x"]), "pitch_y": float(pair["pitch_y"]),
            "phase_x": float(pair["phase_x"]), "phase_y": float(pair["phase_y"]),
            "cols": int(r.idx.shape[1]), "rows": int(r.idx.shape[0]),
            "score": float(pair.get("score", 0.0)),
            "thumb_b64": _thumb_png(np.ascontiguousarray(r.idx.astype(np.uint8)), pal_rgb),
        })
    return out


def load_frame_meta(store, pid: str, fid: str) -> dict[str, Any] | None:
    if not valid_fid(fid):
        return None
    if fid == "0":
        state = store.load_stage_a(pid)
        if not state or "result" not in state:
            return None
        r = state["result"]
        return {
            "filename": state.get("image", {}).get("filename", "upload.png"),
            "cols": int(r["size"][0]), "rows": int(r["size"][1]),
            "pitch_x": float(r["grid"]["pitch_x"]), "pitch_y": float(r["grid"]["pitch_y"]),
            "phase_x": float(r["grid"].get("phase_x", 0.0)),
            "phase_y": float(r["grid"].get("phase_y", 0.0)),
            "palette_hex": list(r["palette_hex"]),
            "ambiguous": bool(r.get("ambiguous", False)),
            "warnings": list(r.get("warnings", [])),
            "thumb_b64": r.get("png_b64", ""),
        }
    p = sheet_dir(store, pid) / "frames" / fid / "meta.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_frame_idx(store, pid: str, fid: str) -> tuple[np.ndarray, list[str]] | None:
    if not valid_fid(fid):
        return None
    if fid == "0":
        state = store.load_stage_a(pid)
        if not state or "result" not in state:
            return None
        r = state["result"]
        cols, rows = int(r["size"][0]), int(r["size"][1])
        idx = np.frombuffer(base64.b64decode(r["idx_b64"]), dtype=np.uint8).reshape(rows, cols).copy()
        return idx, list(r["palette_hex"])
    p = sheet_dir(store, pid) / "frames" / fid / "result.npz"
    mp = p.parent / "meta.json"
    if not p.exists() or not mp.exists():
        return None
    meta = json.loads(mp.read_text(encoding="utf-8"))
    with np.load(p) as z:
        idx = np.array(z["idx"], dtype=np.uint8)
    return idx, list(meta.get("palette_hex", []))


def frame_source_path(store, pid: str, fid: str) -> Path | None:
    """v0.4.0: the stored source file of one sheet frame (fid != "0")."""
    if not valid_fid(fid) or fid == "0":
        return None
    d = sheet_dir(store, pid) / "frames" / fid
    if not d.exists():
        return None
    srcs = sorted(d.glob("source.*"))
    return srcs[0] if srcs else None


def frame_payload(store, pid: str, fid: str) -> dict[str, Any] | None:
    """Result payload for one frame (same shape the studio already understands).

    v0.4.1: delegates to the per-frame state layer (frames.py) so a frame keeps
    its own grid/palette/mask/params instead of being rebuilt from meta.json.
    """
    from . import frames as frames_mod

    if not valid_fid(fid):
        return None
    if not any(f.get("fid") == fid for f in load_index(store, pid).get("frames", [])):
        return None
    return frames_mod.frame_payload(store, pid, fid)


# --- adding frames -----------------------------------------------------------

def add_frames(store, pid: str, files: list[tuple[bytes, str, str]],
               cancel_event=None, mode: str = "snap",
               target_size: int | None = None,
               force_snap: bool = False,
               snap_max_pixels: int | None = None) -> dict[str, Any]:
    """Add uploaded files as sheet frames (main frame "0" untouched).

    v0.4.1: cooperative cancel between files and inside each frame's A1 search
    (``cancel_event``); the index write re-checks the cancel flag under the
    commit lock so a cancelled add leaves no partial frame list change.
    v0.5.6: a Snap file with max(w, h) > 1024 is added in Pixelize mode at once
    (target = the given slider value, default 64); the ``added`` entry carries
    ``auto_pixelized = {w, h, target_size}``.  ``force_snap=True`` keeps Snap
    with its 6 s budget.
    """
    from ..cancel import check_cancel, resolve_upload_mode
    from . import compute as compute_mod

    if active_lock_job(pid):
        raise ValueError("E_LOCK_RUNNING")
    idx = load_index(store, pid)
    files = [(data, sanitize_filename(filename, f"frame.png")) for data, filename, mime in files]
    room = MAX_SHEET_FRAMES - len(idx["frames"])
    if room <= 0 or len(files) > room:
        raise ValueError("E_SHEET_FULL")
    added = []
    created: list[str] = []
    for data, filename in files:
        check_cancel(cancel_event)
        fid = _next_fid(idx)
        d = _frame_dir(store, pid, fid)
        if d.exists():
            # v0.5.5: a reused fid name (frame deleted then added again) must
            # not inherit the old frame's HITL state
            from . import hitl as hitl_mod

            hitl_mod.clear(store, pid, fid)
        created.append(fid)
        ext = Path(filename or "").suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        src = d / f"source{ext}"
        _atomic_write(src, data)
        try:
            rgba = load_rgba(src)
            _fw, _fh = int(rgba.shape[1]), int(rgba.shape[0])
            f_mode, f_ts, f_auto = resolve_upload_mode(
                mode, _fw, _fh, target_size, force_snap=force_snap,
                snap_max_pixels=snap_max_pixels)
            auto_info = ({"w": _fw, "h": _fh, "target_size": int(f_ts or 0)}
                         if f_auto else None)
            res = compute_frame_result(rgba, cancel_event=cancel_event,
                                       mode=f_mode, target_size=f_ts)
            if str(f_mode) == "pixelize":
                # one candidate card: the pixelized result itself
                cands = [{
                    "index": 0,
                    "pitch_x": float(res.grid.pitch_x), "pitch_y": float(res.grid.pitch_y),
                    "phase_x": float(res.grid.phase_x), "phase_y": float(res.grid.phase_y),
                    "cols": int(res.idx.shape[1]), "rows": int(res.idx.shape[0]),
                    "score": float(res.grid.score_dp),
                    "thumb_b64": _thumb_png(np.ascontiguousarray(res.idx.astype(np.uint8)),
                                            [(int(a), int(b), int(c)) for a, b, c in res.palette.rgb]),
                }]
            else:
                cands = build_frame_candidates(rgba, res, cancel_event=cancel_event)
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            raise
        meta = _write_frame_result(d, res, filename, candidates=cands,
                                   mode=f_mode, target_size=f_ts)
        if auto_info is not None:
            meta["auto_pixelized"] = dict(auto_info)
            _atomic_write(d / "meta.json", json.dumps(meta, ensure_ascii=False).encode())
        cache_warn = None
        try:
            from . import cache as cache_mod
            from . import studio as studio_mod

            studio_mod.save_a1(store, pid, fid, cache_mod.frame_key(store, pid, fid), cands)
        except Exception:  # 2027-01-01 safety sweep: record it instead of swallowing
            cache_warn = "a1_cache_save_failed"
        idx["frames"].append({"fid": fid, "filename": filename, "kind": "frame"})
        entry = {"fid": fid, "filename": filename, "cols": meta["cols"], "rows": meta["rows"],
                 "ambiguous": meta["ambiguous"], "thumb_b64": meta["thumb_b64"]}
        if auto_info is not None:
            entry["auto_pixelized"] = dict(auto_info)
        if cache_warn:
            entry.setdefault("warnings", []).append(cache_warn)
        added.append(entry)
        del rgba, res
        maybe_malloc_trim()
    with compute_mod.commit_lock(pid):
        if cancel_event is not None and cancel_event.is_set():
            for fid in created:
                shutil.rmtree(sheet_dir(store, pid) / "frames" / fid, ignore_errors=True)
            from ..cancel import CancelledError

            raise CancelledError("cancelled")
        save_index(store, pid, idx)
    return {"added": added, "frames": sheet_summary(store, pid)["frames"]}


def sheet_summary(store, pid: str) -> dict[str, Any]:
    idx = load_index(store, pid)
    out = []
    for f in idx["frames"]:
        meta = load_frame_meta(store, pid, f["fid"])
        if meta is None:
            continue
        out.append({
            "fid": f["fid"], "filename": f.get("filename", ""),
            "cols": meta["cols"], "rows": meta["rows"],
            "ambiguous": bool(meta.get("ambiguous", False)),
            "thumb_b64": meta.get("thumb_b64", ""),
        })
    return {"frames": out, "max_frames": MAX_SHEET_FRAMES,
            "palette_lock_applied": palette_lock_applied(store, pid)}


def delete_frame(store, pid: str, fid: str) -> bool:
    if fid == "0":
        raise ValueError("E_CANNOT_DELETE_MAIN")
    if not valid_fid(fid):
        return False
    if active_lock_job(pid):
        raise ValueError("E_LOCK_RUNNING")
    idx = load_index(store, pid)
    before = len(idx["frames"])
    idx["frames"] = [f for f in idx["frames"] if f["fid"] != fid]
    if len(idx["frames"]) == before:
        return False
    save_index(store, pid, idx)
    shutil.rmtree(sheet_dir(store, pid) / "frames" / fid, ignore_errors=True)
    return True


def reorder_frames(store, pid: str, order: list[str]) -> list[str]:
    if active_lock_job(pid):
        raise ValueError("E_LOCK_RUNNING")
    idx = load_index(store, pid)
    by_id = {f["fid"]: f for f in idx["frames"]}
    new = [by_id[fid] for fid in order if fid in by_id]
    for f in idx["frames"]:
        if f["fid"] not in order:
            new.append(f)
    idx["frames"] = new
    save_index(store, pid, idx)
    return [f["fid"] for f in new]


# --- palette-lock job (atomic staging commit) --------------------------------

def _resolve_lock_palette(store, pid: str, palette_hex: list[str] | None) -> list[str]:
    """Resolve and validate the hex palette a lock job will apply."""
    idx = load_index(store, pid)
    frames = [f["fid"] for f in idx["frames"]]
    if not frames:
        raise ValueError("E_NO_FRAMES")
    if palette_hex is None:
        edited = store.load_palette(pid)
        if edited:
            palette_hex = list(edited)
        else:
            main = load_frame_meta(store, pid, frames[0]) if frames[0] == "0" else None
            if main is None:
                main = load_frame_meta(store, pid, frames[0])
            palette_hex = list(main["palette_hex"]) if main else []
    if not palette_hex:
        raise ValueError("E_NO_PALETTE")
    if not isinstance(palette_hex, list) or len(palette_hex) > 64:
        raise ValueError("E_BAD_PALETTE")
    return list(palette_hex)


def _new_lock_job(pid: str, frames: list[str], palette_hex: list[str]) -> tuple[str, dict[str, Any]]:
    with _JOBS_LOCK:
        if pid in _ACTIVE_LOCK:
            raise ValueError("E_LOCK_RUNNING")
        # v0.3.5: keep the in-memory job table bounded (drop oldest finished jobs)
        finished = [(j.get("finished_at") or 0.0, k) for k, j in _JOBS.items()
                    if j.get("status") != "running"]
        if len(finished) > 64:
            for _ts, k in sorted(finished)[: len(finished) - 64]:
                _JOBS.pop(k, None)
                _CANCEL.pop(k, None)
                _THREADS.pop(k, None)
        job_id = uuid.uuid4().hex[:12]
        job = {"job_id": job_id, "project_id": pid, "kind": "sheet-apply-lock",
               "status": "running", "done": 0, "total": len(frames), "error_frame": None,
               "error": None, "palette_hex": list(palette_hex),
               "started_at": time.time(), "finished_at": None}
        _JOBS[job_id] = job
        _CANCEL[job_id] = threading.Event()
        _ACTIVE_LOCK[pid] = job_id
    return job_id, job


def _run_lock_job(store, pid: str, job_id: str, frames: list[str],
                  palette_rgb: list[tuple[int, int, int]], ev, job: dict[str, Any]) -> None:
    """Body of a palette-lock job (runs in a thread or synchronously on Web)."""
    staging = sheet_dir(store, pid) / "staging" / job_id
    staging.mkdir(parents=True, exist_ok=True)
    try:
        for i, fid in enumerate(frames):
            if ev.is_set():
                shutil.rmtree(staging, ignore_errors=True)
                job.update(status="cancelled", finished_at=time.time())
                return
            try:
                if fid == "0":
                    src = store.source_image_path(pid)
                    if src is None:
                        raise RuntimeError("no_main_source")
                    rgba = load_rgba(src)
                else:
                    d = sheet_dir(store, pid) / "frames" / fid
                    srcs = list(d.glob("source.*"))
                    if not srcs:
                        raise RuntimeError("no_frame_source")
                    rgba = load_rgba(srcs[0])
                res = run_stage_a(rgba, palette_lock=palette_rgb,
                                  cancel_event=ev)
                meta = load_frame_meta(store, pid, fid) or {}
                sd = staging / fid
                sd.mkdir(parents=True, exist_ok=True)
                _write_frame_result(sd, res, meta.get("filename", ""))
                job["done"] = i + 1
                del rgba, res
            except CancelledError:
                # v0.4.1: cooperative cancel inside run_stage_a (A1 search loop)
                # v0.5.9 hotfix: clean the staging dir BEFORE publishing the
                # terminal job status (a poller that sees "cancelled"/"failed"
                # must never observe leftover staging files).
                shutil.rmtree(staging, ignore_errors=True)
                job.update(status="cancelled", finished_at=time.time())
                return
            except Exception as e:  # noqa: BLE001
                shutil.rmtree(staging, ignore_errors=True)
                job.update(status="failed", error_frame=fid, error=str(e)[:200],
                           finished_at=time.time())
                return
            finally:
                maybe_malloc_trim()
        # v0.3.5: re-check the cancel flag INSIDE the commit lock right before
        # the first live file is replaced — a cancel that lands while the last
        # frame is being staged must still roll back (nothing is committed).
        with _COMMIT_LOCK:
            if ev.is_set():
                shutil.rmtree(staging, ignore_errors=True)
                job.update(status="cancelled", finished_at=time.time())
                return
            # commit: every frame's staged result replaces the live one (atomic per file)
            for fid in frames:
                sd = staging / fid
                if fid == "0":
                    # main frame: update the stage_a state's result with the locked idx/palette
                    _commit_main_frame(store, pid, sd)
                else:
                    dd = sheet_dir(store, pid) / "frames" / fid
                    dd.mkdir(parents=True, exist_ok=True)
                    for name in ("result.npz", "meta.json"):
                        if (sd / name).exists():
                            _atomic_write(dd / name, (sd / name).read_bytes())
                    # v0.4.1: drop any per-frame state.json written before the lock
                    (dd / "state.json").unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
        # v2.0 Step 2: remember that the frames were remapped to a shared
        # palette, so the Studio can warn that per-frame colours cannot be
        # recovered automatically.
        idx_lk = load_index(store, pid)
        idx_lk["palette_lock_applied"] = True
        save_index(store, pid, idx_lk)
        meta = store.read_meta(pid)
        meta["revision"] = int(meta.get("revision", 1)) + 1
        store.write_meta(pid, meta)
        store.append_event(pid, {"type": "sheet_lock", "revision": meta["revision"],
                                 "at": time.time()})
        job.update(status="done", finished_at=time.time())
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(staging, ignore_errors=True)
        job.update(status="failed", error=str(e)[:200], finished_at=time.time())
    finally:
        with _JOBS_LOCK:
            if _ACTIVE_LOCK.get(pid) == job_id:
                _ACTIVE_LOCK.pop(pid, None)


def start_apply_lock(store, pid: str, palette_hex: list[str] | None = None) -> dict[str, Any]:
    """Start an all-or-nothing palette-lock job; returns the job record."""
    idx = load_index(store, pid)
    frames = [f["fid"] for f in idx["frames"]]
    hexes = _resolve_lock_palette(store, pid, palette_hex)
    palette_rgb = [tuple(int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for h in hexes]
    job_id, job = _new_lock_job(pid, frames, hexes)
    ev = _CANCEL[job_id]
    t = threading.Thread(target=_run_lock_job,
                         args=(store, pid, job_id, frames, palette_rgb, ev, job),
                         name=f"sheet-lock-{job_id}", daemon=True)
    _THREADS[job_id] = t
    t.start()
    return job


def apply_lock_sync(store, pid: str, palette_hex: list[str] | None = None) -> dict[str, Any]:
    """v0.5.9: run a palette-lock job to completion on the calling thread.

    Used by the Pyodide web bridge where ``threading.Thread.start`` is not
    available.  Returns the finished job record (same shape as get_job).
    """
    idx = load_index(store, pid)
    frames = [f["fid"] for f in idx["frames"]]
    hexes = _resolve_lock_palette(store, pid, palette_hex)
    palette_rgb = [tuple(int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for h in hexes]
    job_id, job = _new_lock_job(pid, frames, hexes)
    ev = _CANCEL[job_id]
    _run_lock_job(store, pid, job_id, frames, palette_rgb, ev, job)
    return get_job(job_id)


def _commit_main_frame(store, pid: str, sd: Path) -> None:
    """Fold a locked-palette result into the main stage_a state (keeps its layout)."""
    meta_p = sd / "meta.json"
    npz_p = sd / "result.npz"
    if not meta_p.exists() or not npz_p.exists():
        raise RuntimeError("staging_main_missing")
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    with np.load(npz_p) as z:
        idx = np.array(z["idx"], dtype=np.uint8)
    state = store.load_stage_a(pid)
    if not state or "result" not in state:
        return
    r = state["result"]
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    pal_hex = list(meta["palette_hex"])
    pal_rgb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in pal_hex]
    png = encode_indexed_png(cols, rows, pal_rgb, idx.tobytes(), deterministic=True)
    r["size"] = [cols, rows]
    r["palette_hex"] = pal_hex
    r["palette_size"] = len(pal_hex)
    r["idx_b64"] = base64.b64encode(idx.tobytes()).decode("ascii")
    r["png_b64"] = base64.b64encode(png).decode("ascii")
    r["idx0_ratio"] = round(float((idx == 0).mean()) if idx.size else 0.0, 4)
    r["ambiguous"] = False
    r["manual"] = {"kind": "palette_lock"}
    r.setdefault("warnings", [])
    if "palette_lock" not in r["warnings"]:
        r["warnings"] = list(r["warnings"]) + ["palette_lock"]
    state["manual"] = {"kind": "palette_lock"}
    from . import frames as frames_mod

    frames_mod.save_state(store, pid, "0", state)
    store.save_palette(pid, pal_hex)


def get_job(job_id: str) -> dict[str, Any] | None:
    j = _JOBS.get(job_id)
    if j is None:
        return None
    return {k: j.get(k) for k in ("job_id", "project_id", "kind", "status", "done", "total",
                                  "error_frame", "error", "palette_hex",
                                  "started_at", "finished_at")}


def cancel_job(job_id: str) -> bool:
    """Request cancellation; safe for unknown/finished jobs (returns False)."""
    if not isinstance(job_id, str) or not job_id:
        return False
    with _JOBS_LOCK:
        ev = _CANCEL.get(job_id)
        j = _JOBS.get(job_id)
        if ev is None or j is None:
            return False
        if j.get("status") != "running":
            return False
        ev.set()
    return True


def wait_job(job_id: str, timeout: float = 120.0) -> dict[str, Any] | None:
    t = _THREADS.get(job_id)
    if t is not None:
        t.join(timeout=timeout)
    return get_job(job_id)


def reset_jobs_for_tests() -> None:
    """Drop in-memory job state (tests only; a restart starts with empty dicts)."""
    with _JOBS_LOCK:
        _JOBS.clear()
        _CANCEL.clear()
        _THREADS.clear()
        _ACTIVE_LOCK.clear()


# --- sheet export (scale coordinate sync) ------------------------------------

def _remap_to(idx: np.ndarray, old_hex: list[str], new_hex: list[str]) -> np.ndarray:
    from ..color_arr import rgb8_to_oklab_arr

    if list(old_hex) == list(new_hex):
        return idx
    # v2.5 weekend check 3: a fully transparent frame has an empty palette
    # (palette_hex == []); there is nothing to remap and the OKLab call would
    # fail on a 0-row array (E_INTERNAL).  Keep the grid as is.
    if not old_hex or not new_hex:
        return idx
    old_rgb = np.array([tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in old_hex], dtype=np.uint8)
    new_rgb = np.array([tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in new_hex], dtype=np.uint8)
    old_lab = rgb8_to_oklab_arr(old_rgb)
    new_lab = rgb8_to_oklab_arr(new_rgb)
    lut = np.zeros(len(old_hex) + 1, dtype=np.uint8)
    for i in range(len(old_hex)):
        d = ((new_lab - old_lab[i]) ** 2).sum(axis=1)
        lut[i + 1] = int(np.argmin(d)) + 1
    return np.where(idx == 0, 0, lut[np.clip(idx, 0, len(old_hex))]).astype(np.uint8)


def build_sheet_json(placements: list[dict[str, Any]], frame_w: int, frame_h: int,
                     palette_hex: list[str], scale: int, sheet_w: int, sheet_h: int) -> dict[str, Any]:
    """Aseprite array JSON whose every pixel coordinate is scaled by ``scale``."""
    frames = []
    for i, p in enumerate(placements):
        x, y, w, h = p["x"] * scale, p["y"] * scale, p["w"] * scale, p["h"] * scale
        frames.append({
            "filename": f"frame_{i:02d}",
            "frame": {"x": x, "y": y, "w": w, "h": h},
            "rotated": False, "trimmed": False,
            "spriteSourceSize": {"x": 0, "y": 0, "w": w, "h": h},
            "sourceSize": {"w": w, "h": h},
            "duration": 100,
        })
    return {
        "frames": frames,
        "meta": {
            "app": "GridLock",
            "version": TOOL_VERSION,
            "format": "I8",
            "image": "sheet.png",
            "scale": str(scale),
            "size": {"w": sheet_w * scale, "h": sheet_h * scale},
            "frameTags": [{"name": "sheet", "from": 0, "to": max(0, len(frames) - 1),
                           "direction": "forward"}],
            "layers": [{"name": "Layer 1", "opacity": 255, "blendMode": "normal"}],
            "slices": [{"name": "pivot", "keys": [{
                "frame": 0,
                "bounds": {"x": 0, "y": 0, "w": frame_w * scale, "h": frame_h * scale},
                "pivot": {"x": 0, "y": 0},
            }]}],
            "palette": list(palette_hex),
        },
    }


# --- v2.0 Step 2: atlas palette mode (shared | per_frame) --------------------

ATLAS_PALETTE_MODES = ("shared", "per_frame", "shared_order")


def _palette_stem(filename: str, i: int) -> str:
    from ..filename_safety import _win_safe_component, sanitize_filename

    base = sanitize_filename(filename or "", f"frame_{i}")
    stem = Path(base).stem or f"frame_{i}"
    return _win_safe_component(stem)


def _gpl_text_comment(pid: str, pal_hex: list[str], comment: str) -> str:
    from .studio import hex_to_rgb

    lines = ["GIMP Palette", f"Name: GridLock {pid}",
             f"Columns: {min(8, max(1, len(pal_hex)))}", comment, "# index 0 is transparent"]
    for i, h in enumerate(pal_hex):
        r, g, b = hex_to_rgb(h)
        lines.append(f"{r:3d} {g:3d} {b:3d}\t{'transparent' if i == 0 else h}")
    return "\n".join(lines) + "\n"


def _per_frame_union(frames: list[dict[str, Any]]) -> list[str]:
    """Deterministic union of opaque colours actually used, in frame order.

    Frame 0's used palette entries come first (palette order), then any colour
    not seen yet from frame 1, 2, ...  Palette entries that no opaque pixel
    uses are ignored so the 255-colour indexed budget is not spent on them.
    """
    union: list[str] = []
    seen: set[str] = set()
    for f in frames:
        idx = f["idx"]
        pal = [str(h).upper() for h in f["palette_hex"]]
        used = np.zeros(len(pal) + 1, dtype=bool)
        nz = idx[idx > 0]
        if nz.size:
            used[np.clip(nz.astype(np.int64), 0, len(pal))] = True
        for i, h in enumerate(pal, 1):
            if used[i] and h not in seen:
                seen.add(h)
                union.append(h)
    return union


def _shared_order_union(frames: list[dict[str, Any]],
                        base: list[str]) -> list[str]:
    """v0.6.5: frame 0's palette in its exact order, then new colours appended.

    Frame 0's slot indices (1..K0) are kept untouched; a colour that appears
    only in a later frame is appended at the end in first-seen order, so a
    palette-swap shader that indexes frame 0's slots keeps working.
    """
    union = [str(h).upper() for h in base]
    seen = set(union)
    for f in frames[1:]:
        idx = f["idx"]
        pal = [str(h).upper() for h in f["palette_hex"]]
        used = np.zeros(len(pal) + 1, dtype=bool)
        nz = idx[idx > 0]
        if nz.size:
            used[np.clip(nz.astype(np.int64), 0, len(pal))] = True
        for i, h in enumerate(pal, 1):
            if used[i] and h not in seen:
                seen.add(h)
                union.append(h)
    return union


def _pad_frames_uniform(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """v0.6.5: lock_grid — pad every frame to the same cell canvas (top-left)."""
    max_r = max(int(f["idx"].shape[0]) for f in frames)
    max_c = max(int(f["idx"].shape[1]) for f in frames)
    out = []
    for f in frames:
        a = f["idx"]
        if a.shape[0] == max_r and a.shape[1] == max_c:
            out.append(f)
            continue
        pad = np.zeros((max_r, max_c), dtype=np.uint8)
        pad[:a.shape[0], :a.shape[1]] = a
        g = dict(f)
        g["idx"] = pad
        out.append(g)
    return out


def _engine_members(engine: str | None, placements: list[dict[str, Any]],
                    scale: int, animation: str, fps: float,
                    loop: bool) -> tuple[list[tuple[str, bytes]], dict[str, Any] | None]:
    """v2.5: engine metadata member(s) for the sheet ZIP (e.g. Godot .tres)."""
    if not engine:
        return [], None
    from ..engine_export import build_engine_meta

    name, data, meta = build_engine_meta(
        engine, placements, scale=scale, image="sheet.png",
        animation=animation, fps=fps, loop=loop,
    )
    return [(name, data)], meta


def _add_baseline_meta(meta: dict[str, Any], baseline: int | None,
                       shifts: list[int] | None, scale: int) -> None:
    """v2.5: feet baseline meta (absent when not aligned)."""
    if baseline is None:
        return
    meta["baseline_aligned"] = True
    meta["baseline"] = int(baseline) * int(scale)
    if shifts is not None:
        meta["baseline_shifts"] = [int(s) * int(scale) for s in shifts]


def align_frames_baseline(frames: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[int], int]:
    """v2.5: put every frame's feet (lowest opaque row) on one ground line.

    Returns ``(frames, shifts, baseline)``.  Each frame is padded to the same
    canvas height and shifted down so its lowest opaque cell ends on the set's
    lowest ground line (``baseline`` = the bottom row index + 1 of the tallest
    foot).  Frames that already stand on the line get shift 0.
    """
    grounds: list[int] = []
    for f in frames:
        a = f["idx"]
        ys = np.nonzero(a.any(axis=1))[0]
        grounds.append(int(ys.max() + 1) if ys.size else 0)
    baseline = max(grounds) if grounds else 0
    shifts = [((baseline - g) if g > 0 else 0) for g in grounds]
    # canvas tall enough for the shifted frame (its bottom may extend past the line
    # when a frame is taller than its ground line)
    canvas_rows = max([baseline] + [s + int(f["idx"].shape[0])
                                    for f, s in zip(frames, shifts)])
    out: list[dict[str, Any]] = []
    for f, shift in zip(frames, shifts):
        a = f["idx"]
        h, w = a.shape
        pad = np.zeros((canvas_rows, w), dtype=np.uint8)
        pad[shift:shift + h, :] = a
        nf = dict(f)
        nf["idx"] = pad
        out.append(nf)
    return out, [int(s) for s in shifts], int(baseline)


def _add_set_pitch_meta(meta: dict[str, Any], pitch_locked: bool,
                        locked_set_pitch: tuple[float, float] | None,
                        pitch_source: str | None) -> None:
    """v2.5: one pitch for the whole set — meta fields (absent when not used)."""
    if not pitch_locked and locked_set_pitch is None:
        return
    meta["pitch_locked"] = True
    if locked_set_pitch is not None:
        meta["pitch"] = [round(float(locked_set_pitch[0]), 4),
                         round(float(locked_set_pitch[1]), 4)]
    if pitch_source:
        meta["pitch_source"] = str(pitch_source)


def build_sheet_zip_bytes(frames: list[dict[str, Any]], *, scale: int = 1,
                          atlas_palette_mode: str = "shared",
                          target_hex: list[str] | None = None,
                          pid: str = "gridlock",
                          lock_grid: bool = False,
                          locked_pitch: tuple[float, float] | None = None,
                          locked_phase: tuple[float, float] | None = None,
                          pitch_locked: bool = False,
                          locked_set_pitch: tuple[float, float] | None = None,
                          pitch_source: str | None = None,
                          baseline: int | None = None,
                          baseline_shifts: list[int] | None = None,
                          engine: str | None = None,
                          engine_animation: str = "default",
                          engine_fps: float = 5.0,
                          engine_loop: bool = True) -> bytes:
    """Build the Sheet ZIP bytes from per-frame index grids + palettes.

    ``frames`` = [{"filename": str, "idx": uint8 (rows, cols), "palette_hex": [...]}]
    in sheet order.  ``atlas_palette_mode="shared"`` reproduces the historical
    export byte-for-byte (every frame remapped to ``target_hex`` / frame 0).
    ``"per_frame"`` keeps each frame's own colours: the sheet is an Indexed PNG
    when the union of used opaque colours is <= 255, otherwise a lossless RGBA
    PNG, and ``sheet.json`` meta.format follows the real encoding.
    """
    from .studio import _gpl_text, build_export_zip, hex_to_rgb

    if atlas_palette_mode not in ATLAS_PALETTE_MODES:
        raise ValueError("E_BAD_ATLAS_PALETTE_MODE")
    if scale not in (1, 4, 8):
        raise ValueError("bad_scale")
    if not frames:
        raise ValueError("no_frames")

    if atlas_palette_mode == "shared":
        if lock_grid:
            frames = _pad_frames_uniform(frames)
        tgt = list(target_hex) if target_hex is not None else list(frames[0]["palette_hex"])
        frames_idx = [_remap_to(f["idx"], f["palette_hex"], tgt) for f in frames]
        packed = pack_frames(frames_idx)
        placements = packed["placements"]
        sheet_w = max(int(packed.get("width") or 0),
                      max(p["x"] + p["w"] for p in placements) + 1)
        sheet_h = max(int(packed.get("height") or 0),
                      max(p["y"] + p["h"] for p in placements) + 1)
        canvas = np.zeros((sheet_h, sheet_w), dtype=np.uint8)
        extrude = 1
        for p, a in zip(placements, frames_idx):
            x, y = p["x"], p["y"]
            h, w = a.shape
            canvas[y:y + h, x:x + w] = a
            if extrude:
                if x + w < sheet_w:
                    canvas[y:y + h, x + w] = a[:, -1]
                if y + h < sheet_h:
                    canvas[y + h, x:x + w] = a[-1, :]
                    if x + w < sheet_w:
                        canvas[y + h, x + w] = a[-1, -1]
        if scale != 1:
            canvas = np.repeat(np.repeat(canvas, scale, axis=0), scale, axis=1)
        pal_rgb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in tgt]
        png = encode_indexed_png(sheet_w * scale, sheet_h * scale, pal_rgb, canvas.tobytes(),
                                 deterministic=True)
        js = build_sheet_json(placements, max(p["w"] for p in placements),
                              max(p["h"] for p in placements), tgt, scale, sheet_w, sheet_h)
        # v2.0 Step 2: non-breaking metadata — same shape in both modes
        used_nz = np.unique(canvas[canvas > 0])
        js["meta"]["atlas_palette_mode"] = "shared"
        js["meta"]["sheet_color_mode"] = "P"
        js["meta"]["unique_colors"] = int(used_nz.size)
        _add_set_pitch_meta(js["meta"], pitch_locked, locked_set_pitch, pitch_source)
        _add_baseline_meta(js["meta"], baseline, baseline_shifts, scale)
        if lock_grid:
            js["meta"]["grid_locked"] = True
            if locked_pitch is not None:
                js["meta"]["locked_pitch"] = [round(float(locked_pitch[0]), 4),
                                              round(float(locked_pitch[1]), 4)]
            if locked_phase is not None:
                js["meta"]["locked_phase"] = [round(float(locked_phase[0]), 4),
                                              round(float(locked_phase[1]), 4)]
        js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        gpl = _gpl_text(pid, ["#000000"] + tgt).encode("utf-8")
        eng_members, eng_meta = _engine_members(engine, placements, scale,
                                                 engine_animation, engine_fps, engine_loop)
        if eng_meta is not None:
            js["meta"]["engine"] = eng_meta
            js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        data = build_export_zip([("sheet.png", png), ("sheet.json", js_bytes),
                                 ("palette.gpl", gpl)] + eng_members)
        if len(data) > MAX_SHEET_ZIP_BYTES:
            raise ValueError("E_EXPORT_TOO_LARGE")
        return data

    # --- v0.6.5: shared_order — frame 0 order fixed, new colours appended -----
    if atlas_palette_mode == "shared_order":
        base = (list(target_hex) if target_hex is not None
                else [str(h).upper() for h in frames[0]["palette_hex"]])
        union = _shared_order_union(frames, base)
        indexed = len(union) <= 255
        pos = {h: i for i, h in enumerate(union)}
        if indexed:
            remapped = []
            for k, f in enumerate(frames):
                idx = f["idx"]
                pal = [str(h).upper() for h in f["palette_hex"]]
                lut = np.zeros(len(pal) + 1, dtype=np.uint8)
                for i, h in enumerate(pal, 1):
                    lut[i] = pos.get(h, 0) + 1
                remapped.append(np.where(idx == 0, 0,
                                         lut[np.clip(idx, 0, len(pal))]).astype(np.uint8))
            packed = pack_frames(remapped)
            placements = packed["placements"]
            sheet_w = max(int(packed.get("width") or 0),
                          max(p["x"] + p["w"] for p in placements) + 1)
            sheet_h = max(int(packed.get("height") or 0),
                          max(p["y"] + p["h"] for p in placements) + 1)
            canvas = np.zeros((sheet_h, sheet_w), dtype=np.uint8)
            for p, a in zip(placements, remapped):
                x, y = p["x"], p["y"]
                h, w = a.shape
                canvas[y:y + h, x:x + w] = a
                if x + w < sheet_w:
                    canvas[y:y + h, x + w] = a[:, -1]
                if y + h < sheet_h:
                    canvas[y + h, x:x + w] = a[-1, :]
                    if x + w < sheet_w:
                        canvas[y + h, x + w] = a[-1, -1]
            if scale != 1:
                canvas = np.repeat(np.repeat(canvas, scale, axis=0), scale, axis=1)
            pal_rgb = [hex_to_rgb(h) for h in union]
            png = encode_indexed_png(sheet_w * scale, sheet_h * scale, pal_rgb,
                                     canvas.tobytes(), deterministic=True)
            color_mode, fmt = "P", "I8"
        else:
            packed = pack_frames([f["idx"] for f in frames])
            placements = packed["placements"]
            sheet_w = max(int(packed.get("width") or 0),
                          max(p["x"] + p["w"] for p in placements) + 1)
            sheet_h = max(int(packed.get("height") or 0),
                          max(p["y"] + p["h"] for p in placements) + 1)
            canvas = np.zeros((sheet_h, sheet_w, 4), dtype=np.uint8)
            for p, f in zip(placements, frames):
                idx = f["idx"]
                pal = [str(h).upper() for h in f["palette_hex"]]
                rgb = (np.array([hex_to_rgb(h) for h in pal], dtype=np.uint8)
                       if pal else np.zeros((0, 3), dtype=np.uint8))
                h, w = idx.shape
                tile = np.zeros((h, w, 4), dtype=np.uint8)
                m = idx > 0
                if pal and m.any():
                    tile[m, :3] = rgb[np.clip(idx[m].astype(np.int64) - 1, 0, len(pal) - 1)]
                tile[m, 3] = 255
                x, y = p["x"], p["y"]
                canvas[y:y + h, x:x + w] = tile
                if x + w < sheet_w:
                    canvas[y:y + h, x + w] = tile[:, -1]
                if y + h < sheet_h:
                    canvas[y + h, x:x + w] = tile[-1, :]
                    if x + w < sheet_w:
                        canvas[y + h, x + w] = tile[-1, -1]
            if scale != 1:
                canvas = np.repeat(np.repeat(canvas, scale, axis=0), scale, axis=1)
            png = encode_rgba_png(sheet_w * scale, sheet_h * scale, canvas.tobytes(),
                                  deterministic=True)
            color_mode, fmt = "RGBA", "RGBA8888"
        js = build_sheet_json(placements, max(p["w"] for p in placements),
                              max(p["h"] for p in placements), union, scale, sheet_w, sheet_h)
        meta = js["meta"]
        meta["format"] = fmt
        meta["atlas_palette_mode"] = "shared_order"
        meta["sheet_color_mode"] = color_mode
        meta["unique_colors"] = len(union)
        meta["frame0_slots"] = len(base)
        _add_set_pitch_meta(meta, pitch_locked, locked_set_pitch, pitch_source)
        _add_baseline_meta(meta, baseline, baseline_shifts, scale)
        members: list[tuple[str, bytes]] = [("sheet.png", png)]
        palette_paths: list[str] = []
        for i, f in enumerate(frames):
            stem = _palette_stem(f.get("filename", ""), i)
            rel = f"palettes/{i:03d}_{stem}.gpl"
            palette_paths.append(rel)
            members.append((rel, _gpl_text(pid, ["#000000"] + [str(h).upper()
                                                               for h in f["palette_hex"]]).encode("utf-8")))
        meta["palettes"] = palette_paths
        if lock_grid:
            meta["grid_locked"] = True
            if locked_pitch is not None:
                meta["locked_pitch"] = [round(float(locked_pitch[0]), 4),
                                        round(float(locked_pitch[1]), 4)]
            if locked_phase is not None:
                meta["locked_phase"] = [round(float(locked_phase[0]), 4),
                                        round(float(locked_phase[1]), 4)]
        js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        union_gpl = _gpl_text_comment(
            pid, ["#000000"] + union,
            f"# GridLock shared_order palette ({len(union)} colors; frame 0 slots locked)").encode("utf-8")
        eng_members, eng_meta = _engine_members(engine, placements, scale,
                                                 engine_animation, engine_fps, engine_loop)
        if eng_meta is not None:
            js["meta"]["engine"] = eng_meta
            js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        data = build_export_zip([members[0], ("sheet.json", js_bytes),
                                 ("palette.gpl", union_gpl)] + members[1:] + eng_members)
        if len(data) > MAX_SHEET_ZIP_BYTES:
            raise ValueError("E_EXPORT_TOO_LARGE")
        return data

    # --- per_frame: keep each frame's own colours -----------------------------
    if lock_grid:
        frames = _pad_frames_uniform(frames)
    union = _per_frame_union(frames)
    indexed = len(union) <= 255
    pos = {h: i for i, h in enumerate(union)}
    packed = pack_frames([f["idx"] for f in frames])
    placements = packed["placements"]
    sheet_w = max(int(packed.get("width") or 0),
                  max(p["x"] + p["w"] for p in placements) + 1)
    sheet_h = max(int(packed.get("height") or 0),
                  max(p["y"] + p["h"] for p in placements) + 1)

    if indexed:
        remapped = []
        for f in frames:
            idx = f["idx"]
            pal = [str(h).upper() for h in f["palette_hex"]]
            lut = np.zeros(len(pal) + 1, dtype=np.uint8)
            for i, h in enumerate(pal, 1):
                lut[i] = pos.get(h, 0) + 1
            remapped.append(np.where(idx == 0, 0,
                                     lut[np.clip(idx, 0, len(pal))]).astype(np.uint8))
        canvas = np.zeros((sheet_h, sheet_w), dtype=np.uint8)
        for p, a in zip(placements, remapped):
            x, y = p["x"], p["y"]
            h, w = a.shape
            canvas[y:y + h, x:x + w] = a
            if x + w < sheet_w:
                canvas[y:y + h, x + w] = a[:, -1]
            if y + h < sheet_h:
                canvas[y + h, x:x + w] = a[-1, :]
                if x + w < sheet_w:
                    canvas[y + h, x + w] = a[-1, -1]
        if scale != 1:
            canvas = np.repeat(np.repeat(canvas, scale, axis=0), scale, axis=1)
        pal_rgb = [hex_to_rgb(h) for h in union]
        png = encode_indexed_png(sheet_w * scale, sheet_h * scale, pal_rgb, canvas.tobytes(),
                                 deterministic=True)
        color_mode, fmt = "P", "I8"
    else:
        canvas = np.zeros((sheet_h, sheet_w, 4), dtype=np.uint8)
        for p, f in zip(placements, frames):
            idx = f["idx"]
            pal = [str(h).upper() for h in f["palette_hex"]]
            rgb = (np.array([hex_to_rgb(h) for h in pal], dtype=np.uint8)
                   if pal else np.zeros((0, 3), dtype=np.uint8))
            h, w = idx.shape
            tile = np.zeros((h, w, 4), dtype=np.uint8)
            m = idx > 0
            if pal and m.any():
                tile[m, :3] = rgb[np.clip(idx[m].astype(np.int64) - 1, 0, len(pal) - 1)]
            tile[m, 3] = 255
            x, y = p["x"], p["y"]
            canvas[y:y + h, x:x + w] = tile
            if x + w < sheet_w:
                canvas[y:y + h, x + w] = tile[:, -1]
            if y + h < sheet_h:
                canvas[y + h, x:x + w] = tile[-1, :]
                if x + w < sheet_w:
                    canvas[y + h, x + w] = tile[-1, -1]
        if scale != 1:
            canvas = np.repeat(np.repeat(canvas, scale, axis=0), scale, axis=1)
        png = encode_rgba_png(sheet_w * scale, sheet_h * scale, canvas.tobytes(),
                              deterministic=True)
        color_mode, fmt = "RGBA", "RGBA8888"

    js = build_sheet_json(placements, max(p["w"] for p in placements),
                          max(p["h"] for p in placements), union, scale, sheet_w, sheet_h)
    meta = js["meta"]
    meta["format"] = fmt
    meta["atlas_palette_mode"] = "per_frame"
    meta["sheet_color_mode"] = color_mode
    meta["unique_colors"] = len(union)
    _add_set_pitch_meta(meta, pitch_locked, locked_set_pitch, pitch_source)
    _add_baseline_meta(meta, baseline, baseline_shifts, scale)
    if lock_grid:
        meta["grid_locked"] = True
        if locked_pitch is not None:
            meta["locked_pitch"] = [round(float(locked_pitch[0]), 4),
                                    round(float(locked_pitch[1]), 4)]
        if locked_phase is not None:
            meta["locked_phase"] = [round(float(locked_phase[0]), 4),
                                    round(float(locked_phase[1]), 4)]

    palette_paths: list[str] = []
    members: list[tuple[str, bytes]] = [("sheet.png", png)]
    js_bytes_holder: list[bytes] = []
    for i, f in enumerate(frames):
        stem = _palette_stem(f.get("filename", ""), i)
        rel = f"palettes/{i:03d}_{stem}.gpl"
        palette_paths.append(rel)
        members.append((rel, _gpl_text(pid, ["#000000"] + [str(h).upper()
                                                           for h in f["palette_hex"]]).encode("utf-8")))
    meta["palettes"] = palette_paths
    js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    union_gpl = _gpl_text_comment(
        pid, ["#000000"] + union,
        f"# GridLock per_frame union palette ({len(union)} colors)").encode("utf-8")
    eng_members, eng_meta = _engine_members(engine, placements, scale,
                                             engine_animation, engine_fps, engine_loop)
    if eng_meta is not None:
        js["meta"]["engine"] = eng_meta
        js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    data = build_export_zip([members[0], ("sheet.json", js_bytes),
                             ("palette.gpl", union_gpl)] + members[1:] + eng_members)
    if len(data) > MAX_SHEET_ZIP_BYTES:
        raise ValueError("E_EXPORT_TOO_LARGE")
    return data


def _frame_export_palette(store, pid: str, fid: str, idx: np.ndarray,
                          pal_hex: list[str]) -> tuple[np.ndarray, list[str]]:
    """Per-frame export palette: the user-edited palette of that frame wins."""
    from . import frames as frames_mod

    st = frames_mod.load_state(store, pid, fid)
    ed = frames_mod.edited_palette(store, pid, fid, st) if st else None
    if ed and list(ed) != list(pal_hex):
        if len(ed) == len(pal_hex):
            return idx, list(ed)
        from .studio import _remap_indices

        return _remap_indices(idx, pal_hex, ed), list(ed)
    return idx, list(pal_hex)


def palette_lock_applied(store, pid: str) -> bool:
    """True when a Palette Lock job has remapped the frames of this sheet."""
    idx = load_index(store, pid)
    if idx.get("palette_lock_applied"):
        return True
    st = store.load_stage_a(pid)
    return bool(st and (st.get("manual") or {}).get("kind") == "palette_lock")


def _locked_frame_idx(store, pid: str, fid: str, grid0: dict[str, Any]) -> tuple[np.ndarray, list[str]] | None:
    """v0.6.5 lock_grid: resample one frame on frame 0's exact pitch/phase grid."""
    from ..pipeline import run_stage_a
    from ..preprocess import InputError, load_rgba

    src = frame_source_path(store, pid, fid)
    if src is None:
        return None
    try:
        rgba = load_rgba(src)
    except InputError:
        return None
    res = run_stage_a(rgba, grid_override=grid0)
    pal_hex = [str(h).upper() for h in res.palette.hexes]
    return res.idx.astype(np.uint8), pal_hex


def sheet_export_bytes(store, pid: str, scale: int = 1,
                       atlas_palette_mode: str = "shared",
                       lock_grid: bool = False) -> tuple[bytes, str]:
    """Build sheet.zip: sheet.png + sheet.json + palette.gpl (coords scaled).

    v0.6.5: ``lock_grid=True`` samples every frame after frame 0 on frame 0's
    exact pitch and phase (and pads all frames to one cell canvas) so a walk
    or idle animation does not jitter by 1 px between frames.
    """
    if atlas_palette_mode not in ATLAS_PALETTE_MODES:
        raise ValueError("E_BAD_ATLAS_PALETTE_MODE")
    if scale not in (1, 4, 8):
        raise ValueError("bad_scale")
    idx = load_index(store, pid)
    fids = [f["fid"] for f in idx["frames"]]
    if not fids:
        raise ValueError("no_frames")

    grid0: dict[str, Any] | None = None
    locked_pitch: tuple[float, float] | None = None
    locked_phase: tuple[float, float] | None = None
    if lock_grid:
        meta0 = load_frame_meta(store, pid, fids[0])
        if meta0 is not None:
            g0 = load_frame_idx(store, pid, fids[0])
            if g0 is not None:
                a0, _ = g0
                px = float(meta0.get("pitch_x", 1.0)); py = float(meta0.get("pitch_y", 1.0))
                phx = float(meta0.get("phase_x", 0.0)); phy = float(meta0.get("phase_y", 0.0))
                grid0 = {"pitch_x": px, "pitch_y": py, "phase_x": phx, "phase_y": phy,
                         "cols": int(a0.shape[1]), "rows": int(a0.shape[0])}
                locked_pitch = (px, py)
                locked_phase = (phx, phy)

    frames: list[dict[str, Any]] = []
    for k, fid in enumerate(fids):
        if lock_grid and k > 0 and grid0 is not None:
            locked = _locked_frame_idx(store, pid, fid, grid0)
            if locked is not None:
                a, old = locked
            else:
                got = load_frame_idx(store, pid, fid)
                if got is None:
                    raise ValueError(f"frame_missing:{fid}")
                a, old = got
        else:
            got = load_frame_idx(store, pid, fid)
            if got is None:
                raise ValueError(f"frame_missing:{fid}")
            a, old = got
        if atlas_palette_mode in ("per_frame", "shared_order"):
            a, old = _frame_export_palette(store, pid, fid, a, old)
        fn = next((f.get("filename", "") for f in idx["frames"] if f.get("fid") == fid), "")
        frames.append({"filename": fn, "idx": a, "palette_hex": list(old)})

    if atlas_palette_mode == "shared":
        edited = store.load_palette(pid)
        target_hex = list(edited) if edited else list(frames[0]["palette_hex"])
    else:
        target_hex = None
    data = build_sheet_zip_bytes(frames, scale=scale,
                                 atlas_palette_mode=atlas_palette_mode,
                                 target_hex=target_hex, pid=pid,
                                 lock_grid=lock_grid,
                                 locked_pitch=locked_pitch,
                                 locked_phase=locked_phase)
    suffix = "" if scale == 1 else f"@{scale}x"
    return data, f"{pid}-sheet{suffix}.zip"
