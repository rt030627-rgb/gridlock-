"""v2.5: engine metadata export — Godot ``SpriteFrames`` ``.tres`` alongside a sheet.

The sheet ZIP already carries ``sheet.png`` + ``sheet.json`` + ``palette.gpl``.
With ``--engine godot`` the ZIP also gets a Godot 4 ``SpriteFrames`` resource
(``sheet_frames.tres``) whose animation frames are ``AtlasTexture`` regions
pointing at ``sheet.png`` (pixel coordinates scaled like ``sheet.json``).
Nothing about the sheet itself changes.
"""

from __future__ import annotations

from typing import Any

ENGINES = ("godot",)
ENGINE_FILE = {"godot": "sheet_frames.tres"}


def _gd_str(s: str) -> str:
    return ('"' + str(s).replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n").replace("\r", "\\r") + '"')


def godot_sprite_frames_tres(
    placements: list[dict[str, Any]],
    *,
    scale: int = 1,
    image: str = "sheet.png",
    animation: str = "default",
    fps: float = 5.0,
    loop: bool = True,
) -> str:
    """Godot 4 SpriteFrames resource text for the sheet frames.

    ``placements`` is the same list ``build_sheet_json`` receives: ``x, y, w, h``
    in 1× sheet pixels.  Every frame becomes an ``AtlasTexture`` sub-resource
    with ``region = Rect2(x*scale, y*scale, w*scale, h*scale)``.
    """
    n = len(placements)
    load_steps = n + 2  # ext_resource + n sub_resources + resource
    out: list[str] = [
        f'[gd_resource type="SpriteFrames" load_steps={load_steps} format=3]',
        "",
        f'[ext_resource type="Texture2D" path="res://{image}" id="1_sheet"]',
        "",
    ]
    ids: list[str] = []
    for i, p in enumerate(placements):
        sid = f"AtlasTexture_{i}"
        ids.append(sid)
        x = int(p["x"]) * int(scale)
        y = int(p["y"]) * int(scale)
        w = int(p["w"]) * int(scale)
        h = int(p["h"]) * int(scale)
        out += [
            f'[sub_resource type="AtlasTexture" id="{sid}"]',
            'atlas = ExtResource("1_sheet")',
            f"region = Rect2({x}, {y}, {w}, {h})",
            "",
        ]
    out.append("[resource]")
    out.append("animations = [{")
    out.append('"frames": [')
    for i, sid in enumerate(ids):
        sep = "," if i < n - 1 else ""
        out += [
            "{",
            f'"duration": 1.0,',
            f'"texture": SubResource("{sid}")',
            "}" + sep,
        ]
    out += [
        "],",
        f'"loop": {"true" if loop else "false"},',
        f'"name": &{_gd_str(animation)},',
        f'"speed": {float(fps)}',
        "}]",
        "",
    ]
    return "\n".join(out)


def build_engine_meta(engine: str, placements: list[dict[str, Any]], *,
                      scale: int = 1, image: str = "sheet.png",
                      animation: str = "default", fps: float = 5.0,
                      loop: bool = True) -> tuple[str, bytes, dict[str, Any]]:
    """Return ``(filename, bytes, meta dict)`` for the engine metadata member."""
    if engine not in ENGINES:
        raise ValueError(f"E_BAD_ENGINE: unknown engine {engine!r} (use {', '.join(ENGINES)})")
    if engine == "godot":
        text = godot_sprite_frames_tres(
            placements, scale=scale, image=image, animation=animation,
            fps=fps, loop=loop,
        )
        name = ENGINE_FILE["godot"]
        meta = {"name": "godot", "file": name, "animation": animation,
                "fps": float(fps), "loop": bool(loop), "frames": len(placements)}
        return name, text.encode("utf-8"), meta
    raise ValueError(f"E_BAD_ENGINE: unknown engine {engine!r}")
