"""v2.5 (2.0 Step 5): 3D face-mapping preview — put a 1× pixel-art sprite on a
simple solid and look at it rotating, or export the solid.

Spec (decided before implementation, 2026-12-25)
------------------------------------------------
Shapes (``SHAPES``)
  * ``plane``  — one upright quad of the sprite's aspect (w×h units).
  * ``cube``   — w×h×w box (depth = width), 6 faces.
  * ``box``    — w×h×max(1, w//2) box, 6 faces.
  * ``octa``   — regular octahedron (8 triangles), the "low-poly" base shape;
                 its 4 corners of each triangle take the corner UVs of a quad.

Texture rule (UV → texel, nearest only)
  u, v in [0,1]; col = min(w-1, floor(u*w)); row = min(h-1, floor((1-v)*h)).
  Every face carries the whole sprite in [0,1]² (front/top/side faces share
  the same image).  Texels with alpha == 0 are skipped (transparent).
  No bilinear filtering, no mip-maps — Nearest always.

Camera
  Orthographic-quality perspective with the solid centred at the origin,
  camera distance = 5 × max(w, h) (scales with the sprite), looking down -Z.
  ``yaw`` (deg, around Y) and ``pitch`` (deg, around X).  Faces are painted
  back-to-front (painter's algorithm — small solids, stable order) and each
  pixel keeps the nearest depth (z-buffer).  A face gets a flat brightness
  0.55..1.0 from ``dot(normal, light)`` so the shape reads as 3D.

GIF defaults
  frames = 24 (one full yaw turn), fps = 12 → 2 s loop, loop forever,
  size 256×256 RGBA.

Exports
  * ``.obj`` + ``.mtl`` + the 1× sprite PNG (``texture.png``), or a rotation
    GIF.  OBJ units are sprite pixels (x right, y up, z toward viewer), UVs
    match the rule above.
"""

from __future__ import annotations

import io
import math
from typing import Any

import numpy as np

SHAPES = ("plane", "cube", "box", "octa")
# v2.5 re-check 9: per-face texture assignment — quad faces of cube/box only
FACES = ("front", "back", "left", "right", "top", "bottom")
FACE_SHAPES = ("cube", "box")
GIF_FRAMES_DEFAULT = 24
GIF_FPS_DEFAULT = 12
PREVIEW_SIZE_DEFAULT = 256
CAMERA_DISTANCE = 5.0
# v2.5 weekend check 8: projected bounding-box fit — the solid fills this share
# of the preview canvas (5 % margin on each side of the tighter axis).
FILL_FRACTION = 0.90
# v2.5 weekend check: one size range for CLI, Studio preview and export
MIN_SIZE = 8
MAX_SIZE = 1024
# GIF frame delay is stored in centiseconds (16-bit): 1..65535 cs = 10..655350 ms
GIF_MIN_FPS = 1000.0 / 655350.0
GIF_MAX_FPS = 1000.0


def _check_angles(yaw: float, pitch: float) -> None:
    if not (math.isfinite(float(yaw)) and math.isfinite(float(pitch))):
        raise ValueError("E_BAD_ANGLE: yaw and pitch must be finite")


# --- geometry ---------------------------------------------------------------

def _quad_face(corners: list[tuple[float, float, float]]) -> dict[str, Any]:
    """A quad (4 corners counter-clockwise seen from outside) + UVs."""
    return {"corners": corners,
            "uv": [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
            "tris": [(0, 1, 2), (0, 2, 3)]}


def build_geometry(shape: str, w: int, h: int) -> dict[str, Any]:
    """Return ``{"verts": [(x,y,z)...], "uvs": [(u,v)...], "faces": [...],
    "tris": [(i0,i1,i2)...] `` in sprite pixel units, centred on the origin."""
    if shape not in SHAPES:
        raise ValueError(f"E_BAD_SHAPE: unknown shape {shape!r} (use {', '.join(SHAPES)})")
    w = float(max(1, int(w)))
    h = float(max(1, int(h)))
    x0, x1 = -w / 2.0, w / 2.0
    y0, y1 = -h / 2.0, h / 2.0

    verts: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    tris: list[tuple[int, int, int, int, int, int]] = []  # (vi*, uvi*) per corner
    tri_faces: list[str | None] = []   # v2.5 re-check 9: face name per triangle

    def add(corners: list[tuple[float, float, float]], uv: list[tuple[float, float]],
            face: str | None = None):
        base = len(verts)
        verts.extend(corners)
        uvs.extend(uv)
        for a, b, c in ((0, 1, 2), (0, 2, 3)):
            tris.append((base + a, base + b, base + c, base + a, base + b, base + c))
            tri_faces.append(face)

    if shape == "plane":
        add([(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)],
            [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])
    else:
        d = w if shape == "cube" else (w / 2.0 if shape == "box" else w)
        z0, z1 = -d / 2.0, d / 2.0
        if shape == "octa":
            r = max(w, h) / 2.0
            top = len(verts)
            verts.extend([(0.0, r, 0.0), (0.0, -r, 0.0)])
            ring = [(r, 0.0, 0.0), (0.0, 0.0, r), (-r, 0.0, 0.0), (0.0, 0.0, -r)]
            rb = len(verts)
            verts.extend(ring)
            # 4 top triangles, 4 bottom triangles (outward winding).  Each
            # triangle takes the whole sprite width: apex at the top/bottom
            # centre, base corners at the two bottom/top corners.
            for i in range(4):
                j = (i + 1) % 4
                ub = len(uvs)
                uvs.extend([(0.5, 1.0), (1.0, 0.0), (0.0, 0.0)])
                tris.append((top, rb + j, rb + i, ub, ub + 1, ub + 2))
                tri_faces.append(None)
                ub = len(uvs)
                uvs.extend([(0.5, 0.0), (0.0, 1.0), (1.0, 1.0)])
                tris.append((top + 1, rb + i, rb + j, ub, ub + 1, ub + 2))
                tri_faces.append(None)
        else:
            quad_uv = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
            # front (+z), back (-z), right (+x), left (-x), top (+y), bottom (-y)
            add([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], quad_uv, "front")
            add([(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)], quad_uv, "back")
            add([(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)], quad_uv, "right")
            add([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], quad_uv, "left")
            add([(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)], quad_uv, "top")
            add([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], quad_uv, "bottom")
    return {"verts": verts, "uvs": uvs, "tris": tris, "tri_faces": tri_faces,
            "w": int(w), "h": int(h)}


def snap_face_texture(rgba: np.ndarray, palette_size: int | None = None):
    """v2.5 owner re-check 10 (failure 3): snap one face-texture photo to a 1x
    index map, using the same dense-grid guard as the candidate plan.

    Returns ``(StageAResult, pitch_used, escalated)``.  A dense auto grid
    (>= DENSE_CELL_THRESHOLD cells) is NOT run — it would burn the 20 s budget
    and fail — instead the pitch is raised (x1.5, then the smallest integer
    scale below the threshold) and the first grid under the cap is snapped.
    """
    from .cancel import BudgetExceeded, DENSE_CELL_THRESHOLD, snap_time_budget
    from .grid_recover import candidate_plan, recover_grid
    from .pipeline import run_stage_a
    from .preprocess import step_a0

    h, w = int(rgba.shape[0]), int(rgba.shape[1])
    a0 = step_a0(rgba)
    grid = recover_grid(a0.rgba, a0.fg, time_budget_s=snap_time_budget(w, h))
    pairs = list(getattr(grid, "top_pairs", []) or [])
    if not pairs:
        pairs = [{"score": float(getattr(grid, "score_dp", 0.0)),
                  "pitch_x": float(grid.pitch_x), "pitch_y": float(grid.pitch_y),
                  "phase_x": float(grid.phase_x), "phase_y": float(grid.phase_y),
                  "cols": int(grid.cols), "rows": int(grid.rows)}]
    plan = candidate_plan(pairs, w, h)
    last_err: Exception | None = None
    for entry in plan:
        pair = entry["pair"]
        if int(pair["cols"]) * int(pair["rows"]) >= DENSE_CELL_THRESHOLD:
            continue  # pre-judged by cell count — never attempted (no 20 s burn)
        try:
            res = run_stage_a(
                a0.rgba, palette_size=palette_size, a0_result=a0,
                grid_override={"pitch_x": pair["pitch_x"], "pitch_y": pair["pitch_y"],
                               "phase_x": pair["phase_x"], "phase_y": pair["phase_y"],
                               "cols": pair["cols"], "rows": pair["rows"],
                               "score": pair.get("score", 0.0)},
            )
        except BudgetExceeded as e:  # below the cap: should not happen, keep trying
            last_err = e
            continue
        return res, float(pair["pitch_x"]), bool(entry.get("escalated"))
    if last_err is not None:
        raise last_err
    from .cancel import DENSE_STAGE_BUDGET_S
    raise BudgetExceeded("dense_grid_budget_exceeded", phase="a1", budget_s=DENSE_STAGE_BUDGET_S,
                         elapsed_s=0.0, grid={"cols": w, "rows": h},
                         hint="면 사진의 격자가 너무 빽빽해요. 더 작은 이미지를 써 보세요.")


# --- rasteriser -------------------------------------------------------------

def _rot_matrix(yaw_deg: float, pitch_deg: float) -> np.ndarray:
    y = math.radians(yaw_deg)
    p = math.radians(pitch_deg)
    cy, sy = math.cos(y), math.sin(y)
    cp, sp = math.cos(p), math.sin(p)
    ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]])
    rx = np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]])
    return rx @ ry


def render_view(
    idx: np.ndarray,
    palette_hex: list[str],
    *,
    shape: str = "cube",
    yaw: float = 0.0,
    pitch: float = 20.0,
    size: int = PREVIEW_SIZE_DEFAULT,
    bg: tuple[int, int, int, int] = (0, 0, 0, 0),
    fixed_scale: float | None = None,
    face_tex: dict[str, dict[str, Any]] | None = None,
) -> np.ndarray:
    """Render one view: RGBA uint8 array ``(size, size, 4)``, Nearest sampling.

    v2.5 re-check 9: ``face_tex`` maps a face name (front/back/left/right/top/
    bottom, cube/box only) to ``{"idx": 2-D index array, "palette": [hex, ...]}``.
    A face without an entry uses the sprite itself (unchanged behaviour).
    """
    idx = np.asarray(idx)
    h, w = int(idx.shape[0]), int(idx.shape[1])
    size = int(size)
    if size < MIN_SIZE:
        raise ValueError("E_BAD_SIZE: size must be >= 8")
    if size > MAX_SIZE:
        raise ValueError("E_BAD_SIZE: size must be <= 1024")
    _check_angles(yaw, pitch)

    def _pal_table(hexes: list[str]) -> np.ndarray:
        p = np.zeros((256, 4), dtype=np.uint8)
        p[0] = (0, 0, 0, 0)
        for i, hx in enumerate(hexes[:255], start=1):
            hx = hx.lstrip("#")
            p[i] = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), 255)
        return p

    pal = _pal_table(palette_hex)
    # face textures are only meaningful on the flat quads of cube/box
    ftab: dict[str, dict[str, Any]] = {}
    if face_tex and shape in FACE_SHAPES:
        for fname, ft in face_tex.items():
            if fname not in FACES or ft is None:
                continue
            fidx = np.asarray(ft["idx"])
            ftab[fname] = {"idx": fidx.astype(np.uint8),
                           "pal": _pal_table(list(ft.get("palette") or [])),
                           "w": int(fidx.shape[1]), "h": int(fidx.shape[0])}

    geo = build_geometry(shape, w, h)
    V = np.asarray(geo["verts"], dtype=np.float64)
    R = _rot_matrix(yaw, pitch)
    P = V @ R.T                       # camera space: +z toward the viewer
    span = max(w, h) * 1.15
    cam = CAMERA_DISTANCE * span                  # camera z, in sprite pixels
    f = (size * 0.5) * (cam / span)               # perspective scale
    zc = cam - P[:, 2]                             # distance from camera (>0)
    sx = size * 0.5 + f * P[:, 0] / zc
    sy = size * 0.5 - f * P[:, 1] / zc             # image y goes down
    # v2.5 weekend check 8: the fixed camera distance left the solid in a small
    # part of the frame (a 256 px cube covered only ~1/3 of it and looked tiny).
    # Fit the projected bounding box to FILL_FRACTION of the canvas instead, so
    # the shape fills the preview area; the scale is shared across a GIF's frames
    # so a rotation does not pulse in size.
    bx0, bx1 = float(sx.min()), float(sx.max())
    by0, by1 = float(sy.min()), float(sy.max())
    bw = max(bx1 - bx0, 1e-9)
    bh = max(by1 - by0, 1e-9)
    k_fit = min(size * FILL_FRACTION / bw, size * FILL_FRACTION / bh)
    if fixed_scale is not None:
        k_fit = float(fixed_scale)
    cx, cy = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5
    sx = (sx - cx) * k_fit + size * 0.5
    sy = (sy - cy) * k_fit + size * 0.5

    out = np.zeros((size, size, 4), dtype=np.uint8)
    out[:, :] = bg
    zbuf = np.full((size, size), np.inf, dtype=np.float64)

    light = np.array([0.35, 0.55, 0.75])
    light /= np.linalg.norm(light)

    tris = geo["tris"]
    tri_faces = geo.get("tri_faces") or [None] * len(tris)
    order = []
    for ti, t in enumerate(tris):
        a, b, c = t[0], t[1], t[2]
        depth = (zc[a] + zc[b] + zc[c]) / 3.0
        n = np.cross(P[b] - P[a], P[c] - P[a])
        nn = np.linalg.norm(n)
        if nn < 1e-9:
            continue
        n = n / nn
        # back-face cull (camera looks along -z from +z)
        if n[2] <= 0.0 and shape != "plane":
            continue
        shade = 0.55 + 0.45 * max(0.0, float(n @ light))
        order.append((depth, shade, ti, t))
    order.sort(key=lambda x: -x[0])   # far → near (painter's algorithm)

    for depth, shade, ti, t in order:
        face_name = tri_faces[ti]
        ft = ftab.get(face_name) if face_name else None
        if ft is not None:
            idx_u, pal_u, w_u, h_u = ft["idx"], ft["pal"], ft["w"], ft["h"]
        else:
            idx_u, pal_u, w_u, h_u = idx, pal, w, h
        i0, i1, i2, u0, u1, u2 = t
        x = np.array([sx[i0], sx[i1], sx[i2]])
        y = np.array([sy[i0], sy[i1], sy[i2]])
        z = np.array([zc[i0], zc[i1], zc[i2]])
        uv = np.array([geo["uvs"][u0], geo["uvs"][u1], geo["uvs"][u2]])
        minx = max(0, int(math.floor(x.min())))
        maxx = min(size - 1, int(math.ceil(x.max())))
        miny = max(0, int(math.floor(y.min())))
        maxy = min(size - 1, int(math.ceil(y.max())))
        if maxx < minx or maxy < miny:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(minx, maxx + 1) + 0.5,
                             np.arange(miny, maxy + 1) + 0.5)
        b0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        b1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        b2 = 1.0 - b0 - b1
        inside = (b0 >= -1e-6) & (b1 >= -1e-6) & (b2 >= -1e-6)
        if not inside.any():
            continue
        # perspective-correct depth for the z buffer
        inv_z = 1.0 / np.maximum(z, 1e-6)
        zz = 1.0 / np.maximum(b0 * inv_z[0] + b1 * inv_z[1] + b2 * inv_z[2], 1e-9)
        # screen-space barycentrics already good enough for UVs with nearest
        u = (b0 * uv[0, 0] + b1 * uv[1, 0] + b2 * uv[2, 0])
        v = (b0 * uv[0, 1] + b1 * uv[1, 1] + b2 * uv[2, 1])
        sub = (slice(miny, maxy + 1), slice(minx, maxx + 1))
        better = inside & (zz < zbuf[sub])
        if not better.any():
            continue
        zbuf[sub][better] = zz[better]
        cols = np.clip(np.floor(u * w_u).astype(int), 0, w_u - 1)
        rows = np.clip(np.floor((1.0 - v) * h_u).astype(int), 0, h_u - 1)
        tex = idx_u[rows, cols].astype(np.uint8)
        rgba = pal_u[tex]
        opaque = better & (rgba[..., 3] > 0)
        if not opaque.any():
            continue
        shaded = (rgba[..., :3].astype(np.float64) * shade).astype(np.uint8)
        dest = out[sub]
        dest[opaque, :3] = shaded[opaque]
        dest[opaque, 3] = rgba[opaque, 3]
    return out


def render_gif(
    idx: np.ndarray,
    palette_hex: list[str],
    *,
    shape: str = "cube",
    pitch: float = 20.0,
    size: int = PREVIEW_SIZE_DEFAULT,
    frames: int = GIF_FRAMES_DEFAULT,
    fps: float = GIF_FPS_DEFAULT,
    face_tex: dict[str, dict[str, Any]] | None = None,
) -> bytes:
    """Full yaw turn as an animated GIF (loops forever)."""
    from PIL import Image

    if int(frames) < 1:
        raise ValueError("E_BAD_FRAMES: frames must be >= 1")
    if not math.isfinite(float(fps)) or float(fps) <= 0:
        raise ValueError("E_BAD_FPS: fps must be a finite number > 0")
    _check_angles(0.0, pitch)
    frames = int(frames)
    # GIF stores the frame delay in centiseconds, 16-bit: clamp to 1..65535 cs
    # (10 ms .. 65.535 s) so a huge/tiny fps cannot crash the encoder.
    # v2.5 weekend check 3: a subnormal fps (e.g. 1e-320) makes 100/fps inf —
    # int(round(inf)) is OverflowError, so clamp before the int().
    delay_cs = 100.0 / float(fps)
    centis = 65535 if not math.isfinite(delay_cs) or delay_cs >= 65535.0 \
        else max(1, int(round(delay_cs)))
    duration = centis * 10
    # v2.5 weekend check 8: one shared fit scale for all frames so the solid
    # does not pulse in size as it turns (the bbox is widest at 45 deg).
    h_i, w_i = int(idx.shape[0]), int(idx.shape[1])
    geo = build_geometry(shape, w_i, h_i)
    V = np.asarray(geo["verts"], dtype=np.float64)
    span = max(w_i, h_i) * 1.15
    cam = CAMERA_DISTANCE * span
    f = (size * 0.5) * (cam / span)
    k_shared = None
    for i in range(frames):
        R = _rot_matrix(360.0 * i / frames, pitch)
        P = V @ R.T
        zc = cam - P[:, 2]
        sx = size * 0.5 + f * P[:, 0] / zc
        sy = size * 0.5 - f * P[:, 1] / zc
        bw = max(float(sx.max() - sx.min()), 1e-9)
        bh = max(float(sy.max() - sy.min()), 1e-9)
        k = min(size * FILL_FRACTION / bw, size * FILL_FRACTION / bh)
        k_shared = k if k_shared is None else min(k_shared, k)
    imgs = []
    for i in range(frames):
        rgba = render_view(idx, palette_hex, shape=shape, yaw=360.0 * i / frames,
                           pitch=pitch, size=size, fixed_scale=k_shared,
                           face_tex=face_tex)
        imgs.append(Image.fromarray(rgba, mode="RGBA"))

    def _encode(dur_ms: int) -> bytes:
        b = io.BytesIO()
        imgs[0].save(b, format="GIF", save_all=True, append_images=imgs[1:],
                     duration=dur_ms, loop=0, disposal=2)
        return b.getvalue()

    try:
        return _encode(duration)
    except OverflowError:
        # v2.5 weekend check 4: PIL merges consecutive identical frames (e.g. an
        # all-transparent sprite) and sums their delays.  With a clamped 65.535 s
        # delay the merged sum no longer fits 16-bit centiseconds (OverflowError:
        # int too big to convert).  Shrink the per-frame delay so even all frames
        # merged stay inside 65.535 s.
        safe = max(10, (655350 // max(1, frames)) // 10 * 10)
        return _encode(safe)


# --- OBJ / MTL / texture export ---------------------------------------------

def export_obj(idx: np.ndarray, palette_hex: list[str], *, shape: str = "cube",
               png_bytes: bytes | None = None,
               texture_name: str = "texture.png",
               face_tex: dict[str, dict[str, Any]] | None = None) -> dict[str, bytes]:
    """Return ``{"<base>.obj": ..., "<base>.mtl": ..., "texture.png": png}``.

    v2.5 re-check 9: ``face_tex`` (cube/box only) adds one texture file per
    assigned face (``texture_<face>.png``) and a material per face in the .mtl;
    the .obj switches ``usemtl`` per face.  With no face texture the output is
    byte-for-byte the old export (sprite.obj / sprite.mtl / texture.png).
    """
    from .png_io import encode_indexed_png

    idx = np.asarray(idx)
    h, w = int(idx.shape[0]), int(idx.shape[1])
    geo = build_geometry(shape, w, h)
    pal_rgb = [tuple(int(hx.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
               for hx in palette_hex]
    if png_bytes is None:
        png_bytes = encode_indexed_png(w, h, pal_rgb, idx.astype(np.uint8).tobytes(),
                                       deterministic=True)
    faces = {}
    if face_tex and shape in FACE_SHAPES:
        for fname in FACES:
            ft = face_tex.get(fname)
            if ft is None:
                continue
            fidx = np.asarray(ft["idx"]).astype(np.uint8)
            fpal = [tuple(int(hx.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                    for hx in list(ft.get("palette") or [])]
            faces[fname] = encode_indexed_png(int(fidx.shape[1]), int(fidx.shape[0]),
                                              fpal, fidx.tobytes(), deterministic=True)
    lines = ["# GridLock 3D face-mapping export (v2.5)",
             "# sampler: nearest — set the texture filter to Nearest in your engine",
             f"mtllib sprite.mtl", "o gridlock_sprite"]
    for x, y, z in geo["verts"]:
        lines.append(f"v {x:.4f} {y:.4f} {z:.4f}")
    for u, v in geo["uvs"]:
        lines.append(f"vt {u:.6f} {v:.6f}")
    lines.append("vn 0.0000 0.0000 1.0000")
    tri_faces = geo.get("tri_faces") or [None] * len(geo["tris"])
    if not faces:
        lines.append("usemtl gridlock_sprite")
        lines.append("s off")
        for i0, i1, i2, u0, u1, u2 in geo["tris"]:
            lines.append(f"f {i0 + 1}/{u0 + 1} {i1 + 1}/{u1 + 1} {i2 + 1}/{u2 + 1}")
    else:
        lines.append("s off")
        cur_mat = None
        for ti, (i0, i1, i2, u0, u1, u2) in enumerate(geo["tris"]):
            fname = tri_faces[ti]
            mat = f"gridlock_sprite_{fname}" if (fname and fname in faces) else "gridlock_sprite"
            if mat != cur_mat:
                lines.append(f"usemtl {mat}")
                cur_mat = mat
            lines.append(f"f {i0 + 1}/{u0 + 1} {i1 + 1}/{u1 + 1} {i2 + 1}/{u2 + 1}")
    obj = ("\n".join(lines) + "\n").encode("utf-8")
    mtl_parts = ["# GridLock material (v2.5)\n",
                 "newmtl gridlock_sprite\n",
                 "Ka 0.0 0.0 0.0\nKd 1.0 1.0 1.0\nKs 0.0 0.0 0.0\n",
                 f"map_Kd {texture_name}\n"]
    out: dict[str, bytes] = {"sprite.obj": obj}
    for fname, data in faces.items():
        tname = f"texture_{fname}.png"
        mtl_parts.append(f"\nnewmtl gridlock_sprite_{fname}\n"
                         "Ka 0.0 0.0 0.0\nKd 1.0 1.0 1.0\nKs 0.0 0.0 0.0\n"
                         f"map_Kd {tname}\n")
        out[tname] = bytes(data)
    out["sprite.mtl"] = "".join(mtl_parts).encode("utf-8")
    out[texture_name] = bytes(png_bytes)
    return out
