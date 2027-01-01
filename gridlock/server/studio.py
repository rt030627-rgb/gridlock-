"""A-17 studio service: upload -> Stage A -> candidate previews -> export.

The studio endpoints in ``app.py`` are thin wrappers around these functions.
Everything here is deterministic and reuses the Stage A pipeline; the studio
only adds: cached A0, candidate grid override, and export encoders.
"""

from __future__ import annotations

import base64
import io
import json
import math
import time
import zipfile
from typing import Any

import numpy as np

from ..color_arr import rgb8_to_oklab_arr
from ..grid_recover import recover_grid
from ..pipeline import StageAResult, run_stage_a
from ..png_io import encode_indexed_png
from ..preprocess import A0Result, InputError, denoise_if_noisy, load_rgba, step_a0
from ..schemas import DEFAULT_PARAMS
from ..stage_b import aseprite_json


# --- palette helpers ---------------------------------------------------------

def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        raise ValueError(f"bad hex colour: {h!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# --- allocator trim (v0.2.5 Step 4) ------------------------------------------

def trim_heap() -> None:
    """Return freed heap pages to the OS after a big request (v0.2.5 Step 4).

    v0.3.0: delegates to the platform-guarded ``memory_util.maybe_malloc_trim``
    (``sys.platform == "linux"`` only) so Windows/macOS never call malloc_trim.
    """
    from ..memory_util import maybe_malloc_trim

    maybe_malloc_trim()


# --- source RGBA cache with LRU cap of 1 project (v0.2.5 Step 2) --------------

_RGBA_CACHE: dict[str, Any] = {"key": None, "rgba": None}


def load_rgba_cached(store, pid: str, path) -> np.ndarray:
    """Keep at most one project's decoded RGBA in memory (LRU of 1).

    The studio previews the same image repeatedly (slider moves) and the stage
    stores RGBA only on disk; a single-entry cache removes the per-preview decode
    while capping RSS growth to one source image regardless of project count.
    """
    st = path.stat()
    key = (pid, str(path), st.st_mtime_ns, st.st_size)
    if _RGBA_CACHE["key"] == key:
        return _RGBA_CACHE["rgba"]
    rgba = load_rgba(path)
    _RGBA_CACHE["key"] = key
    _RGBA_CACHE["rgba"] = rgba
    return rgba


def clear_rgba_cache() -> None:
    _RGBA_CACHE["key"] = None
    _RGBA_CACHE["rgba"] = None


# --- A0 cache (A0 is the slowest step: flood fill + ring strip) ---------------

def _a0_paths(store, pid: str, fid: str = "0"):
    from .frames import state_dir

    d = state_dir(store, pid, fid)
    return d / "a0.json", d / "fg.bin"


def invalidate_a0(store, pid: str, fid: str = "0") -> None:
    j, b = _a0_paths(store, pid, fid)
    j.unlink(missing_ok=True)
    b.unlink(missing_ok=True)


def get_a0(store, pid: str, rgba: np.ndarray, fid: str = "0",
           key: dict[str, str] | None = None, bg_remove: str = "auto") -> A0Result:
    """A0 result for one frame, cached on disk.

    v0.4.2: the cache entry carries the frame's ``source_hash`` +
    ``mask_version`` (``key``).  When either changed the entry misses and A0 is
    recomputed, so a replaced source or a new protection mask never reuses the
    previous background mask.
    v0.5.7: ``bg_remove="off"`` keeps the whole image opaque (fg all True) and
    is part of the cache key ("auto" | "off"), so toggling it re-runs A0.
    """
    from . import cache as cache_mod

    bg_off = str(bg_remove).lower() == "off"
    jp, bp = _a0_paths(store, pid, fid)
    h, w = rgba.shape[:2]
    if jp.exists() and bp.exists():
        meta = json.loads(jp.read_text(encoding="utf-8"))
        if (meta.get("w") == w and meta.get("h") == h
                and (key is None or cache_mod.key_matches(meta, key))):
            cache_mod.COUNTERS["a0_hit"] += 1
            bits = np.unpackbits(np.frombuffer(bp.read_bytes(), dtype=np.uint8))[: w * h]
            fg = bits.reshape(h, w).astype(bool)
            rgba, _ = denoise_if_noisy(rgba)  # v0.2.5 Step 3: same input A0 judged
            base = A0Result(rgba, fg, meta.get("bg_mode", "unknown"),
                            float(meta.get("bg_confidence", 0.0)), None,
                            list(meta.get("warnings", [])))
            # v0.5.5: applied HITL suggestions narrow the foreground mask
            return _apply_hitl_mask(store, pid, fid, base)
    cache_mod.COUNTERS["a0_miss"] += 1
    warns: list[str] = []
    a0 = step_a0(rgba, tau_bg=DEFAULT_PARAMS["tau_bg"],
                 alpha_threshold=DEFAULT_PARAMS["alpha_threshold"], warnings_out=warns)
    fg = np.ones((h, w), dtype=bool) if bg_off else a0.fg
    bg_mode = "off" if bg_off else a0.bg_mode
    jp.parent.mkdir(parents=True, exist_ok=True)
    bp.write_bytes(np.packbits(fg.reshape(-1)).tobytes())
    meta_out = {"w": w, "h": h, "bg_mode": bg_mode,
                "bg_confidence": a0.bg_confidence, "warnings": warns}
    if key is not None:
        meta_out.update(key)
    jp.write_text(json.dumps(meta_out, ensure_ascii=False), encoding="utf-8")
    base = A0Result(rgba, fg, bg_mode, a0.bg_confidence, None, warns)
    return _apply_hitl_mask(store, pid, fid, base)


def _a1_path(store, pid: str, fid: str = "0"):
    from .frames import state_dir

    return state_dir(store, pid, fid) / "a1.json"


def save_a1(store, pid: str, fid: str, key: dict[str, str], candidates: list[dict[str, Any]]) -> None:
    """v0.4.2: cache the frame's A1 candidate cards under its cache key."""
    p = _a1_path(store, pid, fid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"key": key, "candidates": candidates}, ensure_ascii=False), encoding="utf-8")


def get_a1(store, pid: str, fid: str, key: dict[str, str]) -> list[dict[str, Any]] | None:
    from . import cache as cache_mod

    p = _a1_path(store, pid, fid)
    if not p.exists():
        cache_mod.COUNTERS["a1_miss"] += 1
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        cache_mod.COUNTERS["a1_miss"] += 1
        return None
    if not cache_mod.key_matches(d.get("key"), key):
        cache_mod.COUNTERS["a1_miss"] += 1
        return None
    cache_mod.COUNTERS["a1_hit"] += 1
    return list(d.get("candidates") or [])


# --- v0.5.5: A0 HITL suggestions (cached per source) ---------------------------

def _suggest_path(store, pid: str, fid: str = "0"):
    from .frames import state_dir

    return state_dir(store, pid, fid) / "a0_suggest.json"


def hitl_has_undo(store, pid: str, fid: str) -> bool:
    from . import hitl as hitl_mod

    return bool(hitl_mod.load(store, pid, fid).get("undo"))


def get_a0_suggestions(store, pid: str, fid: str, rgba: np.ndarray,
                       a0: A0Result) -> list[dict[str, Any]]:
    """Raw A0 suggestion candidates of the frame (masks included), cached by source_hash.

    Detection itself never changes ``a0.fg``.  The result is stored packed in
    ``a0_suggest.json`` next to the A0 cache so a preview on a clean frame does
    not re-run the detectors.
    """
    from . import cache as cache_mod
    from . import frames as frames_mod

    src = frames_mod.source_path(store, pid, fid)
    sh = cache_mod.source_hash(src)
    p = _suggest_path(store, pid, fid)
    h, w = rgba.shape[:2]
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if (d.get("source_hash") == sh and d.get("w") == w and d.get("h") == h
                    and d.get("scope_v") == WM_SCOPE_VERSION):
                out = []
                for it in d.get("items", []):
                    bits = np.unpackbits(np.frombuffer(base64.b64decode(it["mask_b64"]),
                                                       dtype=np.uint8))[: h * w]
                    item = dict(it)
                    item.pop("mask_b64", None)
                    item["mask"] = bits.reshape(h, w).astype(bool)
                    out.append(item)
                return out
        except Exception:
            pass
    from ..preprocess import detect_a0_suggestions

    if hitl_has_undo(store, pid, fid):
        # a mask is applied: detect on the source-level (unmasked) foreground
        a0 = _a0_base(store, pid, fid, rgba)
    raw = detect_a0_suggestions(a0.rgba, a0)
    _attach_wm_scopes(raw, a0.fg)
    items = []
    for it in raw:
        m = it.get("mask")
        entry = {k: v for k, v in it.items() if k != "mask"}
        entry["mask_b64"] = _b64(np.packbits(np.ascontiguousarray(m.reshape(-1).astype(np.uint8))).tobytes())
        items.append(entry)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"source_hash": sh, "w": w, "h": h, "scope_v": WM_SCOPE_VERSION,
                                 "items": items},
                                ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return raw


# --- v0.6.5: corner-watermark apply scope -------------------------------------
# The corner mark sits on a soft halo: applying only the core leaves fringe
# pixels that show up as a ghost outline in the 1x grid, while growing the mask
# can eat into the sprite if the mark touches the subject.  The user picks the
# scope (0 = core only, 2/4/6 px growth inside the corner zone) and sees the
# exact pixel count that will be deleted BEFORE pressing Apply.
WM_SCOPES = (0, 2, 4, 6)
WM_SCOPE_VERSION = 1


def _attach_wm_scopes(raw: list[dict[str, Any]], fg: np.ndarray) -> None:
    """Add ``scope_options`` [{scope, pixels, ratio, added}] to a corner_watermark item."""
    from ..preprocess import dilate_corner_watermark

    total = float(fg.sum()) if fg is not None else 0.0
    for it in raw or []:
        if it.get("kind") != "corner_watermark" or it.get("mask") is None:
            continue
        core = it["mask"]
        core_px = int(core.sum())
        base = {"kind": "corner_watermark", "pixels": core_px, "mask": core}
        opts = [{"scope": 0, "pixels": core_px, "added": 0,
                 "ratio": round(core_px / max(1.0, total), 4)}]
        for r in WM_SCOPES[1:]:
            try:
                d = dilate_corner_watermark(fg, base, int(r))
            except Exception:
                break
            px = int(d.get("pixels", core_px))
            opts.append({"scope": int(r), "pixels": px, "added": max(0, px - core_px),
                         "ratio": round(px / max(1.0, total), 4)})
        it["scope_options"] = opts


def apply_a0_suggestion(store, pid: str, fid: str, kind: str,
                        scope: int = 0) -> dict[str, Any] | None:
    """Push one suggestion mask on the frame's undo stack (no preview here).

    ``scope`` (v0.6.5, corner_watermark only) grows the mask by that many px
    inside the corner zone before applying; 0 keeps the detected core.
    """
    from . import frames as frames_mod
    from . import hitl as hitl_mod

    state = frames_mod.load_state(store, pid, fid)
    src = frames_mod.source_path(store, pid, fid)
    if state is None or src is None:
        raise InputError("E_NO_IMAGE", "no image uploaded")
    from . import cache as cache_mod

    # A0 base (without applied masks): suggestions are detected on the raw fg
    rgba = load_rgba_cached(store, pid, src)
    h, w = rgba.shape[:2]
    base_a0 = _a0_base(store, pid, fid, rgba)
    raw = get_a0_suggestions(store, pid, fid, base_a0.rgba, base_a0)
    scope = int(scope or 0)
    if scope < 0 or scope > 16:
        raise InputError("E_BAD_REQUEST", "scope out of range")
    for s in raw:
        if s.get("kind") == kind and s.get("mask") is not None:
            mask = s["mask"]
            info = dict(s)
            if kind == "corner_watermark" and scope > 0:
                from ..preprocess import dilate_corner_watermark

                det = dilate_corner_watermark(base_a0.fg, {"kind": kind,
                                                          "pixels": int(mask.sum()),
                                                          "mask": mask}, scope)
                mask = det["mask"]
                info["pixels"] = int(mask.sum())
                info["ratio"] = round(float(mask.sum()) / max(1.0, float(base_a0.fg.sum())), 4)
                info["bbox"] = det.get("bbox", s.get("bbox"))
            info["scope"] = scope
            return hitl_mod.push_applied(store, pid, fid, kind, mask, info)
    return None


def apply_wand(store, pid: str, fid: str, x: int, y: int,
               delta_e: float = 0.08) -> dict[str, Any] | None:
    """v0.5.7: one-click background eraser (magic wand).

    Flood-fills the frame's SOURCE image 4-connected from the clicked source
    pixel within OKLab ``delta_e`` and pushes the region on the frame's undo
    stack (kind ``magic_wand``), exactly like an applied A0 suggestion — one
    Undo restores it and the frame stays isolated.
    """
    from . import frames as frames_mod
    from . import hitl as hitl_mod
    from ..preprocess import wand_region

    state = frames_mod.load_state(store, pid, fid)
    src = frames_mod.source_path(store, pid, fid)
    if state is None or src is None:
        raise InputError("E_NO_IMAGE", "no image uploaded")
    rgba = load_rgba_cached(store, pid, src)
    h, w = rgba.shape[:2]
    if not (0 <= x < w and 0 <= y < h):
        return None
    mask = wand_region(rgba, int(x), int(y), float(delta_e))
    area = int(mask.sum())
    ys, xs = np.nonzero(mask)
    info = {"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
            "ratio": round(area / max(1.0, float(h * w)), 4)}
    return hitl_mod.push_applied(store, pid, fid, hitl_mod.WAND_KIND, mask, info)


def _a0_base(store, pid: str, fid: str, rgba: np.ndarray) -> A0Result:
    """A0 result of the frame's source without any HITL-applied mask."""
    from ..preprocess import step_a0
    from ..schemas import DEFAULT_PARAMS

    warns: list[str] = []
    a0 = step_a0(rgba, tau_bg=DEFAULT_PARAMS["tau_bg"],
                 alpha_threshold=DEFAULT_PARAMS["alpha_threshold"], warnings_out=warns)
    return A0Result(a0.rgba, a0.fg, a0.bg_mode, a0.bg_confidence, None, warns)


def _apply_hitl_mask(store, pid: str, fid: str, a0: A0Result) -> A0Result:
    """Intersect the frame's foreground mask with the applied HITL masks."""
    from . import hitl as hitl_mod

    h, w = a0.fg.shape
    am = hitl_mod.applied_mask(store, pid, fid, h, w)
    if am is None:
        return a0
    fg = a0.fg & ~am
    return A0Result(a0.rgba, fg, a0.bg_mode, a0.bg_confidence, None, list(a0.warnings or []))


# --- result payload ----------------------------------------------------------

def _grid_dict(res: StageAResult) -> dict[str, Any]:
    g = res.grid
    return {
        "pitch_x": float(g.pitch_x), "pitch_y": float(g.pitch_y),
        "phase_x": float(g.phase_x), "phase_y": float(g.phase_y),
        "cols": int(res.idx.shape[1]), "rows": int(res.idx.shape[0]),
    }


def result_payload(res: StageAResult, *, revision: int, image: dict[str, Any] | None,
                   candidates: list[dict[str, Any]] | None, ambiguous: bool,
                   params: dict[str, Any]) -> dict[str, Any]:
    idx = res.idx
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    pal_rgb = [(int(r), int(g), int(b)) for r, g, b in res.palette.rgb]
    png = encode_indexed_png(cols, rows, pal_rgb, idx.tobytes(), deterministic=True)
    idx0 = float((idx == 0).mean()) if idx.size else 0.0
    rep = res.report
    out = {
        "revision": revision,
        "image": image or {},
        "size": [cols, rows],
        "grid": _grid_dict(res),
        "ambiguous": bool(ambiguous),
        "bg_mode": rep.bg_mode,
        "bg_confidence": float(rep.bg_confidence),
        "warnings": list(rep.warnings),
        "palette_hex": list(rep.palette_hex),
        "palette_size": len(rep.palette_hex),
        "idx0_ratio": round(idx0, 4),
        "topology_fixes": len(rep.topology_fixes or []),
        "timings_ms": dict(rep.timings_ms),
        "mixel_warning": dict(rep.mixel_warning) if rep.mixel_warning else {"warn": False, "mixed_cells": 0, "fg_cells": 0, "ratio": 0.0},
        "png_b64": _b64(png),
        "idx_b64": _b64(idx.tobytes()),
        "params": params,
    }
    if candidates is not None:
        out["candidates"] = candidates
    return out


def attach_hitl(payload: dict[str, Any], store, pid: str, fid: str,
                rgba: np.ndarray, a0: A0Result) -> None:
    """v0.5.5: add the frame's A0 suggestion list and undo depth to a payload."""
    from . import hitl as hitl_mod

    try:
        raw = get_a0_suggestions(store, pid, fid, a0.rgba, a0)
    except Exception:
        raw = []
    applied = {e.get("kind") for e in hitl_mod.load(store, pid, fid).get("undo", [])}
    raw_not_applied = [s for s in raw if s.get("kind") not in applied]
    payload["a0_suggestions"] = hitl_mod.filter_suggestions(store, pid, fid, raw_not_applied)
    payload["hitl_undo"] = hitl_mod.undo_depth(store, pid, fid)
    payload["hitl_applied"] = sorted(applied)


def mask_keys(store, pid: str, rows: int, cols: int, fid: str = "0") -> list[str]:
    """The saved protection mask as "r:c" keys for the studio UI."""
    prot = load_protected(store, pid, rows, cols, fid)
    if prot is None:
        return []
    ys, xs = np.nonzero(prot)
    return [f"{int(y)}:{int(x)}" for y, x in zip(ys, xs)]


def mask_keys_for(store, pid: str, fid: str, rows: int, cols: int) -> list[str]:
    return mask_keys(store, pid, rows, cols, fid)


def _thumb_b64(res: StageAResult) -> str:
    rows, cols = int(res.idx.shape[0]), int(res.idx.shape[1])
    pal_rgb = [(int(r), int(g), int(b)) for r, g, b in res.palette.rgb]
    png = encode_indexed_png(cols, rows, pal_rgb, res.idx.tobytes(), deterministic=True)
    return _b64(png)


def cand_cache_key(ci: int, ps, outline: str, dither: bool,
                   pitch_x: float, pitch_y: float, phase_x: float, phase_y: float,
                   cols: int, rows: int, orph: float, prot_cells: int,
                   palette_lock: bool, fkey: dict) -> list:
    """v2.5 round 12: the inputs a candidate render depends on (cache identity)."""
    return [
        "cand", int(ci), ps, outline, bool(dither),
        round(float(pitch_x), 6), round(float(pitch_y), 6),
        round(float(phase_x), 6), round(float(phase_y), 6),
        int(cols), int(rows), round(float(orph), 6),
        int(prot_cells), bool(palette_lock),
        fkey.get("source_hash"), fkey.get("mask_version"),
        fkey.get("hitl_version"), fkey.get("bg_remove"),
    ]


def _cand_cache_path(store, pid: str, fid: str, ci: int):
    from .frames import state_dir

    return state_dir(store, pid, fid) / "cand_cache" / f"{ci}.json"


def load_cand_cache(store, pid: str, fid: str, ci: int, key: list) -> dict[str, Any] | None:
    """v2.5 round 12: the rendered result of one candidate, keyed by its inputs."""
    p = _cand_cache_path(store, pid, fid, ci)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if d.get("key") != key:
        return None
    payload = d.get("payload")
    return payload if isinstance(payload, dict) else None


def save_cand_cache(store, pid: str, fid: str, ci: int, key: list,
                    payload: dict[str, Any]) -> None:
    p = _cand_cache_path(store, pid, fid, ci)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = {k: v for k, v in payload.items() if k != "candidates"}
    p.write_text(json.dumps({"key": key, "payload": body}, ensure_ascii=False),
                 encoding="utf-8")


def clear_cand_cache(store, pid: str, fid: str = "0") -> None:
    from .frames import state_dir

    d = state_dir(store, pid, fid) / "cand_cache"
    if d.exists():
        for f in d.glob("*.json"):
            f.unlink(missing_ok=True)


def _pair_gap_ambiguous(pairs: list[dict[str, Any]]) -> bool:
    """v0.3.0 Step 1: top-1 vs top-2 candidate score gap < 0.03 counts as ambiguous."""
    if len(pairs) < 2:
        return False
    try:
        return float(pairs[0].get("score", 0.0)) - float(pairs[1].get("score", 0.0)) < 0.03
    except (TypeError, ValueError):
        return False


def _grid_override(pair: dict[str, Any]) -> dict[str, Any]:
    return {
        "pitch_x": pair["pitch_x"], "pitch_y": pair["pitch_y"],
        "phase_x": pair["phase_x"], "phase_y": pair["phase_y"],
        "cols": pair["cols"], "rows": pair["rows"],
        "score": pair.get("score", 0.0),
    }



# --- protection mask (A-18) ---------------------------------------------------

MASK_FID = "0"


def load_protected(store, pid: str, rows: int, cols: int, fid: str = "0") -> np.ndarray | None:
    """Load the saved studio protection mask (frames/{fid}/mask) as a bool grid.

    The mask is stored in logical cell space (cols x rows). If the requested
    grid differs (e.g. pixelize target size), it is nearest-resampled.
    """
    m = store.load_mask(pid, fid if fid else MASK_FID)
    if m is None:
        return None
    raw, meta = m
    w, h = int(meta.get("w", 0)), int(meta.get("h", 0))
    if w <= 0 or h <= 0 or len(raw) != w * h:
        return None
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w).astype(bool)
    if not arr.any():
        return None
    if arr.shape == (rows, cols):
        return arr
    ry = np.clip((np.arange(rows) * h) // max(1, rows), 0, h - 1)
    rx = np.clip((np.arange(cols) * w) // max(1, cols), 0, w - 1)
    return arr[np.ix_(ry, rx)]


def _candidate_plan(pairs: list[dict[str, Any]], img_w: int, img_h: int) -> list[dict[str, Any]]:
    """v2.5 re-check 9/10: candidate ordering shared with face-texture snapping."""
    from ..grid_recover import candidate_plan

    return candidate_plan(pairs, img_w, img_h)


# --- upload ------------------------------------------------------------------

def handle_upload(store, pid: str, data: bytes, filename: str, mime: str,
                  palette_size: int | None = None, orphan_max_delta_e: float = 0.15,
                  mode: str = "snap", target_size: int | None = None,
                  cancel_event=None, force_snap: bool = False,
                  snap_max_pixels: int | None = None) -> dict[str, Any]:
    """Save the source image, run A0+A1 once and render the top-3 candidates.

    v0.4.0: ``mode="pixelize"`` skips the heavy Snap A1 recovery entirely and
    runs the pixelize pipeline straight away (fast path for large illustrations).
    v0.4.1: ``cancel_event`` cooperatively aborts A0..A4; the snapshot is committed
    in one short locked step only after a final cancel check.
    v0.5.6: a Snap upload with max(w, h) > 1024 switches to Pixelize at once
    (target = the given slider value, default 64) and reports
    ``auto_pixelized = {w, h, target_size}``.  ``force_snap=True`` (the Studio
    "Retry with Snap" button) runs the Snap path with its 6 s budget instead.
    """
    from ..cancel import check_cancel, resolve_upload_mode, snap_time_budget
    from ..filename_safety import sanitize_filename
    from . import progress as progress_mod

    filename = sanitize_filename(filename, "upload.png")
    path = store.save_source_image(pid, data, filename, mime)
    progress_mod.set_progress(pid, "upload")
    try:
        rgba = load_rgba(path)
    except InputError as e:
        # remove the bad upload so the project stays empty
        for f in (path, path.parent / "source.json"):
            f.unlink(missing_ok=True)
        progress_mod.clear_progress(pid)
        raise
    check_cancel(cancel_event)
    # v0.5.6: high-res Snap → Pixelize (before A0 so the mode is fixed early)
    _w0, _h0 = int(rgba.shape[1]), int(rgba.shape[0])
    mode, target_size, auto_pz = resolve_upload_mode(
        mode, _w0, _h0, target_size, force_snap=force_snap,
        snap_max_pixels=snap_max_pixels)
    auto_info = ({"w": _w0, "h": _h0, "target_size": int(target_size or 0)}
                 if auto_pz else None)
    invalidate_a0(store, pid)
    from . import hitl as hitl_mod

    hitl_mod.clear(store, pid, "0")   # v0.5.5: a new source resets HITL state
    progress_mod.set_progress(pid, "a0")
    from . import cache as cache_mod

    fkey0 = cache_mod.frame_key(store, pid, "0", bg_remove="auto")
    a0 = get_a0(store, pid, rgba, "0", key=fkey0, bg_remove="auto")
    rgba = a0.rgba  # v0.2.5 Step 3: A0 may have denoised the source
    check_cancel(cancel_event)
    budget = snap_time_budget(rgba.shape[1], rgba.shape[0]) if str(mode) != "pixelize" else None
    if auto_info is not None:
        auto_info["target_size"] = max(2, min(int(target_size or 32), 1024))

    if str(mode) == "pixelize":
        pz_size = max(2, min(int(target_size or 32), 1024))
        progress_mod.set_progress(pid, "a2")
        res = run_stage_a(
            rgba, mode="pixelize", target_size=pz_size, palette_size=palette_size,
            a0_result=a0, orphan_max_delta_e=orphan_max_delta_e,
            progress_cb=lambda st: progress_mod.set_progress(pid, st),
            cancel_event=cancel_event,
        )
        thumb = _thumb_b64(res)
        cols, rows = int(res.idx.shape[1]), int(res.idx.shape[0])
        image = {"w": int(rgba.shape[1]), "h": int(rgba.shape[0]),
                 "filename": filename, "url": f"/api/projects/{pid}/source"}
        params = {"candidate_index": 0, "palette_size": palette_size, "outline": "none",
                  "dither": False, "phase_dx": 0.0, "phase_dy": 0.0,
                  "orphan_max_delta_e": float(orphan_max_delta_e),
                  "mode": "pixelize", "target_size": pz_size, "bg_remove": "auto"}
        cand = [{"index": 0, "pitch_x": float(res.grid.pitch_x), "pitch_y": float(res.grid.pitch_y),
                 "phase_x": float(res.grid.phase_x), "phase_y": float(res.grid.phase_y),
                 "cols": cols, "rows": rows, "score": float(res.grid.score_dp),
                 "thumb_b64": thumb, "fallback": True}]
        state = {"image": image, "ambiguous": False, "candidates": cand,
                 "selected": {"index": 0, "grid": _grid_dict(res)},
                 "params": params, "manual": None, "upload_mode": "pixelize",
                 "auto_pixelized": auto_info}
        state["auto_pixelized"] = dict(auto_info) if auto_info is not None else None
        rev = int(store.read_meta(pid).get("revision", 1))
        state["result"] = result_payload(res, revision=rev, image=image,
                                         candidates=cand, ambiguous=False, params=params)
        attach_hitl(state["result"], store, pid, "0", a0.rgba, a0)
        store.clear_mask(pid, MASK_FID)
        state["result"]["protected_keys"] = []
        state["result"]["frame_id"] = "0"
        state["result"]["revision"] = rev
        if auto_info is not None:
            state["result"]["auto_pixelized"] = dict(auto_info)
        from . import compute as compute_mod

        with compute_mod.commit_lock(pid):
            check_cancel(cancel_event)
            frames = __import__("gridlock.server.frames", fromlist=["frames"])
            frames.save_state(store, pid, "0", state)
        try:
            from . import sheet as sheet_mod

            sheet_mod.register_main(store, pid, filename)
        except Exception:  # noqa: BLE001 - record the failure instead of swallowing it
            state["result"].setdefault("warnings", []).append("sheet_register_failed")
        progress_mod.set_progress(pid, "done")
        trim_heap()
        return state["result"]

    progress_mod.set_progress(pid, "a1")
    t1 = time.perf_counter()
    grid = recover_grid(rgba, a0.fg, w_alpha=DEFAULT_PARAMS["w_alpha"],
                        w_e=DEFAULT_PARAMS["w_e"], w_w=DEFAULT_PARAMS["w_w"],
                        lambda_cell=DEFAULT_PARAMS["lambda_cell"],
                        cancel_event=cancel_event, time_budget_s=budget)
    a1_ms = (time.perf_counter() - t1) * 1000
    progress_mod.set_progress(pid, "candidates")
    pairs = list(grid.top_pairs) or [{
        "score": float(grid.score_dp), "pitch_x": float(grid.pitch_x),
        "pitch_y": float(grid.pitch_y), "phase_x": float(grid.phase_x),
        "phase_y": float(grid.phase_y), "cols": int(grid.cols), "rows": int(grid.rows),
    }]

    ps = palette_size if palette_size in (8, 16, 32) else None
    candidates: list[dict[str, Any]] = []
    chosen_res: StageAResult | None = None
    chosen_pair: dict[str, Any] | None = None
    chosen_index = 0

    # v2.5 owner re-check 9 (problem 1): a candidate grid with at least
    # DENSE_CELL_THRESHOLD cells runs under the 20 s Stage-A budget and may time
    # out.  One candidate's timeout must not fail the upload, and the auto
    # candidates must include pitch-escalated variants (x1.5 and the smallest
    # integer scale that drops below the threshold) so a dense image (e.g. a
    # 1344x756 dragon at pitch 2) still opens without typing a pitch by hand.
    from ..cancel import BudgetExceeded, CANDIDATE_AUTO_MAX_CELLS

    img_w, img_h = int(rgba.shape[1]), int(rgba.shape[0])
    plan = _candidate_plan(pairs, img_w, img_h)

    # v2.5 round 13 (owner re-check 13): judge by cell count BEFORE rendering.
    # A candidate denser than CANDIDATE_AUTO_MAX_CELLS (150,000) can burn the
    # 20 s dense budget for nothing (owner's dragon: pitch 2 673x379 = 255,067
    # cells failed after the budget, then pitch 3 = 113,597 cells took 6.7 s).
    # Only the best-scoring candidate at or below the cap is rendered on the
    # first screen (dragon: pitch 3); denser ones stay pending
    # (pending_reason="dense_grid") and are computed only when clicked.  If no
    # candidate is at or below the cap, the least dense one is attempted so the
    # first screen is never empty.
    def _cells(pair: dict[str, Any]) -> int:
        return int(pair["cols"]) * int(pair["rows"])

    attempt_order = [i for i, e in enumerate(plan)
                     if _cells(e["pair"]) <= CANDIDATE_AUTO_MAX_CELLS]
    if not attempt_order and plan:
        attempt_order = [min(range(len(plan)), key=lambda i: _cells(plan[i]["pair"]))]
    pick_i: int | None = attempt_order[0] if attempt_order else None

    for i, entry in enumerate(plan):
        check_cancel(cancel_event)
        pair = entry["pair"]
        idx = len(candidates)
        base = {
            "index": idx,
            "pitch_x": float(pair["pitch_x"]), "pitch_y": float(pair["pitch_y"]),
            "phase_x": float(pair["phase_x"]), "phase_y": float(pair["phase_y"]),
            "cols": int(pair["cols"]), "rows": int(pair["rows"]),
            "score": float(pair.get("score", 0.0)),
        }
        dense = _cells(pair) > CANDIDATE_AUTO_MAX_CELLS
        if i != pick_i or chosen_res is not None:
            # pending candidates say WHY they are pending: "dense_grid" (over
            # the auto-attempt cell cap, never auto-attempted) or
            # "click_to_compute" (eligible, rendered after the chosen one).
            pending = {**base, "thumb_b64": None, "pending": True,
                       "pending_reason": "dense_grid" if dense else "click_to_compute"}
            if entry.get("escalated"):
                pending["escalated"] = True
            candidates.append(pending)
        else:
            t_cand = time.perf_counter()
            try:
                res = run_stage_a(rgba, palette_size=ps, a0_result=a0,
                                  grid_override=_grid_override(pair),
                                  orphan_max_delta_e=orphan_max_delta_e,
                                  progress_cb=lambda st: progress_mod.set_progress(pid, st),
                                  cancel_event=cancel_event)
            except BudgetExceeded as e:
                det = e.details() if hasattr(e, "details") else {"reason": str(e)}
                candidates.append({**base, "thumb_b64": None, "failed": True,
                                   "reason": "dense_grid_budget",
                                   "message": str(e), "budget": det,
                                   "ms": round((time.perf_counter() - t_cand) * 1000, 1)})
                nxt = [j for j in attempt_order if j > i]
                pick_i = nxt[0] if nxt else None
                continue
            cand = {**base,
                    "cols": int(res.idx.shape[1]), "rows": int(res.idx.shape[0]),
                    "thumb_b64": _thumb_b64(res),
                    "ms": round((time.perf_counter() - t_cand) * 1000, 1)}
            if entry.get("escalated"):
                cand["escalated"] = True
            candidates.append(cand)
            chosen_res = res
            chosen_pair = pair
            chosen_index = idx
        if chosen_res is not None and len(candidates) >= max(3, chosen_index + 1):
            break

    if chosen_res is None:
        # every candidate hit the dense-grid budget: surface the first recorded
        # budget error (with its hint) so the upload fails with the real reason
        first = next((c for c in candidates if c.get("budget")), None)
        det = (first or {}).get("budget") or {}
        raise BudgetExceeded(
            str(det.get("reason") or "dense_grid_budget_exceeded"),
            phase=det.get("phase"), budget_s=det.get("budget_s"),
            elapsed_s=det.get("elapsed_s"), grid=det.get("grid"),
            hint=det.get("hint"))

    chosen_res.report.timings_ms["a1_ms"] = round(a1_ms, 2)
    image = {"w": int(rgba.shape[1]), "h": int(rgba.shape[0]),
             "filename": filename, "url": f"/api/projects/{pid}/source"}
    params = {"candidate_index": chosen_index, "palette_size": ps, "outline": "none",
              "dither": False, "phase_dx": 0.0, "phase_dy": 0.0,
              "orphan_max_delta_e": float(orphan_max_delta_e), "bg_remove": "auto"}
    state = {
        "image": image,
        "ambiguous": bool(grid.ambiguous) or _pair_gap_ambiguous(pairs),
        "candidates": candidates,
        "selected": {"index": chosen_index, "grid": _grid_override(chosen_pair)},
        "params": params,
        "manual": None,
    }
    rev = int(store.read_meta(pid).get("revision", 1))
    state["result"] = result_payload(chosen_res, revision=rev, image=image,
                                     candidates=candidates,
                                     ambiguous=bool(state["ambiguous"]),
                                     params=params)
    attach_hitl(state["result"], store, pid, "0", a0.rgba, a0)
    # A-18: a new image invalidates the old protection mask (it belongs to the old grid)
    store.clear_mask(pid, MASK_FID)
    state["result"]["protected_keys"] = []
    state["result"]["frame_id"] = "0"
    state["result"]["revision"] = rev
    state["upload_mode"] = "snap"
    state["auto_pixelized"] = None
    from . import cache as cache_mod
    from . import compute as compute_mod

    with compute_mod.commit_lock(pid):
        check_cancel(cancel_event)
        from . import frames as frames_mod

        frames_mod.save_state(store, pid, "0", state)
        try:
            save_a1(store, pid, "0", fkey0, candidates)
        except Exception:  # noqa: BLE001 - record the failure instead of swallowing it
            state["result"].setdefault("warnings", []).append("a1_cache_save_failed")
        try:
            fkey_now = cache_mod.frame_key(store, pid, "0", bg_remove="auto")
            save_cand_cache(
                store, pid, "0", chosen_index,
                cand_cache_key(chosen_index, ps, "none", False,
                               chosen_pair["pitch_x"], chosen_pair["pitch_y"],
                               chosen_pair["phase_x"], chosen_pair["phase_y"],
                               int(chosen_res.idx.shape[1]), int(chosen_res.idx.shape[0]),
                               float(orphan_max_delta_e), 0, False, fkey_now),
                state["result"])
        except Exception:  # noqa: BLE001 - 2027-01-01: record, do not swallow
            state["result"].setdefault("warnings", []).append("cand_cache_save_failed")
    # v0.3.0 Step 3: the main upload is sheet frame "0"
    try:
        from . import sheet as sheet_mod

        sheet_mod.register_main(store, pid, filename)
    except Exception:  # noqa: BLE001 - record the failure instead of swallowing it
        state["result"].setdefault("warnings", []).append("sheet_register_failed")
    progress_mod.set_progress(pid, "done")
    trim_heap()
    return state["result"]


# --- preview -----------------------------------------------------------------

def handle_preview(store, pid: str, body: dict[str, Any], fid: str = "0",
                   cancel_event=None) -> dict[str, Any]:
    """v0.4.1: every state read/write is scoped to frame ``fid``."""
    from . import frames as frames_mod
    from ..cancel import snap_time_budget

    if not frames_mod.valid_fid(fid):
        raise InputError("E_BAD_FRAME_ID", "bad frame id")
    state = frames_mod.load_state(store, pid, fid)
    src = frames_mod.source_path(store, pid, fid)
    if state is None or src is None:
        # v0.2.5 Step 2: the legacy zero-grid preview (no image uploaded) was removed.
        raise InputError("E_NO_IMAGE", "no image uploaded")

    from . import cache as cache_mod

    # v0.4.2: the per-frame stage cache is keyed by source_hash + mask_version,
    # so a replaced source or an edited protection mask forces a miss.
    bg_raw = body.get("bg_remove", state.get("params", {}).get("bg_remove", "auto"))
    bg_remove = "off" if str(bg_raw).lower() == "off" else "auto"
    fkey = cache_mod.frame_key(store, pid, fid, bg_remove=bg_remove)
    rgba = load_rgba_cached(store, pid, src)
    a0 = get_a0(store, pid, rgba, fid, key=fkey, bg_remove=bg_remove)
    rgba = a0.rgba  # v0.2.5 Step 3: A0 may have denoised the source

    # v0.4.2: A1 candidate cards come from the frame's keyed cache; the saved
    # state candidates are the fallback when the cache key changed.
    cand = get_a1(store, pid, fid, fkey)
    if cand is None:
        cand = state.get("candidates") or []
    ci = int(body.get("candidate_index", state.get("selected", {}).get("index", 0)))
    ci = max(0, min(ci, len(cand) - 1)) if cand else 0
    # v2.5 round 12: a failed candidate (dense-grid budget) is retried when it
    # is clicked — preview runs its grid again and clears the failure on
    # success, or records it again on the next timeout.
    pair = cand[ci] if cand else state["result"]["grid"]
    pitch_x = float(body.get("pitch_x", pair["pitch_x"]))
    pitch_y = float(body.get("pitch_y", pair["pitch_y"]))
    phase_x = float(pair.get("phase_x", state["result"]["grid"]["phase_x"]))
    phase_y = float(pair.get("phase_y", state["result"]["grid"]["phase_y"]))
    # phase nudges are given in cells (slider -0.5..0.5)
    phase_x += float(body.get("phase_dx", 0.0)) * pitch_x
    phase_y += float(body.get("phase_dy", 0.0)) * pitch_y

    cols = int(body.get("cols", 0)) or int(math.ceil((rgba.shape[1] - phase_x) / pitch_x))
    rows = int(body.get("rows", 0)) or int(math.ceil((rgba.shape[0] - phase_y) / pitch_y))
    cols = max(1, min(cols, 4096))
    rows = max(1, min(rows, 4096))

    ps_raw = body.get("palette_size", state.get("params", {}).get("palette_size"))
    if isinstance(ps_raw, str) and ps_raw.lower() == "auto":
        ps = None
    elif ps_raw in (8, 16, 32, "8", "16", "32"):
        ps = int(ps_raw)
    else:
        ps = None

    outline = str(body.get("outline", "none") or "none")
    if outline not in ("none", "auto"):
        outline = "none"
    dither = bool(body.get("dither", False))
    orph = float(body.get("orphan_max_delta_e",
                           state.get("params", {}).get("orphan_max_delta_e", 0.15)))

    # v0.3.0 Step 1: manual grid override (skip A1, phase scan only)
    manual = state.get("manual")
    if "manual" in body:
        raw = body.get("manual")
        manual = raw if isinstance(raw, dict) and raw.get("kind") in ("grid", "pitch") else None
    elif "manual_grid" in body or "manual_pitch" in body:
        if body.get("manual_grid"):
            g = body["manual_grid"]
            if isinstance(g, (list, tuple)) and len(g) == 2:
                manual = {"kind": "grid", "cols": int(g[0]), "rows": int(g[1])}
            elif isinstance(g, dict):
                manual = {"kind": "grid", "cols": int(g.get("cols", 0)), "rows": int(g.get("rows", 0))}
        elif body.get("manual_pitch"):
            p_ = body["manual_pitch"]
            if isinstance(p_, (list, tuple)) and len(p_) == 2:
                manual = {"kind": "pitch", "pitch_x": float(p_[0]), "pitch_y": float(p_[1])}
            elif isinstance(p_, (int, float)):
                manual = {"kind": "pitch", "pitch_x": float(p_), "pitch_y": float(p_)}

    mode = str(body.get("mode", "snap") or "snap")
    if mode not in ("snap", "pixelize"):
        mode = "snap"
    palette_lock = None
    if body.get("palette_lock"):
        edited = frames_mod.edited_palette(store, pid, fid, state)
        if edited is None:
            edited = store.load_palette(pid) if fid == "0" else None
        if edited:
            palette_lock = [hex_to_rgb(h) for h in edited]

    from . import progress as progress_mod

    def _pg(step: str) -> None:
        progress_mod.set_progress(pid, step)

    # v0.4.1: Snap high-res guard — only for max(w, h) > 1024 in snap mode
    budget = snap_time_budget(rgba.shape[1], rgba.shape[0]) if mode == "snap" else None

    prot = None
    cache_key = None
    cached_payload = None
    if mode == "pixelize":
        target = int(body.get("target_size", 32) or 32)
        target = max(2, min(target, 1024))
        from ..pipeline import pixelize_dims

        pz_cols, pz_rows = pixelize_dims(rgba.shape[1], rgba.shape[0], target)
        prot = load_protected(store, pid, pz_rows, pz_cols, fid)
        _pg("a2")
        res = run_stage_a(
            rgba, mode="pixelize", target_size=target, palette_size=ps,
            a0_result=a0, outline_mode=outline, dither=dither,
            orphan_max_delta_e=orph, palette_lock=palette_lock,
            protected=prot, progress_cb=_pg, cancel_event=cancel_event,
        )
    elif manual is not None and manual.get("kind") == "grid":
        try:
            mcols, mrows = int(manual.get("cols", 0)), int(manual.get("rows", 0))
        except (TypeError, ValueError, OverflowError):
            raise InputError("E_BAD_GRID_OVERRIDE", "bad manual grid")
        if not (1 <= mcols <= 1024 and 1 <= mrows <= 1024):
            raise InputError("E_BAD_GRID_OVERRIDE",
                             f"grid must be 1..1024 (got {mcols}x{mrows})")
        cols, rows = mcols, mrows
        prot = load_protected(store, pid, rows, cols, fid)
        res = run_stage_a(
            rgba, palette_size=ps, a0_result=a0,
            manual_grid=(cols, rows),
            outline_mode=outline, dither=dither, orphan_max_delta_e=orph,
            palette_lock=palette_lock, protected=prot, progress_cb=_pg,
            cancel_event=cancel_event,
        )
    elif manual is not None and manual.get("kind") == "pitch":
        from ..grid_recover import recover_grid_manual

        try:
            mx, my = float(manual.get("pitch_x", 0.0)), float(manual.get("pitch_y", 0.0))
        except (TypeError, ValueError):
            raise InputError("E_BAD_GRID_OVERRIDE", "bad manual pitch")
        if not (math.isfinite(mx) and math.isfinite(my)) or mx < 1.0 or my < 1.0:
            raise InputError("E_BAD_GRID_OVERRIDE", f"pitch must be >= 1.0 (got {mx}, {my})")
        cols = int(math.ceil((rgba.shape[1] - 0.0) / mx))
        rows = int(math.ceil((rgba.shape[0] - 0.0) / my))
        cols = max(1, min(cols, 1024))
        rows = max(1, min(rows, 1024))
        # validate through the shared helper (same bounds as the CLI path)
        recover_grid_manual(rgba, a0.fg, pitch_x=mx, pitch_y=my,
                            w_e=DEFAULT_PARAMS["w_e"], w_w=DEFAULT_PARAMS["w_w"],
                            lambda_cell=DEFAULT_PARAMS["lambda_cell"])
        prot = load_protected(store, pid, rows, cols, fid)
        res = run_stage_a(
            rgba, palette_size=ps, a0_result=a0,
            manual_pitch=(mx, my),
            outline_mode=outline, dither=dither, orphan_max_delta_e=orph,
            palette_lock=palette_lock, protected=prot, progress_cb=_pg,
            cancel_event=cancel_event,
        )
    else:
        prot = load_protected(store, pid, rows, cols, fid)
        # v2.5 round 12: a candidate rendered once is cached per (grid, params,
        # frame key) — clicking the same candidate again returns the cached
        # result instead of re-running Stage A.
        cache_key = cand_cache_key(
            ci, ps, outline, dither, pitch_x, pitch_y, phase_x, phase_y,
            cols, rows, orph, int(prot.sum()) if prot is not None else 0,
            bool(palette_lock), fkey)
        cached_payload = load_cand_cache(store, pid, fid, ci, cache_key)
        if cached_payload is None:
            from ..cancel import BudgetExceeded

            t_prev = time.perf_counter()
            try:
                res = run_stage_a(
                    rgba, palette_size=ps, a0_result=a0,
                    grid_override={"pitch_x": pitch_x, "pitch_y": pitch_y, "phase_x": phase_x,
                                   "phase_y": phase_y, "cols": cols, "rows": rows},
                    outline_mode=outline, dither=dither, orphan_max_delta_e=orph,
                    palette_lock=palette_lock, protected=prot, progress_cb=_pg,
                    cancel_event=cancel_event, time_budget_s=budget,
                )
            except BudgetExceeded as e:
                det = e.details() if hasattr(e, "details") else {"reason": str(e)}
                if cand and ci < len(cand):
                    c = dict(cand[ci])
                    c.pop("pending", None)
                    c.pop("pending_reason", None)
                    c.update({"thumb_b64": None, "failed": True,
                              "reason": "dense_grid_budget", "message": str(e),
                              "budget": det,
                              "ms": round((time.perf_counter() - t_prev) * 1000, 1)})
                    cand[ci] = c
                    state["candidates"] = cand
                    try:
                        from . import compute as compute_mod2

                        with compute_mod2.commit_lock(pid):
                            frames_mod.save_state(store, pid, fid, state)
                        save_a1(store, pid, fid, fkey, cand)
                    except Exception:  # noqa: BLE001
                        pass
                raise
            if cand and ci < len(cand):
                c = dict(cand[ci])
                if c.get("pending") or c.get("failed") or not c.get("thumb_b64"):
                    c.pop("pending", None)
                    c.pop("pending_reason", None)
                    c.pop("failed", None)
                    c.pop("reason", None)
                    c.pop("message", None)
                    c.pop("budget", None)
                    c["thumb_b64"] = _thumb_b64(res)
                    c["ms"] = round((time.perf_counter() - t_prev) * 1000, 1)
                    cand[ci] = c
                    state["candidates"] = cand

    g_ = res.grid if cached_payload is None else None
    params = {"candidate_index": ci, "palette_size": ps, "outline": outline,
              "dither": dither, "phase_dx": float(body.get("phase_dx", 0.0)),
              "phase_dy": float(body.get("phase_dy", 0.0)),
              "orphan_max_delta_e": orph, "mode": mode,
              "target_size": int(body.get("target_size", 32) or 32),
              "bg_remove": bg_remove,
              "protected_cells": int(prot.sum()) if prot is not None else 0,
              "manual": manual if mode == "snap" else None}
    rev = int(store.read_meta(pid).get("revision", 1))
    if cached_payload is not None:
        payload = dict(cached_payload)
        payload["candidates"] = cand
        payload["revision"] = rev
        payload["image"] = state.get("image")
        payload["params"] = params
        payload["manual"] = manual if mode == "snap" else None
        payload["frame_id"] = fid
        _pc, _pr = int(payload["size"][0]), int(payload["size"][1])
        payload["protected_keys"] = mask_keys(store, pid, _pr, _pc, fid)
        attach_hitl(payload, store, pid, fid, a0.rgba, a0)
        gsel = dict(payload.get("grid") or {})
        state["result"] = payload
        state["manual"] = manual if mode == "snap" else None
        state["selected"] = {"index": ci, "grid": {
            "pitch_x": float(gsel.get("pitch_x", pitch_x)),
            "pitch_y": float(gsel.get("pitch_y", pitch_y)),
            "phase_x": float(gsel.get("phase_x", phase_x)),
            "phase_y": float(gsel.get("phase_y", phase_y)),
            "cols": _pc, "rows": _pr,
            "score": (pair.get("score", 0.0) if isinstance(pair, dict) else 0.0)}}
        state["params"] = params
        state["cache_key"] = fkey
        if cand:
            state["candidates"] = cand
    else:
        payload = result_payload(res, revision=rev, image=state.get("image"),
                                 candidates=cand,
                                 ambiguous=bool(state.get("ambiguous")) and manual is None and mode == "snap",
                                 params=params)
        payload["manual"] = manual if mode == "snap" else None
        payload["frame_id"] = fid
        payload["protected_keys"] = mask_keys(store, pid, res.idx.shape[0], res.idx.shape[1], fid)
        # v0.5.5: suggestion list comes from the source-level A0 (cached by source_hash)
        attach_hitl(payload, store, pid, fid, a0.rgba, a0)
        state["result"] = payload
        state["manual"] = manual if mode == "snap" else None
        state["selected"] = {"index": ci, "grid": {
            "pitch_x": float(g_.pitch_x), "pitch_y": float(g_.pitch_y),
            "phase_x": float(g_.phase_x), "phase_y": float(g_.phase_y),
            "cols": int(res.idx.shape[1]), "rows": int(res.idx.shape[0]),
            "score": pair.get("score", 0.0)}}
        state["params"] = params
        state["cache_key"] = fkey
        if cand:
            state["candidates"] = cand
        if cache_key is not None:
            try:
                save_cand_cache(store, pid, fid, ci, cache_key, payload)
            except Exception:  # noqa: BLE001 - 2027-01-01: record, do not swallow
                payload.setdefault("warnings", []).append("cand_cache_save_failed")
    if cand:
        try:
            save_a1(store, pid, fid, fkey, cand)
        except Exception:  # noqa: BLE001 - record the failure instead of swallowing it
            payload.setdefault("warnings", []).append("a1_cache_save_failed")
    from . import compute as compute_mod

    if cancel_event is not None and cancel_event.is_set():
        from ..cancel import CancelledError

        raise CancelledError("cancelled")
    with compute_mod.commit_lock(pid):
        if cancel_event is not None and cancel_event.is_set():
            from ..cancel import CancelledError

            raise CancelledError("cancelled")
        frames_mod.save_state(store, pid, fid, state)
    progress_mod.set_progress(pid, "done")
    trim_heap()
    return payload


# --- v0.5.9: shared HITL re-render (HTTP app + Pyodide web bridge) -----------

def render_after_hitl(store, pid: str, fid: str, ev=None) -> dict[str, Any]:
    """Re-run the frame's preview with its last params after a HITL change."""
    from . import frames as frames_mod

    st = frames_mod.load_state(store, pid, fid)
    if st is None:
        raise InputError("E_NOT_FOUND", "frame not found")
    params = st.get("params") or {}
    body = {
        "frame_id": fid,
        "candidate_index": int(params.get("candidate_index", st.get("selected", {}).get("index", 0)) or 0),
        "palette_size": params.get("palette_size"),
        "outline": params.get("outline", "none"),
        "dither": bool(params.get("dither", False)),
        "phase_dx": float(params.get("phase_dx", 0.0) or 0.0),
        "phase_dy": float(params.get("phase_dy", 0.0) or 0.0),
        "orphan_max_delta_e": float(params.get("orphan_max_delta_e", 0.15) or 0.15),
        "mode": params.get("mode", "snap"),
        "target_size": int(params.get("target_size", 32) or 32),
        "bg_remove": params.get("bg_remove", "auto"),
        "manual": st.get("manual"),
    }
    if frames_mod.edited_palette(store, pid, fid, st) is not None:
        body["palette_lock"] = True
    return handle_preview(store, pid, body, fid=fid, cancel_event=ev)


# --- export ------------------------------------------------------------------

def _gpl_text(pid: str, pal_hex: list[str]) -> str:
    lines = ["GIMP Palette", f"Name: GridLock {pid}", f"Columns: {min(8, max(1, len(pal_hex)))}",
             "# index 0 is transparent"]
    for i, h in enumerate(pal_hex):
        r, g, b = hex_to_rgb(h)
        lines.append(f"{r:3d} {g:3d} {b:3d}\t{'transparent' if i == 0 else h}")
    return "\n".join(lines) + "\n"


def _remap_indices(idx: np.ndarray, old_hex: list[str], new_hex: list[str]) -> np.ndarray:
    """Map non-zero indices from the old palette to the nearest OKLab colour."""
    old_rgb = np.array([hex_to_rgb(h) for h in old_hex], dtype=np.uint8)
    new_rgb = np.array([hex_to_rgb(h) for h in new_hex], dtype=np.uint8)
    old_lab = rgb8_to_oklab_arr(old_rgb)
    new_lab = rgb8_to_oklab_arr(new_rgb)
    lut = np.zeros(len(old_hex) + 1, dtype=np.uint8)
    for i in range(len(old_hex)):
        d = ((new_lab - old_lab[i]) ** 2).sum(axis=1)
        lut[i + 1] = int(np.argmin(d)) + 1
    return np.where(idx == 0, 0, lut[np.clip(idx, 0, len(old_hex))]).astype(np.uint8)


def effective_palette(store, pid: str, state: dict[str, Any], fid: str = "0") -> list[str]:
    """The palette to export: user-edited palette of THIS frame wins."""
    from . import frames as frames_mod

    base = list(state["result"]["palette_hex"])
    edited = frames_mod.edited_palette(store, pid, fid, state)
    if edited is None and fid == "0":
        edited = store.load_palette(pid)
    if edited and list(edited) != base:
        return list(edited)
    return base


def _nearest_upscale_bytes(idx: np.ndarray, k: int) -> np.ndarray:
    """Integer NEAREST upscale of an index grid (v0.2.5 share/preview export)."""
    if k == 1:
        return idx
    return np.repeat(np.repeat(idx, k, axis=0), k, axis=1)


_GENERIC_STEMS = {"", "upload", "frame", "image", "source", "blob", "crop", "file"}


def export_base_name(state: dict[str, Any], pid: str) -> str:
    """v0.5.7: download base name — the uploaded file's stem when it is a real
    name (Korean/CJK included), else the project id.

    A raw-body upload (no filename) is stored as ``upload.png``; those generic
    stems fall back to ``pid`` so existing exports keep their ``{pid}.png`` name.
    """
    from pathlib import PurePosixPath

    from ..filename_safety import sanitize_filename

    raw = str((state.get("image") or {}).get("filename") or "")
    stem = PurePosixPath(sanitize_filename(raw, "")).stem if raw else ""
    if not stem or stem.lower() in _GENERIC_STEMS:
        return pid
    return sanitize_filename(stem, pid)


def export_bytes(store, pid: str, fmt: str, scale: int = 1,
                 fid: str = "0") -> tuple[bytes, str, str]:
    from . import frames as frames_mod

    if scale not in (1, 4, 8):
        raise ValueError("bad_scale")
    if not frames_mod.valid_fid(fid):
        raise ValueError("bad_frame_id")
    state = frames_mod.load_state(store, pid, fid)
    if state is None or "result" not in state:
        raise ValueError("no_stage_a_result")
    res = state["result"]
    cols, rows = int(res["size"][0]), int(res["size"][1])
    idx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(rows, cols).copy()
    base_hex = list(res["palette_hex"])
    pal_hex = effective_palette(store, pid, state, fid)
    if len(pal_hex) != len(base_hex):
        idx = _remap_indices(idx, base_hex, pal_hex)
    pal_rgb = [hex_to_rgb(h) for h in pal_hex]

    suffix = "" if scale == 1 else f"@{scale}x"
    # v0.5.7: UTF-8 download name (Korean/CJK source name) via RFC 5987 header
    base = export_base_name(state, pid)
    if fmt == "png":
        big = _nearest_upscale_bytes(idx, scale)
        data = encode_indexed_png(cols * scale, rows * scale, pal_rgb, big.tobytes(),
                                  deterministic=True)
        return data, f"{base}{suffix}.png", "image/png"
    if fmt == "gpl":
        # index 0 (transparent) is prepended so indices line up with the PNG
        gpl_hex = ["#000000"] + pal_hex
        return _gpl_text(pid, gpl_hex).encode("utf-8"), f"{base}.gpl", "text/plain; charset=utf-8"
    if fmt == "aseprite_json":
        frames = [idx]
        placements = [{"x": 0, "y": 0, "w": cols, "h": rows}]
        js = aseprite_json(frames, placements, [h for h in pal_hex], tag="snap")
        return (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8"), \
            f"{base}.json", "application/json"
    if fmt == "zip":
        big = _nearest_upscale_bytes(idx, scale)
        png = encode_indexed_png(cols * scale, rows * scale, pal_rgb, big.tobytes(),
                                 deterministic=True)
        gpl_hex = ["#000000"] + pal_hex
        gpl = _gpl_text(pid, gpl_hex).encode("utf-8")
        js = json.dumps(aseprite_json([idx], [{"x": 0, "y": 0, "w": cols, "h": rows}],
                                      pal_hex, tag="snap"), ensure_ascii=False, indent=1) + "\n"
        data = build_export_zip([(f"{base}.png", png), (f"{base}.gpl", gpl),
                                 (f"{base}.json", js.encode("utf-8"))])
        return data, f"{base}{suffix}.zip", "application/zip"
    raise ValueError("bad_format")


def build_export_zip(members: list[tuple[str, bytes]]) -> bytes:
    """v0.5.7: deterministic ZIP whose member names are UTF-8 (flag 0x800 set).

    ``zipfile`` sets the UTF-8 EFS flag for non-ASCII names automatically; the
    helper makes the intent explicit and keeps timestamps fixed so archives stay
    byte-reproducible.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in members:
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            if any(ord(c) > 127 for c in name):
                zi.flag_bits |= 0x800
            zf.writestr(zi, content)
    return buf.getvalue()


def state_summary(state: dict[str, Any]) -> dict[str, Any]:
    """State for GET /stage-a so a reloaded studio can restore the last image.

    A-18: keeps ``idx_b64`` / ``png_b64`` so the frontend can redraw after a
    reload (previously the stripped payload made applyResult throw and the
    restored image never appeared).
    """
    out = dict(state.get("result", {}))
    out["candidates"] = state.get("candidates", [])
    out["image"] = state.get("image", {})
    out["ambiguous"] = state.get("ambiguous", False) and state.get("manual") is None
    out["manual"] = state.get("manual")
    out.setdefault("protected_keys", [])
    return out


# --- v2.5 (2.0 Step 5): 3D face-mapping preview -------------------------------

def _view3d_face_dir(store, pid: str, fid: str):
    return store.project_dir(pid) / "frames" / f"faces_{fid}"


def save_view3d_face(store, pid: str, fid: str, face: str, data: bytes,
                     filename: str | None = None) -> dict[str, Any]:
    """v2.5 re-check 9: store one per-face texture (Stage A snap → 1× dots).

    The image goes through the same Snap pipeline as the sprite, so the face
    texture is a 1× index map + palette (nearest sampling later, never a
    stretched photo).
    """
    from ..view3d import FACES, snap_face_texture

    if face not in FACES:
        raise InputError("E_BAD_FACE", f"unknown face {face!r}")
    d = _view3d_face_dir(store, pid, fid)
    d.mkdir(parents=True, exist_ok=True)
    src = d / f"{face}.src"
    src.write_bytes(data)
    try:
        rgba = load_rgba(src)
    except InputError:
        src.unlink(missing_ok=True)
        raise
    except Exception as e:  # noqa: BLE001 - not an image / unreadable
        src.unlink(missing_ok=True)
        raise InputError("E_INPUT_FORMAT", str(e)[:200]) from e
    # v2.5 re-check 10 (failure 3): a dense photo (e.g. a 1344x756 dragon at
    # pitch 2) is never run into the 20 s budget — the pitch is raised by the
    # same rule as the candidate plan, and the used pitch is reported.
    res, pitch_used, escalated = snap_face_texture(rgba, palette_size=None)
    np.save(d / f"{face}.npy", res.idx.astype(np.uint8))
    meta = {"face": face, "filename": filename or f"{face}.png",
            "cols": int(res.idx.shape[1]), "rows": int(res.idx.shape[0]),
            "palette": list(res.palette.hexes),
            "pitch": round(float(pitch_used), 3), "escalated": bool(escalated)}
    (d / f"{face}.json").write_text(json.dumps(meta, ensure_ascii=False),
                                    encoding="utf-8")
    import base64 as _b64

    out = dict(meta)
    out["idx_b64"] = _b64.b64encode(res.idx.astype(np.uint8).tobytes()).decode("ascii")
    return out


def load_view3d_faces(store, pid: str, fid: str) -> dict[str, dict[str, Any]]:
    from ..view3d import FACES

    d = _view3d_face_dir(store, pid, fid)
    out: dict[str, dict[str, Any]] = {}
    if not d.exists():
        return out
    for f in FACES:
        jp, npth = d / f"{f}.json", d / f"{f}.npy"
        if jp.exists() and npth.exists():
            meta = json.loads(jp.read_text(encoding="utf-8"))
            out[f] = {"idx": np.load(npth), "palette": list(meta.get("palette") or []),
                      "filename": meta.get("filename", f"{f}.png"),
                      "cols": int(meta.get("cols", 0)), "rows": int(meta.get("rows", 0)),
                      "pitch": float(meta.get("pitch", 0.0)),
                      "escalated": bool(meta.get("escalated", False))}
    return out


def list_view3d_faces(store, pid: str, fid: str) -> dict[str, dict[str, Any]]:
    """Per-face metadata for the Studio UI.  v2.5 re-check 10: carries the 1x
    index map (idx_b64) and palette so the browser renders face textures
    locally without a server round-trip."""
    import base64 as _b64

    out: dict[str, dict[str, Any]] = {}
    for f, v in load_view3d_faces(store, pid, fid).items():
        out[f] = {"filename": v["filename"], "cols": v["cols"], "rows": v["rows"],
                  "pitch": v.get("pitch", 0.0), "escalated": bool(v.get("escalated", False)),
                  "palette": list(v.get("palette") or []),
                  "idx_b64": _b64.b64encode(v["idx"].astype(np.uint8).tobytes()).decode("ascii")}
    return out


def clear_view3d_face(store, pid: str, fid: str, face: str) -> bool:
    from ..view3d import FACES

    if face not in FACES:
        raise InputError("E_BAD_FACE", f"unknown face {face!r}")
    d = _view3d_face_dir(store, pid, fid)
    removed = False
    for suffix in (".json", ".npy", ".src"):
        p = d / f"{face}{suffix}"
        if p.exists():
            p.unlink()
            removed = True
    return removed


def _frame_idx_and_palette(store, pid: str, fid: str):
    from . import frames as frames_mod

    if not frames_mod.valid_fid(fid):
        raise ValueError("bad_frame_id")
    state = frames_mod.load_state(store, pid, fid)
    if state is None or "result" not in state:
        raise ValueError("no_stage_a_result")
    res = state["result"]
    cols, rows = int(res["size"][0]), int(res["size"][1])
    idx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(rows, cols).copy()
    base_hex = list(res["palette_hex"])
    pal_hex = effective_palette(store, pid, state, fid)
    if len(pal_hex) != len(base_hex):
        idx = _remap_indices(idx, base_hex, pal_hex)
    return idx, list(pal_hex)


def view3d_render(store, pid: str, fid: str, *, shape: str = "cube",
                  yaw: float = 0.0, pitch: float = 20.0,
                  size: int = 256) -> tuple[np.ndarray, str]:
    """One 3D preview frame as RGBA (v2.5)."""
    from ..view3d import FACE_SHAPES, SHAPES, render_view

    if shape not in SHAPES:
        raise ValueError("E_BAD_SHAPE")
    if not (math.isfinite(float(yaw)) and math.isfinite(float(pitch))):
        raise ValueError("E_BAD_ANGLE")
    size = int(size)
    if size < 8 or size > 1024:
        raise ValueError("E_BAD_SIZE")
    idx, pal_hex = _frame_idx_and_palette(store, pid, fid)
    face_tex = load_view3d_faces(store, pid, fid) if shape in FACE_SHAPES else None
    rgba = render_view(idx, pal_hex, shape=shape, yaw=yaw, pitch=pitch, size=size,
                       face_tex=face_tex or None)
    return rgba, "image/png"


def view3d_bytes(store, pid: str, fid: str, fmt: str = "png", *,
                 shape: str = "cube", yaw: float = 0.0, pitch: float = 20.0,
                 size: int = 256, frames: int = 24, fps: float = 12.0) -> tuple[bytes, str, str]:
    """v2.5: preview PNG / rotation GIF / OBJ ZIP for the 3D face mapping."""
    import io as _io

    from ..view3d import FACE_SHAPES, SHAPES, export_obj, render_gif, render_view

    if shape not in SHAPES:
        raise ValueError("E_BAD_SHAPE")
    if not (math.isfinite(float(yaw)) and math.isfinite(float(pitch))):
        raise ValueError("E_BAD_ANGLE")
    from . import frames as frames_mod

    state = frames_mod.load_state(store, pid, fid) or {}
    idx, pal_hex = _frame_idx_and_palette(store, pid, fid)
    face_tex = load_view3d_faces(store, pid, fid) if shape in FACE_SHAPES else None
    face_tex = face_tex or None
    base = export_base_name(state, pid)
    size = int(size)
    if size < 8 or size > 1024:
        raise ValueError("E_BAD_SIZE")
    if fmt == "png":
        rgba = render_view(idx, pal_hex, shape=shape, yaw=yaw, pitch=pitch, size=size,
                           face_tex=face_tex)
        from PIL import Image

        buf = _io.BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
        return buf.getvalue(), f"{base}_3d_{shape}.png", "image/png"
    if fmt == "gif":
        if int(frames) < 1:
            raise ValueError("E_BAD_FRAMES")
        if not math.isfinite(float(fps)) or float(fps) <= 0:
            raise ValueError("E_BAD_FPS")
        data = render_gif(idx, pal_hex, shape=shape, pitch=pitch, size=size,
                          frames=int(frames), fps=float(fps), face_tex=face_tex)
        return data, f"{base}_3d_{shape}.gif", "image/gif"
    if fmt == "obj":
        members = export_obj(idx, pal_hex, shape=shape, face_tex=face_tex)
        from .studio import build_export_zip  # same module; keep explicit

        data = build_export_zip(sorted(members.items()))
        return data, f"{base}_3d_{shape}.zip", "application/zip"
    raise ValueError("E_BAD_VIEW3D_FORMAT")
