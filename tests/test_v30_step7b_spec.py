"""GridLock 3.0 Step 7b — spec conformance: partial field, per-frame lint, --dedupe-frames."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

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


def _folder(tmp_path: Path, offsets: list[int]) -> Path:
    d = tmp_path / "frames"
    d.mkdir(exist_ok=True)
    for i, off in enumerate(offsets):
        Image.fromarray(_art(offset=off), mode="RGBA").save(d / f"frame_{i}.png")
    return d


def test_payload_has_partial_and_frame_lint(tmp_path):
    folder = _folder(tmp_path, [0, 4])
    rc, payload = _run(["animate", str(folder), "-o", str(tmp_path / "out"), "--json"])
    assert rc == 0
    assert payload["partial"] is False
    assert payload["deduped_frames"] == 0
    assert isinstance(payload["frame_lint"], list) and len(payload["frame_lint"]) == 2
    assert set(payload["frame_lint"][0]) == {"frame", "pass", "failed"}


def test_partial_run_sets_partial_true_and_exit_3(tmp_path, monkeypatch):
    from gridlock.anim_input import AnimError

    folder = _folder(tmp_path, [0, 4])
    real = __import__("gridlock.anim_set", fromlist=["_run_frame"])._run_frame

    def flaky(a, i, **kw):
        if i == 1:
            raise AnimError("E_ANIM_FRAME_SIZE_MISMATCH", "boom", {"frame_index": i})
        return real(a, i, **kw)

    monkeypatch.setattr("gridlock.anim_set._run_frame", flaky)
    rc, payload = _run(["animate", str(folder), "-o", str(tmp_path / "out1"), "--json",
                        "--continue-on-error"])
    assert rc == 3
    assert payload["partial"] is True and payload["outcome"] == "partial_failure"
    assert payload["frames_ok"] == [0]
    assert payload["frames_failed"][0]["frame_index"] == 1
    rc2, payload2 = _run(["animate", str(folder), "-o", str(tmp_path / "out2"), "--json"])
    assert rc2 == 2 and payload2["ok"] is False


def test_dedupe_frames_merges_consecutive_duplicates(tmp_path):
    folder = _folder(tmp_path, [0, 0, 4])       # frame 1 duplicates frame 0
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(folder), "-o", str(out), "--json", "--dedupe-frames"])
    assert rc == 0, payload
    assert payload["frames"] == 2 and payload["deduped_frames"] == 1
    assert any("dedupe" in w for w in payload["warnings"])
    rc2, payload2 = _run(["animate", str(folder), "-o", str(tmp_path / "out2"), "--json"])
    assert payload2["frames"] == 3 and payload2["deduped_frames"] == 0


def test_dedupe_anim_unit_sums_durations():
    from gridlock.anim_input import AnimFrame, AnimSet, dedupe_anim

    a = np.zeros((4, 4, 4), dtype=np.uint8)
    b = a.copy()
    b[0, 0] = (255, 0, 0, 255)
    anim = AnimSet(frames=[AnimFrame(0, a, 80), AnimFrame(1, a, 120), AnimFrame(2, b, 50)],
                   source_kind="gif", width=4, height=4, durations_ms=[80, 120, 50])
    out, merged = dedupe_anim(anim)
    assert merged == 1
    assert out.count == 2 and out.durations_ms == [200, 50]
    assert [f.index for f in out.frames] == [0, 1]
