"""v0.6.6 automation A3 — folder batch: pitch/palette lock, per-file failure
reasons, and the machine-readable batch result.

1. Folder in → all images converted; ``--recursive`` includes sub-folders.
2. One bad file does not stop the rest; each failure records ``error_code`` and
   ``error_message``.
3. ``--json`` returns a per-file list plus a summary (ok/failed counts) and an
   ``outcome`` that separates a partial failure (``partial_failure``) from an
   all-failed run (``failed``) and from ambiguity (``ambiguous``). The exit code
   stays the A2 table: 0 ok, 3 when any frame failed or was ambiguous.
4. One pitch for the whole folder: ``--pitch-lock`` (first good frame) or
   ``--pitch K[KX,KY]`` (explicit value), alongside the existing palette lock.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0) -> Path:
    """An opaque two-colour checker with a 1-cell transparent margin."""
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)
    return path


def _run_json(argv, capsys):
    from gridlock.cli import main

    rc = main(argv)
    out = capsys.readouterr()
    lines = [ln for ln in out.out.splitlines() if ln.strip()]
    assert len(lines) == 1, out.out
    return rc, json.loads(lines[0])


# --- 1) folder + recursive ------------------------------------------------

def test_batch_folder_converts_all_images_and_recursive_includes_subfolders(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    _sprite(src / "sub" / "c.png", seed=2)

    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "flat"), "--json"], capsys)
    assert rc == 0 and j["outcome"] == "ok"
    assert j["counts"]["total"] == 2 and j["counts"]["ok"] == 2
    assert [f["rel_path"] for f in j["files"]] == ["a.png", "b.png"]
    assert not (tmp_path / "flat" / "sub" / "c.png").exists()

    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "rec"), "--recursive", "--json"],
                      capsys)
    assert rc == 0 and j["outcome"] == "ok"
    assert j["counts"]["total"] == 3 and j["counts"]["ok"] == 3
    assert [f["rel_path"] for f in j["files"]] == ["a.png", "b.png", "sub/c.png"]
    for rel in ("a.png", "b.png", "sub/c.png"):
        assert (tmp_path / "rec" / rel).exists(), rel


# --- 2) per-file failure isolation + reason -------------------------------

def test_one_bad_file_does_not_stop_the_rest_and_reason_is_recorded(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png")
    (src / "broken.png").write_bytes(b"not an image")
    _sprite(src / "z.png", seed=1)

    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"), "--json"], capsys)
    assert rc == 3 and j["exit_code"] == 3 and j["ok"] is False
    assert j["outcome"] == "partial_failure"
    assert j["counts"] == {"total": 3, "processed": 3, "ok": 2, "skipped": 0,
                           "ambiguous": 0, "failed": 1}
    assert j["summary"]["partial_failure"] is True and j["summary"]["all_failed"] is False
    by = {f["rel_path"]: f for f in j["files"]}
    assert by["a.png"]["status"] == "ok" and by["z.png"]["status"] == "ok"
    bad = by["broken.png"]
    assert bad["status"] == "error"
    assert bad["error_code"] and isinstance(bad["error_message"], str) and bad["error_message"]
    assert (tmp_path / "out" / "a.png").exists() and (tmp_path / "out" / "z.png").exists()
    assert not (tmp_path / "out" / "broken.png").exists()


def test_all_failed_is_distinguished_from_partial(tmp_path, capsys):
    src = tmp_path / "in"
    src.mkdir()
    (src / "x.png").write_bytes(b"bad")
    (src / "y.png").write_bytes(b"also bad")

    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"), "--json"], capsys)
    assert rc == 3 and j["outcome"] == "failed"
    assert j["summary"]["all_failed"] is True and j["summary"]["partial_failure"] is False
    assert j["counts"]["failed"] == 2 and j["counts"]["ok"] == 0
    assert all(f["error_code"] for f in j["files"])


def test_report_file_still_written_with_reasons(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png")
    (src / "bad.png").write_bytes(b"bad")
    rep = tmp_path / "report.json"

    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"),
                       "--report", str(rep), "--json"], capsys)
    assert rc == 3 and j["report"] == str(rep)
    r = json.loads(rep.read_text(encoding="utf-8"))
    assert r["partial_failure"] is True and r["failed"] == 1
    bad = next(f for f in r["files"] if f["status"] == "error")
    assert bad["error_code"] and bad["error_message"]


def test_clean_run_json_lists_files_and_summary(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"), "--json"], capsys)
    assert rc == 0 and j["outcome"] == "ok" and j["ok"] is True
    assert j["summary"] == {"total": 2, "processed": 2, "succeeded": 2, "ok": 2,
                            "skipped": 0, "ambiguous": 0, "failed": 0,
                            "partial_failure": False, "all_failed": False,
                            "stopped_early": False}
    for f in j["files"]:
        assert {"rel_path", "out_path", "status", "cols", "rows", "pitch",
                "palette_size", "warnings", "elapsed_ms"} <= set(f)


# --- 3) pitch lock --------------------------------------------------------

def test_pitch_lock_uses_first_good_frame_for_every_file(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png", k=4)           # pitch 4
    _sprite(src / "b.png", k=2, seed=1)   # would be pitch 2 without the lock
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"),
                       "--pitch-lock", "--json"], capsys)
    assert rc == 0 and j["pitch_lock"] is True
    assert j["pitch_source"] == "first_frame"
    assert j["pitch"] == [4.0, 4.0]
    assert [f["pitch"] for f in j["files"]] == [[4.0, 4.0], [4.0, 4.0]]


def test_explicit_pitch_applies_to_all_and_bad_pitch_is_exit_2(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png", k=4)
    _sprite(src / "b.png", k=2, seed=1)
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"),
                       "--pitch", "3", "--json"], capsys)
    assert rc == 0 and j["pitch_source"] == "explicit" and j["pitch"] == [3.0, 3.0]
    assert [f["pitch"] for f in j["files"]] == [[3.0, 3.0], [3.0, 3.0]]

    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "o2"),
                       "--pitch", "0.5", "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_GRID_OVERRIDE"


def test_pitch_lock_with_palette_lock_together(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png", k=4)
    _sprite(src / "b.png", k=2, seed=1)
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"),
                       "--pitch-lock", "--palette-lock", "--json"], capsys)
    assert rc == 0 and j["pitch_lock"] and j["palette_lock"]
    ps = [f["palette_size"] for f in j["files"]]
    assert ps[0] == ps[1] and len(ps) == 2
    assert [f["pitch"] for f in j["files"]] == [[4.0, 4.0], [4.0, 4.0]]


def test_pitch_lock_first_frame_broken_falls_back_to_first_good(tmp_path, capsys):
    src = tmp_path / "in"
    (src).mkdir(parents=True)
    (src / "a_bad.png").write_bytes(b"bad")
    _sprite(src / "b.png", k=3, seed=1)
    _sprite(src / "c.png", k=2, seed=2)
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"),
                       "--pitch-lock", "--json"], capsys)
    assert rc == 3 and j["outcome"] == "partial_failure"
    assert j["pitch"] == [3.0, 3.0] and j["pitch_source"] == "first_frame"
    ok = {f["rel_path"]: f["pitch"] for f in j["files"] if f["status"] == "ok"}
    assert ok == {"b.png": [3.0, 3.0], "c.png": [3.0, 3.0]}


def test_pitch_lock_without_lock_keeps_each_frame_pitch(tmp_path, capsys):
    src = tmp_path / "in"
    _sprite(src / "a.png", k=4)
    _sprite(src / "b.png", k=2, seed=1)
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"), "--json"], capsys)
    assert rc == 0 and j["pitch_lock"] is False and j["pitch"] is None
    assert j["pitch_source"] is None
    assert [f["pitch"] for f in j["files"]] == [[4.0, 4.0], [2.0, 2.0]]


def test_batch_parser_has_a3_options():
    from gridlock.cli import build_parser

    args = build_parser().parse_args(["batch", "in", "-o", "out", "--pitch-lock"])
    assert args.pitch_lock is True and args.pitch is None
    args = build_parser().parse_args(["batch", "in", "-o", "out", "--pitch", "4,4"])
    assert args.pitch == "4,4"


def test_round11_batch_json_contract_still_holds(tmp_path, capsys):
    """A2's batch --json fields stay (counts, outputs) alongside the new ones."""
    src = tmp_path / "in"
    _sprite(src / "a.png")
    rc, j = _run_json(["batch", str(src), "-o", str(tmp_path / "out"), "--json"], capsys)
    assert rc == 0 and j["command"] == "batch"
    assert j["counts"]["ok"] == 1 and j["outputs"] == [str(tmp_path / "out")]
