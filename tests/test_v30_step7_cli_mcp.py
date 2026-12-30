"""GridLock 3.0 Step 7 — CLI ``gridlock animate`` and MCP ``animate`` tool."""

from __future__ import annotations

import contextlib
import io
import json
import zipfile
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


def _folder(tmp_path: Path, n: int = 2) -> Path:
    d = tmp_path / "frames"
    d.mkdir()
    for i in range(n):
        Image.fromarray(_art(offset=i * 4), mode="RGBA").save(d / f"frame_{i}.png")
    return d


def test_cli_animate_folder_writes_a_sheet_zip(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(folder), "-o", str(out), "--json"])
    assert rc == 0, payload
    assert payload["ok"] is True and payload["command"] == "animate"
    assert payload["frames"] == 2 and payload["frames_total"] == 2
    assert (out / "sheet.zip").exists()
    zf = zipfile.ZipFile(out / "sheet.zip")
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["animation"]["durations_ms"] == [100, 100]
    assert "ref_frame" in js["meta"]["animation"]


def test_cli_animate_all_exports_with_parts_and_gif(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(folder), "-o", str(out), "--json",
                        "--export", "all", "--gif", "--parts"])
    assert rc == 0, payload
    for name in ("sheet.zip", "frames.zip", "animation.aseprite", "preview.gif"):
        assert (out / name).exists(), name
    assert payload["parts"] is not None and payload["parts"]["count"] >= 1
    assert len(payload["parts"]["tracks"]) == payload["parts"]["count"]


def test_cli_animate_gif_input(tmp_path):
    ims = [Image.fromarray(_art(offset=i * 4), mode="RGBA").convert("P") for i in range(2)]
    gif = tmp_path / "walk.gif"
    ims[0].save(gif, save_all=True, append_images=ims[1:], duration=80, loop=0, disposal=2)
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(gif), "-o", str(out), "--json"])
    assert rc == 0, payload
    assert payload["source_kind"] == "gif"
    assert payload["frames"] == 2


def test_cli_animate_missing_input_is_exit_6(tmp_path):
    rc, payload = _run(["animate", str(tmp_path / "nope.gif"), "-o", str(tmp_path / "o"), "--json"])
    assert rc == 6
    assert payload["error"]["code"] == "E_INPUT_NOT_FOUND"


def test_cli_animate_bad_pitch_is_exit_2(tmp_path):
    folder = _folder(tmp_path)
    rc, payload = _run(["animate", str(folder), "-o", str(tmp_path / "o"), "--json",
                        "--pitch", "0.5"])
    assert rc == 2
    assert payload["error"]["code"] == "E_BAD_GRID_OVERRIDE"


def test_mcp_animate_tool_returns_the_cli_contract(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    payload = mcp_tools.animate(str(folder), str(out), export="frames")
    assert payload["ok"] is True and payload["command"] == "animate"
    assert payload["exit_code"] == 0
    assert any(str(p).endswith("frames.zip") for p in payload["outputs"])
    assert payload["warnings"] == [] or isinstance(payload["warnings"], list)


def test_continue_on_error_marks_a_partial_set(tmp_path, monkeypatch):
    from gridlock.anim_input import AnimError
    from gridlock.anim_set import run_anim_set

    folder = _folder(tmp_path)
    from gridlock.anim_input import load_anim_set

    anim = load_anim_set(str(folder))
    real = __import__("gridlock.anim_set", fromlist=["_run_frame"])._run_frame

    def flaky(a, i, **kw):
        if i == 1:
            raise AnimError("E_ANIM_FRAME_SIZE_MISMATCH", "boom", {"frame_index": i})
        return real(a, i, **kw)

    monkeypatch.setattr("gridlock.anim_set._run_frame", flaky)
    res = run_anim_set(anim, continue_on_error=True)
    assert res.partial is True
    assert res.frame_errors[0]["frame_index"] == 1
    assert [f.index for f in res.frames] == [0]
    with pytest.raises(AnimError):
        run_anim_set(anim, continue_on_error=False)


def test_cli_animate_airborne_out_of_range_is_exit_2(tmp_path):
    folder = _folder(tmp_path)
    rc, payload = _run(["animate", str(folder), "-o", str(tmp_path / "o"), "--json",
                        "--airborne", "9"])
    assert rc == 2
    assert payload["error"]["code"] == "E_ANIM_ALIGN"
