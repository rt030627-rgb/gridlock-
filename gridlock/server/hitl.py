"""v0.5.5: per-frame HITL state for A0 suggestions (watermark / double bg / reflection).

The A0 detectors (preprocess.detect_a0_suggestions) only *suggest*.  Nothing is
removed until the user clicks Apply; each applied suggestion is pushed on the
frame's own undo stack (one Undo restores it).  Ignored kinds are remembered per
frame so a parameter change never shows the same banner again.

Storage per frame (``state_dir(store, pid, fid)``):
  * ``hitl.json`` — {"ignored": [kind...], "undo": [{id, kind, pixels, bbox, ...}]}
  * ``hitl/<id>.bin`` — packed bool mask (full source image) of each applied item

The frame's cache key (cache.frame_key) includes ``hitl_version`` (a hash of the
undo stack ids), so applying or undoing bumps the key: the A0 cache (and A1
candidates) miss and are recomputed with the new foreground mask.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

import numpy as np

from .store import _atomic_write
from .frames import state_dir

KINDS = ("corner_watermark", "double_background", "floor_reflection", "enclosed_bg_holes")
WAND_KIND = "magic_wand"


def _dir(store, pid: str, fid: str):
    return state_dir(store, pid, fid)


def load(store, pid: str, fid: str) -> dict[str, Any]:
    p = _dir(store, pid, fid) / "hitl.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            d.setdefault("ignored", [])
            d.setdefault("undo", [])
            return d
        except Exception:
            pass
    return {"ignored": [], "undo": []}


def save(store, pid: str, fid: str, d: dict[str, Any]) -> None:
    p = _dir(store, pid, fid) / "hitl.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(p, json.dumps(d, ensure_ascii=False).encode())


def hitl_version(store, pid: str, fid: str) -> str:
    d = load(store, pid, fid)
    ids = [str(e.get("id", "")) for e in d.get("undo", [])]
    if not ids:
        return "none"
    return hashlib.sha256(",".join(ids).encode()).hexdigest()[:16]


def applied_mask(store, pid: str, fid: str, h: int, w: int) -> np.ndarray | None:
    """Union of the frame's applied suggestion masks (full source resolution)."""
    d = load(store, pid, fid)
    items = d.get("undo", [])
    if not items:
        return None
    base = _dir(store, pid, fid) / "hitl"
    out = None
    for e in items:
        p = base / f"{e.get('id')}.bin"
        if not p.exists():
            continue
        bits = np.unpackbits(np.frombuffer(p.read_bytes(), dtype=np.uint8))[: h * w]
        m = bits.reshape(h, w).astype(bool)
        out = m if out is None else (out | m)
    return out


def _pack_mask(mask: np.ndarray) -> bytes:
    return np.packbits(np.ascontiguousarray(mask.reshape(-1)).astype(np.uint8)).tobytes()


def push_applied(store, pid: str, fid: str, kind: str, mask: np.ndarray,
                 info: dict[str, Any] | None = None) -> dict[str, Any]:
    """Record one applied suggestion on the frame's undo stack."""
    d = load(store, pid, fid)
    h, w = mask.shape
    idx = len(d["undo"]) + 1
    eid = f"{kind}-{int(time.time() * 1000)}-{idx}"
    base = _dir(store, pid, fid) / "hitl"
    base.mkdir(parents=True, exist_ok=True)
    _atomic_write(base / f"{eid}.bin", _pack_mask(mask))
    entry = {"id": eid, "kind": kind, "w": int(w), "h": int(h),
             "pixels": int(mask.sum())}
    if info:
        for k in ("bbox", "ratio", "color", "symmetry", "contrast_ratio", "scope", "scope_options"):
            if k in info:
                entry[k] = info[k]
    entry["at"] = time.time()
    d["undo"].append(entry)
    # applying a kind clears a previous "ignore" of that kind
    d["ignored"] = [k for k in d["ignored"] if k != kind]
    save(store, pid, fid, d)
    return entry


def pop_applied(store, pid: str, fid: str) -> dict[str, Any] | None:
    """Undo the last applied suggestion; returns the popped entry."""
    d = load(store, pid, fid)
    if not d["undo"]:
        return None
    e = d["undo"].pop()
    try:
        (_dir(store, pid, fid) / "hitl" / f"{e.get('id')}.bin").unlink(missing_ok=True)
    except Exception:
        pass
    save(store, pid, fid, d)
    return e


def add_ignored(store, pid: str, fid: str, kind: str) -> None:
    d = load(store, pid, fid)
    if kind not in d["ignored"]:
        d["ignored"].append(kind)
    save(store, pid, fid, d)


def filter_suggestions(store, pid: str, fid: str,
                       raw: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Suggestion summaries for the API: drop ignored kinds and masks."""
    d = load(store, pid, fid)
    ignored = set(d.get("ignored", []))
    out = []
    for s in raw or []:
        if s.get("kind") in ignored:
            continue
        item = {k: v for k, v in s.items() if k != "mask"}
        out.append(item)
    return out


def clear(store, pid: str, fid: str) -> None:
    """Drop the frame's HITL state (new source uploaded)."""
    import shutil

    d = _dir(store, pid, fid)
    try:
        (d / "hitl.json").unlink(missing_ok=True)
        (d / "a0_suggest.json").unlink(missing_ok=True)
        shutil.rmtree(d / "hitl", ignore_errors=True)
    except Exception:
        pass


def undo_depth(store, pid: str, fid: str) -> int:
    return len(load(store, pid, fid).get("undo", []))
