"""v0.4.2: per-frame stage cache keys for the studio preview path.

The studio caches, per frame:
  * the A0 result (background mask + denoised rgba) in ``a0.json`` / ``fg.bin``
  * the A1 candidate list (top-3 grid pairs + thumbnails) in ``a1.json``

Both cache entries are keyed by the frame's **current** ``source_hash`` and
``mask_version``.  Replacing the source image or editing the protection mask
changes the key, so the next preview misses the cache and recomputes instead of
rendering with a background that belongs to the old image.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

_HASH_CACHE: dict[str, Any] = {"key": None, "val": None}

COUNTERS: dict[str, int] = {"a0_hit": 0, "a0_miss": 0, "a1_hit": 0, "a1_miss": 0}


def reset_counters() -> None:
    for k in COUNTERS:
        COUNTERS[k] = 0


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:32]


def source_hash(path: Path | None) -> str:
    """sha256 prefix of the frame's source file bytes (cached by stat)."""
    if path is None:
        return "none"
    try:
        st = path.stat()
    except OSError:
        return "none"
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _HASH_CACHE.get("key") == key:
        return _HASH_CACHE["val"]
    val = _sha256_file(path)
    _HASH_CACHE["key"] = key
    _HASH_CACHE["val"] = val
    return val


def mask_version(store, pid: str, fid: str) -> str:
    """Content hash of the frame's protection mask ("none" when there is none)."""
    m = store.load_mask(pid, fid)
    if m is None:
        return "none"
    raw, meta = m
    h = hashlib.sha256()
    h.update(raw if isinstance(raw, (bytes, bytearray)) else bytes(raw))
    h.update(json.dumps(meta or {}, sort_keys=True).encode())
    return h.hexdigest()[:16]


def bg_remove_mode(store, pid: str, fid: str) -> str:
    """v0.5.7: the frame's background-removal toggle ("auto" | "off")."""
    from . import frames as frames_mod

    st = frames_mod.load_state(store, pid, fid)
    if st is None:
        return "auto"
    m = str((st.get("params") or {}).get("bg_remove") or "auto").lower()
    return "off" if m == "off" else "auto"


def frame_key(store, pid: str, fid: str, bg_remove: str | None = None) -> dict[str, str]:
    """The cache key for one frame: source_hash + mask_version (+ hitl_version, bg_remove)."""
    from . import frames as frames_mod
    from . import hitl as hitl_mod

    src = frames_mod.source_path(store, pid, fid)
    if bg_remove is None:
        bg_remove = "auto"
    bg_remove = "off" if str(bg_remove).lower() == "off" else "auto"
    return {"source_hash": source_hash(src), "mask_version": mask_version(store, pid, fid),
            # v0.5.5: applying/undoing an A0 HITL suggestion changes the
            # foreground mask, so the key changes and A0 (and A1) recompute.
            "hitl_version": hitl_mod.hitl_version(store, pid, fid),
            # v0.5.7: the background-removal toggle changes the A0 foreground
            "bg_remove": bg_remove}


def key_matches(stored: dict[str, Any] | None, key: dict[str, str]) -> bool:
    if not stored or stored.get("source_hash") != key.get("source_hash") \
            or stored.get("mask_version") != key.get("mask_version"):
        return False
    # v0.5.7: older cache entries have no bg_remove → they count as "auto"
    if "bg_remove" in key:
        if str(stored.get("bg_remove") or "auto") != str(key.get("bg_remove") or "auto"):
            return False
    return True
