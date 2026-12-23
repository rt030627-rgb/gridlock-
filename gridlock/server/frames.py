"""v0.4.1: per-frame state layer for the multi-frame studio.

Frame "0" keeps its existing ``stage_a/state.json`` layout (so every earlier
endpoint and test stays valid).  Every other sheet frame gets the same shape of
state under ``sheet/frames/{fid}/state.json`` (built lazily from ``meta.json`` +
``result.npz`` when missing), plus its own A0 cache, mask and edited palette.
All state-changing studio endpoints resolve the frame through this module so a
preview/palette/mask/export on frame f1 never touches frame 0's state.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

import numpy as np

from ..png_io import encode_indexed_png
from .store import _atomic_write

FID_RE = re.compile(r"^(0|[A-Za-z0-9_-]{1,32})$")


def valid_fid(fid: Any) -> bool:
    return isinstance(fid, str) and bool(FID_RE.match(fid))


def state_dir(store, pid: str, fid: str) -> Path:
    if fid == "0":
        return store.project_dir(pid) / "stage_a"
    d = store.project_dir(pid) / "sheet" / "frames" / fid
    d.mkdir(parents=True, exist_ok=True)
    return d


def source_path(store, pid: str, fid: str) -> Path | None:
    if fid == "0":
        return store.source_image_path(pid)
    d = state_dir(store, pid, fid)
    srcs = sorted(d.glob("source.*"))
    return srcs[0] if srcs else None


def a0_paths(store, pid: str, fid: str) -> tuple[Path, Path]:
    d = state_dir(store, pid, fid)
    return d / "a0.json", d / "fg.bin"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _payload_from_idx(idx: np.ndarray, pal_hex: list[str], meta: dict[str, Any],
                      fid: str, revision: int, image: dict[str, Any],
                      params: dict[str, Any] | None = None) -> dict[str, Any]:
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    pal_rgb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in pal_hex]
    png = encode_indexed_png(cols, rows, pal_rgb, idx.tobytes(), deterministic=True)
    return {
        "revision": revision,
        "frame_id": fid,
        "image": image,
        "size": [cols, rows],
        "grid": {"pitch_x": float(meta.get("pitch_x", 1.0)),
                 "pitch_y": float(meta.get("pitch_y", 1.0)),
                 "phase_x": float(meta.get("phase_x", 0.0)),
                 "phase_y": float(meta.get("phase_y", 0.0)),
                 "cols": cols, "rows": rows},
        "ambiguous": bool(meta.get("ambiguous", False)),
        "warnings": list(meta.get("warnings", [])),
        "palette_hex": list(pal_hex),
        "palette_size": len(pal_hex),
        "idx0_ratio": round(float((idx == 0).mean()) if idx.size else 0.0, 4),
        "topology_fixes": 0,
        "timings_ms": {},
        "mixel_warning": dict(meta.get("mixel_warning") or {"warn": False, "mixed_cells": 0, "fg_cells": 0, "ratio": 0.0}),
        "png_b64": _b64(png),
        "idx_b64": _b64(idx.tobytes()),
        "params": dict(params or {"candidate_index": 0}),
    }


def _default_params() -> dict[str, Any]:
    return {"candidate_index": 0, "palette_size": None, "outline": "none",
            "dither": False, "phase_dx": 0.0, "phase_dy": 0.0,
            "orphan_max_delta_e": 0.15, "mode": "snap", "target_size": 32,
            "bg_remove": "auto", "manual": None}


def build_state_from_meta(store, pid: str, fid: str) -> dict[str, Any] | None:
    d = state_dir(store, pid, fid)
    mp, npz = d / "meta.json", d / "result.npz"
    if not mp.exists() or not npz.exists():
        return None
    meta = json.loads(mp.read_text(encoding="utf-8"))
    with np.load(npz) as z:
        idx = np.array(z["idx"], dtype=np.uint8)
    pal_hex = list(meta.get("palette_hex", []))
    image = {"filename": meta.get("filename", ""),
             "url": f"/api/projects/{pid}/frames/{fid}/source"}
    rev = int(store.read_meta(pid).get("revision", 1))
    params = _default_params()
    # v0.4.5: a frame added in Pixelize mode restores its mode/target in the UI
    if meta.get("mode") == "pixelize":
        params["mode"] = "pixelize"
        params["target_size"] = int(meta.get("target_size") or 32)
    payload = _payload_from_idx(idx, pal_hex, meta, fid, rev, image, params)
    # v0.4.2: the candidate cards, bg mode and timings saved with the frame
    payload["bg_mode"] = meta.get("bg_mode") or "—"
    payload["bg_confidence"] = float(meta.get("bg_confidence", 0.0) or 0.0)
    payload["mixel_warning"] = dict(meta.get("mixel_warning") or {"warn": False, "mixed_cells": 0, "fg_cells": 0, "ratio": 0.0})
    payload["timings_ms"] = dict(meta.get("timings_ms") or {})
    candidates = list(meta.get("candidates") or [])
    payload["candidates"] = candidates
    # v0.5.6: a high-res Snap frame that opened in Pixelize carries its banner info
    if meta.get("auto_pixelized"):
        ap = dict(meta["auto_pixelized"])
        payload["auto_pixelized"] = ap
    return {"image": image,
            "ambiguous": bool(meta.get("ambiguous", False)),
            "candidates": candidates,
            "selected": {"index": 0, "grid": payload["grid"]},
            "params": params,
            "manual": None,
            "frame_id": fid,
            "auto_pixelized": (dict(meta["auto_pixelized"]) if meta.get("auto_pixelized") else None),
            "upload_mode": ("pixelize" if meta.get("mode") == "pixelize" else "snap"),
            "result": payload}


def load_state(store, pid: str, fid: str) -> dict[str, Any] | None:
    if not valid_fid(fid):
        return None
    if fid == "0":
        st = store.load_stage_a(pid)
        if st is not None:
            st.setdefault("frame_id", "0")
        return st
    sp = state_dir(store, pid, fid) / "state.json"
    if sp.exists():
        try:
            st = json.loads(sp.read_text(encoding="utf-8"))
            st.setdefault("frame_id", fid)
            return st
        except Exception:
            pass
    st = build_state_from_meta(store, pid, fid)
    if st is not None:
        save_state(store, pid, fid, st)
    return st


def save_state(store, pid: str, fid: str, state: dict[str, Any]) -> None:
    if fid == "0":
        store.save_stage_a(pid, state)
        return
    d = state_dir(store, pid, fid)
    state = dict(state)
    state["frame_id"] = fid
    _atomic_write(d / "state.json", json.dumps(state, ensure_ascii=False).encode())
    # keep result.npz + meta.json in sync (sheet export / frame listing read them)
    res = state.get("result")
    if res and res.get("idx_b64"):
        cols, rows = int(res["size"][0]), int(res["size"][1])
        idx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(rows, cols)
        pal_hex = list(res.get("palette_hex", []))
        np.savez_compressed(d / "result.npz", idx=np.ascontiguousarray(idx.astype(np.uint8)))
        g = res.get("grid", {})
        meta = {
            "filename": (state.get("image") or {}).get("filename", ""),
            "cols": cols, "rows": rows,
            "pitch_x": float(g.get("pitch_x", 1.0)), "pitch_y": float(g.get("pitch_y", 1.0)),
            "phase_x": float(g.get("phase_x", 0.0)), "phase_y": float(g.get("phase_y", 0.0)),
            "palette_hex": pal_hex,
            "ambiguous": bool(res.get("ambiguous", False)),
            "warnings": list(res.get("warnings", [])),
            "thumb_b64": res.get("png_b64", ""),
        }
        if state.get("auto_pixelized"):
            meta["auto_pixelized"] = dict(state["auto_pixelized"])
        # v0.5.6: keep the frame's mode/target so a rebuilt state restores them
        _prm = state.get("params") or {}
        meta["mode"] = _prm.get("mode", "snap")
        if _prm.get("target_size") is not None:
            meta["target_size"] = int(_prm["target_size"])
        _atomic_write(d / "meta.json", json.dumps(meta, ensure_ascii=False).encode())


def edited_palette(store, pid: str, fid: str, state: dict[str, Any]) -> list[str] | None:
    """The user-edited palette of ONE frame (None if not edited)."""
    if fid == "0":
        # frame 0 keeps its historical project-level palette.json store
        ed = store.load_palette(pid)
        base = list((state.get("result") or {}).get("palette_hex", []))
        if ed and list(ed) != base:
            return list(ed)
        return None
    ed = state.get("edited_palette")
    if ed:
        return list(ed)
    return None


def set_edited_palette(store, pid: str, fid: str, hexes: list[str], state: dict[str, Any]) -> None:
    if fid == "0":
        store.save_palette(pid, hexes)
        state["edited_palette"] = list(hexes)
        return
    state["edited_palette"] = list(hexes)


def frame_payload(store, pid: str, fid: str) -> dict[str, Any] | None:
    """Full studio payload for one frame (same shape the UI already consumes)."""
    state = load_state(store, pid, fid)
    if state is None or "result" not in state:
        return None
    from . import studio as studio_mod

    res = dict(state["result"])
    rev = int(store.read_meta(pid).get("revision", 1))
    res["revision"] = rev
    res["frame_id"] = fid
    res["candidates"] = state.get("candidates", [])
    res["image"] = state.get("image", {})
    res["ambiguous"] = bool(state.get("ambiguous", False)) and state.get("manual") is None
    res["manual"] = state.get("manual")
    res.setdefault("protected_keys", studio_mod.mask_keys_for(store, pid, fid,
                                                             int(res["size"][1]), int(res["size"][0])))
    res["params"] = state.get("params", {})
    if state.get("auto_pixelized"):
        res["auto_pixelized"] = dict(state["auto_pixelized"])
    ed = edited_palette(store, pid, fid, state)
    if ed:
        res["palette_hex"] = list(ed)
        res["palette_size"] = len(ed)
    return res
