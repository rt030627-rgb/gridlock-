"""GridLock 3.0 safety sweep (2027-01-01) — bad input must fail with a cause, not crash.

Regression tests for the two gaps found by the sweep:

* ``animate --palette-size 0`` (or any out-of-range value) crashed deep in
  ``build_union_palette`` with IndexError and surfaced as ``E_INTERNAL`` exit 5.
  It must be ``E_BAD_PALETTE_SIZE`` exit 2, the same as ``snap``.
* MCP ``parts`` on an unreadable/corrupt image raised ``UnidentifiedImageError``
  out of the tool instead of returning the structured ``E_INPUT_FORMAT`` payload.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gridlock import mcp_tools
from gridlock.cli import main


def _art(offset: int = 0, size: int = 32, pitch: int = 8) -> np.ndarray:
    a = np.zeros((size, size, 4), dtype=np.uint8)
    y0, x0 = 2 * pitch, pitch + offset
    a[y0:y0 + 2 * pitch, x0:x0 + 2 * pitch] = (220, 40, 40, 255)
    a[y0 + pitch:y0 + 2 * pitch, x0:x0 + pitch] = (40, 90, 220, 255)
    return a


def _gif(tmp_path: Path) -> Path:
    ims = [Image.fromarray(_art(i * 4), mode="RGBA").convert("P") for i in range(2)]
    p = tmp_path / "walk.gif"
    ims[0].save(p, save_all=True, append_images=ims[1:], duration=80, loop=0)
    return p


def _run(argv: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = main(argv)
    payload = {}
    for line in reversed(buf.getvalue().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            payload = json.loads(line)
            break
    return rc, payload


@pytest.mark.parametrize("value", ["0", "-5"])
def test_animate_bad_palette_size_is_exit_2(tmp_path: Path, value: str):
    gif = _gif(tmp_path)
    rc, payload = _run(["animate", str(gif), "-o", str(tmp_path / "out"),
                        "--palette-size", value, "--json"])
    assert rc == 2, payload
    assert payload["error"]["code"] == "E_BAD_PALETTE_SIZE"
    assert payload["exit_code"] == 2


def test_animate_palette_size_256_is_exit_2(tmp_path: Path):
    gif = _gif(tmp_path)
    rc, payload = _run(["animate", str(gif), "-o", str(tmp_path / "out"),
                        "--palette-size", "256", "--json"])
    assert rc == 2 and payload["error"]["code"] == "E_BAD_PALETTE_SIZE"


def test_mcp_parts_on_corrupt_image_returns_a_structured_error(tmp_path: Path):
    bad = tmp_path / "zero.png"
    bad.write_bytes(b"")
    res = mcp_tools.parts(str(bad))
    assert res["ok"] is False
    assert res["exit_code"] == 2
    assert res["error"]["code"] == "E_INPUT_FORMAT"


def _gif_bytes(tmp_path: Path) -> bytes:
    return _gif(tmp_path).read_bytes()


def test_gif_truncated_at_any_offset_is_a_caused_error(tmp_path: Path):
    """Every truncation point must raise AnimError, never IndexError/struct.error."""
    from gridlock.anim_input import AnimError, decode_gif

    data = _gif_bytes(tmp_path)
    for k in range(len(data)):
        p = tmp_path / "trunc.gif"
        p.write_bytes(data[:k])
        try:
            decode_gif(p)
        except AnimError:
            continue
        except Exception as exc:  # pragma: no cover - the bug this guards against
            raise AssertionError(f"offset {k}: {type(exc).__name__}: {exc}") from exc


def test_gif_header_with_huge_canvas_is_too_large_not_memory_error(tmp_path: Path):
    import struct

    from gridlock.anim_input import AnimError, decode_gif

    data = bytearray(_gif_bytes(tmp_path))
    data[6:10] = struct.pack("<HH", 60000, 60000)
    p = tmp_path / "bigdim.gif"
    p.write_bytes(bytes(data))
    with pytest.raises(AnimError) as e:
        decode_gif(p)
    assert e.value.code == "E_INPUT_TOO_LARGE"


def test_gif_with_zero_canvas_is_decode_error(tmp_path: Path):
    import struct

    from gridlock.anim_input import AnimError, decode_gif

    data = bytearray(_gif_bytes(tmp_path))
    data[6:10] = struct.pack("<HH", 0, 0)
    p = tmp_path / "zerodim.gif"
    p.write_bytes(bytes(data))
    with pytest.raises(AnimError) as e:
        decode_gif(p)
    assert e.value.code == "E_ANIM_DECODE"


def test_animate_too_large_gif_exit_2(tmp_path: Path):
    import struct

    data = bytearray(_gif_bytes(tmp_path))
    data[6:10] = struct.pack("<HH", 60000, 60000)
    p = tmp_path / "bigdim.gif"
    p.write_bytes(bytes(data))
    rc, payload = _run(["animate", str(p), "-o", str(tmp_path / "out"), "--json"])
    assert rc == 2, payload
    assert payload["error"]["code"] == "E_INPUT_TOO_LARGE"
