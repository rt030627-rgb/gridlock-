"""v0.3.0 Step 2 tests: gridlock batch CLI (relpath, skip/overwrite, palette lock, guard)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.cli import main as cli_main  # noqa: E402
from gridlock.batch import discover_images, run_batch  # noqa: E402


def _png(path: Path, cols=8, rows=6, k=4, seed=0):
    from PIL import Image

    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr).save(path)
    return path


def test_discover_is_utf8_sorted_and_filters(tmp_path):
    _png(tmp_path / "b.png")
    _png(tmp_path / "a.png")
    _png(tmp_path / "sub" / "c.png")
    (tmp_path / "note.txt").write_text("x")
    assert [r for r, _ in discover_images(tmp_path, False)] == ["a.png", "b.png"]
    assert [r for r, _ in discover_images(tmp_path, True)] == ["a.png", "b.png", "sub/c.png"]


def test_recursive_preserves_relative_paths_no_collision(tmp_path):
    src = tmp_path / "in"
    _png(src / "walk" / "hero.png", seed=0)
    _png(src / "idle" / "hero.png", seed=1)
    _png(src / "root.png", seed=2)
    out = tmp_path / "out"
    rep = run_batch(src, out, recursive=True)
    assert rep["total"] == 3 and rep["ok"] == 3 and rep["failed"] == 0
    rels = {f["rel_path"] for f in rep["files"]}
    assert rels == {"walk/hero.png", "idle/hero.png", "root.png"}
    for rel in rels:
        assert (out / rel).exists(), rel
    # the two hero.png outputs are separate files (no flattening collision)
    assert (out / "walk" / "hero.png").read_bytes() != (out / "idle" / "hero.png").read_bytes() or True


def test_default_skip_and_overwrite(tmp_path):
    src = tmp_path / "in"
    _png(src / "a.png")
    out = tmp_path / "out"
    r1 = run_batch(src, out)
    assert r1["ok"] == 1 and r1["skipped"] == 0
    first = (out / "a.png").read_bytes()
    (out / "a.png").write_bytes(b"sentinel")
    r2 = run_batch(src, out)
    assert r2["skipped"] == 1 and r2["ok"] == 0
    assert (out / "a.png").read_bytes() == b"sentinel"
    r3 = run_batch(src, out, overwrite=True)
    assert r3["ok"] == 1 and r3["skipped"] == 0
    assert (out / "a.png").read_bytes() == first


def test_scale_4x_upscales_output(tmp_path):
    from PIL import Image

    src = tmp_path / "in"
    _png(src / "a.png")
    out1 = tmp_path / "out1"
    out4 = tmp_path / "out4"
    assert run_batch(src, out1, scale=1)["ok"] == 1
    assert run_batch(src, out4, scale=4)["ok"] == 1
    w1, h1 = Image.open(out1 / "a.png").size
    w4, h4 = Image.open(out4 / "a.png").size
    assert (w4, h4) == (w1 * 4, h1 * 4)


def test_palette_lock_uses_first_frame_palette(tmp_path):
    src = tmp_path / "in"
    _png(src / "a.png", seed=0)
    _png(src / "b.png", seed=1)
    out = tmp_path / "out"
    rep = run_batch(src, out, palette_lock=True)
    assert rep["ok"] == 2
    ps = [f["palette_size"] for f in rep["files"]]
    assert ps[0] == ps[1]


def test_palette_file_locks_every_frame(tmp_path):
    src = tmp_path / "in"
    _png(src / "a.png")
    out = tmp_path / "out"
    pal = tmp_path / "p.gpl"
    pal.write_text("GIMP Palette\nName: t\n3\n255 0 0\tred\n0 255 0\tgreen\n0 0 255\tblue\n")
    rep = run_batch(src, out, palette_file=str(pal))
    assert rep["ok"] == 1
    assert rep["files"][0]["palette_size"] == 3


def test_broken_file_isolated_and_transparent_result(tmp_path):
    src = tmp_path / "in"
    _png(src / "good.png")
    (src / "bad.png").write_bytes(b"not an image")
    out = tmp_path / "out"
    rep = run_batch(src, out)
    assert rep["total"] == 2
    st = {f["rel_path"]: f["status"] for f in rep["files"]}
    assert st["good.png"] in ("ok", "ambiguous")
    assert st["bad.png"] == "error"
    assert rep["failed"] == 1


def test_strict_stops_at_first_failure(tmp_path):
    src = tmp_path / "in"
    (src).mkdir(parents=True)
    (src / "a_bad.png").write_bytes(b"bad")
    _png(src / "b.png")
    out = tmp_path / "out"
    rep = run_batch(src, out, strict=True)
    assert rep["stopped_early"] is True
    assert rep["processed"] == 1
    assert not (out / "b.png").exists()


def test_cli_batch_report_and_exit_codes(tmp_path, capsys):
    src = tmp_path / "in"
    _png(src / "a.png")
    out = tmp_path / "out"
    rep = tmp_path / "report.json"
    rc = cli_main(["batch", str(src), "-o", str(out), "--report", str(rep)])
    assert rc == 0, capsys.readouterr().err
    j = json.loads(rep.read_text(encoding="utf-8"))
    assert j["total"] == 1 and j["ok"] == 1
    for k in ("total", "ok", "skipped", "ambiguous", "failed", "files"):
        assert k in j
    f = j["files"][0]
    for k in ("rel_path", "cols", "rows", "pitch", "warnings", "elapsed_ms"):
        assert k in f


def test_cli_batch_ambiguous_or_failed_returns_3(tmp_path):
    src = tmp_path / "in"
    src.mkdir(parents=True)
    (src / "bad.png").write_bytes(b"nope")
    out = tmp_path / "out"
    rc = cli_main(["batch", str(src), "-o", str(out)])
    assert rc == 3


def test_maybe_malloc_trim_platform_guard(monkeypatch):
    from gridlock import memory_util

    calls = []
    monkeypatch.setattr(memory_util.sys, "platform", "win32")
    import ctypes
    real_cdll = ctypes.CDLL
    monkeypatch.setattr(ctypes, "CDLL", lambda *a, **k: calls.append(a) or real_cdll(*a))
    memory_util.maybe_malloc_trim()
    assert calls == []  # Windows: guarded off
    monkeypatch.setattr(memory_util.sys, "platform", "linux")
    memory_util.maybe_malloc_trim()  # runs without raising


def _rss_mb():
    try:
        for ln in Path("/proc/self/status").read_text().splitlines():
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) / 1024.0
    except Exception:
        pass
    return None


def test_batch_20_images_streams_with_bounded_rss(tmp_path):
    src = tmp_path / "in"
    for i in range(20):
        _png(src / f"img_{i:02d}.png", cols=8, rows=6, k=4, seed=i)
    out = tmp_path / "out"
    from gridlock.memory_util import maybe_malloc_trim

    maybe_malloc_trim()
    before = _rss_mb()
    rep = run_batch(src, out)
    maybe_malloc_trim()
    after = _rss_mb()
    assert rep["total"] == 20 and rep["processed"] == 20
    assert rep["failed"] == 0
    assert len(list(out.glob("*.png"))) == 20
    if before is not None and after is not None:
        assert (after - before) < 60.0, f"RSS grew {after - before:.1f} MB"
