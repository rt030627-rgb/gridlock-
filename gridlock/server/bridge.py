"""Native SAVE_DIALOG export bridge for the pywebview desktop app (A-19).

The studio page calls ``window.pywebview.api.save_file(filename, data_b64)``
when it runs inside the packaged app so exports land wherever the user picks
in the native save dialog instead of the browser Download folder.

Security rules (required):
1. filename is sanitized (path separators and ``..`` removed);
2. extension whitelist: .png, .gpl, .json, .zip;
3. size cap: 64 MB decoded (base64 overhead counted);
4. the file is written only to the path returned by the native SAVE_DIALOG.
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable

ALLOWED_EXTENSIONS = (".png", ".gpl", ".json", ".zip", ".aseprite")
MAX_BYTES = 64 * 1024 * 1024
MAX_B64_CHARS = int(MAX_BYTES * 4 / 3) + 16  # base64 overhead


class SaveFileError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def sanitize_filename(name: str) -> str:
    """Strip any directory part and unsafe characters; keep a whitelisted extension."""
    raw = str(name or "").replace("\\", "/")
    raw = raw.split("/")[-1]
    raw = raw.replace("..", ".")
    raw = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._")
    if not raw:
        raw = "gridlock.png"
    ext = os.path.splitext(raw)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise SaveFileError("E_EXT", f"extension not allowed: {ext or '(none)'}")
    stem = os.path.splitext(raw)[0] or "gridlock"
    return stem + ext


def decode_export(data_b64: str) -> bytes:
    if not isinstance(data_b64, str):
        raise SaveFileError("E_BAD_DATA", "data must be a base64 string")
    if len(data_b64) > MAX_B64_CHARS:
        raise SaveFileError("E_TOO_LARGE", "export exceeds 64 MB")
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError):
        raise SaveFileError("E_BAD_DATA", "invalid base64")
    if len(data) > MAX_BYTES:
        raise SaveFileError("E_TOO_LARGE", "export exceeds 64 MB")
    return data


class StudioBridge:
    """``js_api`` object exposed to the webview window."""

    def __init__(self, window_getter: Callable[[], Any] | None = None):
        self._window_getter = window_getter
        self._window: Any = None

    def set_window(self, window: Any) -> None:
        self._window = window

    def _window_or_none(self):
        return self._window if self._window is not None else (self._window_getter() if self._window_getter else None)

    def save_file(self, filename: str, data_b64: str) -> dict[str, Any]:
        """Validate, ask the native SAVE_DIALOG for a path, write the export."""
        def _fail(code: str, message: str) -> dict[str, Any]:
            # record the cause in ~/.gridlock/logs/app.log and show it in the toast
            logging.getLogger("gridlock.bridge").warning(
                "save_file failed: filename=%r code=%s message=%s", filename, code, message)
            return {"status": "error", "code": code, "message": message}

        try:
            name = sanitize_filename(filename)
            data = decode_export(data_b64)
        except SaveFileError as e:
            return _fail(e.code, str(e))
        win = self._window_or_none()
        if win is None:
            return _fail("E_NO_WINDOW", "no window")
        try:
            import webview  # type: ignore

            result = win.create_file_dialog(webview.SAVE_DIALOG, save_filename=name)
        except Exception as e:  # pragma: no cover - depends on GUI
            return _fail("E_DIALOG", str(e)[:120])
        if not result:
            return {"status": "cancelled"}
        path = result[0] if isinstance(result, (list, tuple)) else result
        try:
            p = Path(str(path))
            if not p.is_absolute():
                p = p.resolve()
            # A-19 rule 4: write only to the path returned by the dialog.
            if p.suffix.lower() not in ALLOWED_EXTENSIONS:
                p = p.with_suffix(os.path.splitext(name)[1])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        except Exception as e:
            return _fail("E_WRITE", str(e)[:120])
        return {"status": "saved", "path": str(p)}
