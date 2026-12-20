"""v0.3.5: cross-platform safe file names (Windows reserved names, path parts).

Used by ``gridlock batch`` output paths and the studio's sheet frame metadata so
a name that is legal on Linux never becomes an un-creatable path on Windows
(``CON``, ``NUL``, trailing dot/space) and never carries a directory part.
"""

from __future__ import annotations

import sys
from pathlib import PurePosixPath
from urllib.parse import quote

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


# --- v0.5.7: RFC 5987 Content-Disposition + Windows cp949-safe output ----------

def ascii_fallback(name: str) -> str:
    """ASCII-only stand-in for a download filename (older browsers / Win cp949)."""
    out = []
    for ch in name:
        if 32 <= ord(ch) < 127 and ch not in '"\\':
            out.append(ch)
        else:
            out.append("_")
    s = "".join(out).strip(" .")
    return s or "download"


def content_disposition(filename: str, default: str = "download") -> str:
    """RFC 5987 attachment header: ASCII ``filename`` + UTF-8 ``filename*``.

    Starlette encodes response headers as latin-1, so a raw Korean name in a
    Content-Disposition header raises UnicodeEncodeError on every platform and
    Windows browsers mis-decode it.  The ASCII fallback keeps old clients
    working; ``filename*`` carries the exact UTF-8 name.
    """
    name = sanitize_filename(filename, default)
    fb = ascii_fallback(name)
    return f"attachment; filename=\"{fb}\"; filename*=UTF-8''{quote(name, safe='')}"


def ensure_utf8_stdio(stream=None) -> None:
    """Make CLI stdout/stderr UTF-8 with replacement so cp949 consoles never crash.

    On Windows a Korean/emoji path printed to a cp949 console raises
    UnicodeEncodeError.  Reconfiguring to UTF-8 with ``errors="replace"`` keeps
    the process alive (non-encodable characters become ``?``) without changing
    what Linux/macOS terminals show.
    """
    streams = [stream] if stream is not None else [sys.stdout, sys.stderr]
    for st in streams:
        if st is None:
            continue
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - StringIO / already-closed streams
            pass
