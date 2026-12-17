"""v0.3.5: cross-platform safe file names (Windows reserved names, path parts).

Used by ``gridlock batch`` output paths and the studio's sheet frame metadata so
a name that is legal on Linux never becomes an un-creatable path on Windows
(``CON``, ``NUL``, trailing dot/space) and never carries a directory part.
"""

from __future__ import annotations

from pathlib import PurePosixPath

RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str | None, default: str = "frame.png") -> str:
    """Keep only the last path component, drop control chars, trim trailing dots/spaces."""
    s = (name or "").replace("\x00", "")
    s = s.replace("\\", "/")
    s = s.rsplit("/", 1)[-1]
    s = "".join(c for c in s if c >= " " and c != "\x7f")
    s = s.strip().rstrip(" .")
    if not s or s in (".", ".."):
        s = default
    if len(s) > 200:
        p = PurePosixPath(s)
        stem, suf = p.stem, p.suffix
        s = stem[: 200 - len(suf)] + suf
    return s


def _win_safe_component(part: str) -> str:
    stripped = part.rstrip(" .")
    if not stripped:
        stripped = "_"
    if stripped.upper() in RESERVED_WIN_NAMES or stripped.split(".")[0].upper() in RESERVED_WIN_NAMES:
        stripped = "_" + stripped
    return stripped


def safe_relative_png(rel_posix: str) -> str:
    """Make a relative POSIX path safe on Windows and force a ``.png`` suffix."""
    p = PurePosixPath(rel_posix)
    parts = list(p.parts)
    if not parts:
        return "_.png"
    name = parts[-1]
    stem = PurePosixPath(name).stem
    parts[-1] = _win_safe_component(stem) + ".png"
    for i in range(len(parts) - 1):
        parts[i] = _win_safe_component(parts[i])
    return "/".join(parts)
