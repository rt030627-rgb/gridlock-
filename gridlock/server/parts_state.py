"""v2.0 Step 4: server-side state for the Studio "Parts Split (Beta)" panel.

A part proposal lives in ``<project>/parts/<fid>.json`` — it is a *separate*
document from the Stage A result and never modifies the 1x sprite.  Every edit
(boundary reassign, merge, split, rename) pushes the previous partition on an
undo stack; the original proposal is always one "Reset" away.

Export produces either a native multi-layer ``.aseprite`` or a universal
``Parts ZIP`` (per-part 1x Indexed PNGs on the full canvas + palette.gpl +
parts.json).
"""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .. import parts as parts_mod
from ..aseprite_io import build_aseprite
from ..png_io import encode_indexed_png
from . import frames as frames_mod
from . import studio as studio_mod
from .store import _atomic_write

MAX_UNDO = 40
OPS = ("init", "reassign", "merge", "split", "create", "rename", "undo", "redo", "reset",
       "clear", "line", "delete")


def _dir(store, pid: str) -> Path:
    d = store.project_dir(pid) / "parts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(store, pid: str, fid: str) -> Path:
    return _dir(store, pid) / f"{fid}.json"


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _frame_grid(store, pid: str, fid: str) -> tuple[np.ndarray, list[str], str]:
    """The frame's 1x index grid + effective palette hex + export base name."""
    state = frames_mod.load_state(store, pid, fid)
    if state is None or "result" not in state:
        raise ValueError("E_NO_STAGE_A_RESULT")
    res = state["result"]
    cols, rows = int(res["size"][0]), int(res["size"][1])
    idx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(rows, cols).copy()
    base_hex = list(res["palette_hex"])
    pal_hex = studio_mod.effective_palette(store, pid, state, fid)
    if len(pal_hex) != len(base_hex):
        idx = studio_mod._remap_indices(idx, base_hex, pal_hex)
    base = studio_mod.export_base_name(state, pid)
    return idx, pal_hex, base


def _load_raw(store, pid: str, fid: str) -> dict[str, Any] | None:
    p = _path(store, pid, fid)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_raw(store, pid: str, fid: str, doc: dict[str, Any]) -> None:
    _atomic_write(_path(store, pid, fid), json.dumps(doc, ensure_ascii=False).encode("utf-8"))


def _pack(idx: np.ndarray, part_map: np.ndarray, names: Sequence[str],
          sources: Sequence[str], opts: dict[str, Any],
          undo: list[dict[str, Any]], redo: list[dict[str, Any]],
          pal_len: int, next_num: int | None = None) -> dict[str, Any]:
    """Serialize one partition state."""
    pm = np.asarray(part_map, dtype=np.uint8)
    return {
        "shape": [int(pm.shape[0]), int(pm.shape[1])],
        "part_map_b64": _b64(pm.tobytes()),
        "names": list(names),
        "sources": list(sources),
        "opts": dict(opts),
        "undo": undo[-MAX_UNDO:],
        "redo": redo[-MAX_UNDO:],
        "palette_len": int(pal_len),
        # v0.6.5: next auto part number — a deleted number is never reused
        "next_num": int(parts_mod.next_part_num(names, next_num)),
    }


def _snapshot(doc: dict[str, Any]) -> dict[str, Any]:
    return {"part_map_b64": doc["part_map_b64"], "names": list(doc["names"]),
            "sources": list(doc["sources"]),
            "next_num": int(parts_mod.next_part_num(doc.get("names") or [],
                                                     doc.get("next_num")))}


def _next_num(doc: dict[str, Any]) -> int:
    return int(parts_mod.next_part_num(doc.get("names") or [], doc.get("next_num")))


def _unpack(doc: dict[str, Any]) -> tuple[np.ndarray, list[str], list[str]]:
    rows, cols = int(doc["shape"][0]), int(doc["shape"][1])
    pm = np.frombuffer(base64.b64decode(doc["part_map_b64"]), dtype=np.uint8).reshape(rows, cols)
    return pm.astype(np.int32), list(doc.get("names") or []), list(doc.get("sources") or [])


def payload(store, pid: str, fid: str) -> dict[str, Any]:
    """Public state of the parts panel for one frame (or ``{"exists": false}``)."""
    doc = _load_raw(store, pid, fid)
    if doc is None:
        return {"exists": False, "frame_id": fid, "count": 0, "parts": [],
                "part_map_b64": None, "size": None, "undo": 0, "redo": 0,
                "can_undo": False, "can_redo": False, "opts": dict(parts_mod.PROPOSE_DEFAULTS)}
    pm, names, sources = _unpack(doc)
    idx, pal_hex, _ = _frame_grid(store, pid, fid)
    meta = parts_mod.part_metadata(idx, pm, pal_hex, names, sources)
    return {
        "exists": True,
        "frame_id": fid,
        "size": [int(pm.shape[1]), int(pm.shape[0])],
        "count": meta["count"],
        "parts": meta["parts"],
        "part_map_b64": doc["part_map_b64"],
        "names": names,
        "opts": doc.get("opts") or dict(parts_mod.PROPOSE_DEFAULTS),
        "undo": len(doc.get("undo") or []),
        "redo": len(doc.get("redo") or []),
        "can_undo": bool(doc.get("undo")),
        "can_redo": bool(doc.get("redo")),
        "boundary": doc.get("boundary") or {},
        "next_num": _next_num(doc),
    }


def propose(store, pid: str, fid: str, opts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run the proposal engine and store it (replaces any previous proposal)."""
    idx, pal_hex, _ = _frame_grid(store, pid, fid)
    o = dict(parts_mod.PROPOSE_DEFAULTS)
    if opts:
        for k in ("max_parts", "min_part_px", "split_min_island_px", "target_parts"):
            if opts.get(k) is not None:
                o[k] = int(opts[k])
        if opts.get("conn8") is not None:
            o["conn8"] = bool(opts["conn8"])
        if opts.get("split_large") is not None:
            o["split_large"] = bool(opts["split_large"])
        if opts.get("color_split_delta_e") is not None:
            o["color_split_delta_e"] = float(opts["color_split_delta_e"])
    o["max_parts"] = max(1, min(64, o["max_parts"]))
    o["min_part_px"] = max(1, min(4096, o["min_part_px"]))
    o["target_parts"] = max(2, min(16, int(o.get("target_parts", 8))))
    res = parts_mod.propose_parts(
        idx, pal_hex, max_parts=o["max_parts"], min_part_px=o["min_part_px"],
        conn8=o["conn8"], split_large=o["split_large"],
        split_min_island_px=o["split_min_island_px"],
        color_split_delta_e=o["color_split_delta_e"],
        target_parts=o.get("target_parts", 8))
    pm = res["part_map"]
    names = [p["name"] for p in res["parts"]]
    sources = [p["source"] for p in res["parts"]]
    parts_mod.check_partition(idx, pm)
    # v0.6.5: re-proposing keeps the previous proposal on the undo stack so
    # Undo goes back to it (was: a fresh proposal wiped the history and the
    # Undo button stayed disabled forever)
    prev = _load_raw(store, pid, fid)
    undo: list[dict[str, Any]] = []
    if prev is not None and prev.get("part_map_b64"):
        undo = list(prev.get("undo") or [])
        undo.append(_snapshot(prev))
    doc = _pack(idx, pm, names, sources, o, undo, [], len(pal_hex), len(names) + 1)
    # v0.6.5: how well the proposed boundary follows internal outlines
    doc["boundary"] = res.get("boundary") or {}
    _save_raw(store, pid, fid, doc)
    out = payload(store, pid, fid)
    out["boundary"] = doc.get("boundary") or {}
    return out


def _commit(store, pid: str, fid: str, doc: dict[str, Any], pm: np.ndarray,
            names: Sequence[str], sources: Sequence[str], *, push_undo: bool = True) -> None:
    idx, pal_hex, _ = _frame_grid(store, pid, fid)
    pm = parts_mod._renumber(pm) if pm.max() > 0 else pm
    parts_mod.check_partition(idx, pm)
    k = int(pm.max()) if pm.size else 0
    # v0.6.5: names added here take the next unused number, never a gap
    names, seq = parts_mod.fill_part_names(names, k, doc.get("next_num"))
    names = list(names[:k])
    src = list(sources[:k])
    while len(src) < k:
        src.append("island")
    sources = src
    undo = list(doc.get("undo") or [])
    if push_undo:
        undo.append(_snapshot(doc))
    doc.update({
        "part_map_b64": _b64(np.asarray(pm, dtype=np.uint8).tobytes()),
        "names": list(names),
        "sources": list(sources),
        "undo": undo[-MAX_UNDO:],
        "redo": [],
        "palette_len": len(pal_hex),
        "next_num": int(seq),
    })
    _save_raw(store, pid, fid, doc)


def _base_doc(idx: np.ndarray, pal_len: int) -> dict[str, Any]:
    """v0.6.5: one-part partition covering every opaque pixel (part 1).

    Lets the boundary brush / line split start without running a proposal.
    """
    pm = (idx > 0).astype(np.uint8)
    return {
        "shape": [int(pm.shape[0]), int(pm.shape[1])],
        "part_map_b64": _b64(pm.tobytes()),
        "names": ["Part 1"],
        "sources": ["island"],
        "opts": dict(parts_mod.PROPOSE_DEFAULTS),
        "undo": [],
        "redo": [],
        "palette_len": int(pal_len),
        "next_num": 2,
    }


def edit(store, pid: str, fid: str, op: str, body: dict[str, Any]) -> dict[str, Any]:
    """Apply one non-destructive edit to the stored partition."""
    doc = _load_raw(store, pid, fid)
    if op not in OPS:
        raise ValueError("E_BAD_PARTS_OP")
    idx, pal_hex, _ = _frame_grid(store, pid, fid)
    if doc is None:
        if op in ("init", "line", "reassign", "split", "create"):
            doc = _base_doc(idx, len(pal_hex))
            _save_raw(store, pid, fid, doc)
            if op == "init":
                return payload(store, pid, fid)
        else:
            raise ValueError("E_NO_PART_PROPOSAL")
    pm, names, sources = _unpack(doc)

    if op == "undo":
        undo = list(doc.get("undo") or [])
        if not undo:
            raise ValueError("E_NOTHING_TO_UNDO")
        redo = list(doc.get("redo") or [])
        redo.append(_snapshot(doc))
        snap = undo.pop()
        doc["part_map_b64"] = snap["part_map_b64"]
        doc["names"] = snap["names"]
        doc["sources"] = snap["sources"]
        # v0.6.5: the number book only moves forward — a deleted number is
        # never handed out again, even after an undo
        doc["next_num"] = max(_next_num(doc), int(snap.get("next_num") or 1))
        doc["undo"] = undo
        doc["redo"] = redo[-MAX_UNDO:]
        _save_raw(store, pid, fid, doc)
        return payload(store, pid, fid)

    if op == "redo":
        redo = list(doc.get("redo") or [])
        if not redo:
            raise ValueError("E_NOTHING_TO_REDO")
        undo = list(doc.get("undo") or [])
        undo.append(_snapshot(doc))
        snap = redo.pop()
        doc["part_map_b64"] = snap["part_map_b64"]
        doc["names"] = snap["names"]
        doc["sources"] = snap["sources"]
        doc["next_num"] = max(_next_num(doc), int(snap.get("next_num") or 1))
        doc["undo"] = undo[-MAX_UNDO:]
        doc["redo"] = redo
        _save_raw(store, pid, fid, doc)
        return payload(store, pid, fid)

    if op == "reset":
        return propose(store, pid, fid, doc.get("opts"))

    if op == "clear":
        # v0.6.5: full reset — drop the proposal so the panel starts empty
        try:
            _path(store, pid, fid).unlink()
        except FileNotFoundError:
            pass
        out = payload(store, pid, fid)
        out["cleared"] = True
        return out

    if op == "line":
        # v0.6.5: split along a user-drawn line from end to end
        pts = body.get("points") or []
        if not isinstance(pts, list) or len(pts) < 2 or len(pts) > 20000:
            raise ValueError("E_BAD_LINE")
        try:
            pm2 = parts_mod.split_by_line(pm, idx, pts)
        except ValueError as e:
            raise ValueError(str(e)[:60])
        k = int(pm2.max())
        nm, _ = parts_mod.fill_part_names(names, k, doc.get("next_num"))
        src = list(sources)
        while len(src) < k:
            src.append("line")
        _commit(store, pid, fid, doc, pm2, nm[:k], src[:k])
        return payload(store, pid, fid)

    if op == "rename":
        pid_ = int(body.get("part_id") or 0)
        names = parts_mod.rename_part(names, pid_, str(body.get("name") or ""))
        _commit(store, pid, fid, doc, pm, names, sources)
        return payload(store, pid, fid)

    if op == "reassign":
        tgt = int(body.get("target_part_id") or 0)
        coords = body.get("coords") or []
        if not isinstance(coords, list) or not coords or len(coords) > 500000:
            raise ValueError("E_BAD_COORDS")
        if not body.get("create_new") and (tgt < 1 or tgt > pm.max()):
            raise ValueError("E_BAD_PART_ID")
        if body.get("create_new"):
            pm2 = parts_mod.create_part(pm, idx, coords)
            k = int(pm2.max())
            names, _ = parts_mod.fill_part_names(names, k, doc.get("next_num"))
            sources = sources + ["region"]
        else:
            pm2 = parts_mod.reassign_pixels(pm, idx, coords, tgt)
            names, sources = names, sources
        _commit(store, pid, fid, doc, pm2, names, sources)
        return payload(store, pid, fid)

    if op == "delete":
        # v0.6.5: remove the chosen part(s); their pixels go to the neighbour
        # that shares the longest border with them (Undo restores it)
        ids = body.get("part_ids")
        if ids is None:
            ids = [body.get("part_id") or 0]
        if not isinstance(ids, list) or not ids or len(ids) > 64:
            raise ValueError("E_BAD_PART_IDS")
        ids = sorted({int(i) for i in ids})
        if any(i < 1 or i > pm.max() for i in ids):
            raise ValueError("E_BAD_PART_ID")
        try:
            pm2 = parts_mod.delete_parts(pm, ids)
        except ValueError as e:
            raise ValueError(str(e)[:60])
        keep = [i for i in range(1, int(pm.max()) + 1) if i not in ids]
        new_names = [names[i - 1] if i - 1 < len(names) else f"Part {i}" for i in keep]
        new_sources = [sources[i - 1] if i - 1 < len(sources) else "island" for i in keep]
        _commit(store, pid, fid, doc, pm2, new_names, new_sources)
        return payload(store, pid, fid)

    if op == "merge":
        ids = [int(i) for i in (body.get("part_ids") or [])]
        if len(ids) < 2:
            raise ValueError("E_BAD_PART_IDS")
        pm2 = parts_mod.merge_parts(pm, ids)
        # keep the lowest-id name, drop the merged-away names
        keep = min(ids)
        new_names, new_sources = [], []
        for i in range(1, int(pm.max()) + 1):
            if i in ids:
                if i == keep:
                    new_names.append(names[i - 1] if i - 1 < len(names) else f"Part {i}")
                    new_sources.append(sources[i - 1] if i - 1 < len(sources) else "island")
            else:
                new_names.append(names[i - 1] if i - 1 < len(names) else f"Part {i}")
                new_sources.append(sources[i - 1] if i - 1 < len(sources) else "island")
        _commit(store, pid, fid, doc, pm2, new_names, new_sources)
        return payload(store, pid, fid)

    if op in ("split", "create"):
        coords = body.get("coords") or []
        if not isinstance(coords, list) or not coords or len(coords) > 500000:
            raise ValueError("E_BAD_COORDS")
        if op == "split":
            pid_ = int(body.get("part_id") or 0)
            if pid_ < 1 or pid_ > pm.max():
                raise ValueError("E_BAD_PART_ID")
            pm2 = parts_mod.split_part(pm, pid_, coords, idx)
        else:
            pm2 = parts_mod.create_part(pm, idx, coords)
        k = int(pm2.max())
        nm, _ = parts_mod.fill_part_names(names, k, doc.get("next_num"))
        _commit(store, pid, fid, doc, pm2, nm, sources + ["region"])
        return payload(store, pid, fid)

    raise ValueError("E_BAD_PARTS_OP")


# --- export ------------------------------------------------------------------

def export_aseprite(store, pid: str, fid: str) -> tuple[bytes, str]:
    doc = _load_raw(store, pid, fid)
    if doc is None:
        raise ValueError("E_NO_PART_PROPOSAL")
    idx, pal_hex, base = _frame_grid(store, pid, fid)
    pm, names, _ = _unpack(doc)
    parts_mod.check_partition(idx, pm)
    data = build_aseprite(idx, pal_hex, pm, names)
    return data, f"{base}.aseprite"


def export_parts_zip(store, pid: str, fid: str) -> tuple[bytes, str]:
    doc = _load_raw(store, pid, fid)
    if doc is None:
        raise ValueError("E_NO_PART_PROPOSAL")
    idx, pal_hex, base = _frame_grid(store, pid, fid)
    pm, names, sources = _unpack(doc)
    parts_mod.check_partition(idx, pm)
    rows, cols = idx.shape
    pal_rgb = [studio_mod.hex_to_rgb(h) for h in pal_hex]
    meta = parts_mod.part_metadata(idx, pm, pal_hex, names, sources)

    members: list[tuple[str, bytes]] = []
    used: set[str] = set()
    from ..filename_safety import sanitize_filename

    for p in meta["parts"]:
        layer = np.zeros_like(idx)
        m = pm == p["id"]
        layer[m] = idx[m]
        png = encode_indexed_png(cols, rows, pal_rgb, layer.tobytes(), deterministic=True)
        nm = sanitize_filename(f"{p['id']:02d}_{p['name']}.png", f"part_{p['id']:02d}.png")
        if nm in used:
            nm = f"{p['id']:02d}_{nm}"
        used.add(nm)
        members.append((f"layers/{nm}", png))
    gpl_hex = ["#000000"] + list(pal_hex)
    members.append(("palette.gpl", studio_mod._gpl_text(pid, gpl_hex).encode("utf-8")))
    js = {
        "format": "gridlock-parts",
        "version": 1,
        "canvas": {"w": int(cols), "h": int(rows)},
        "palette_size": len(pal_hex),
        "layer_order": [p["name"] for p in meta["parts"]],
        "parts": [
            {"id": p["id"], "name": p["name"], "file": f"layers/{i + 1:02d}_{p['name']}.png",
             "bbox": p["bbox"], "pixel_count": p["pixel_count"],
             "dominant_color": p["dominant_color"], "source": p["source"]}
            for i, p in enumerate(meta["parts"])
        ],
    }
    members.append(("parts.json", (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in members:
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            if any(ord(c) > 127 for c in name):
                zi.flag_bits |= 0x800
            zf.writestr(zi, content)
    return buf.getvalue(), f"{base}_parts.zip"
