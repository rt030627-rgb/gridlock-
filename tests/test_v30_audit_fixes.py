"""2027-01-01 audit fixes: regression tests.

Covers:
  * sample_cells vectorised 2-means on large cells == scalar path (bit-identical)
  * corrupt job file surfaces as a FAILED job instead of vanishing
  * cli._write_bytes has a single definition returning str on OSError
  * sheet frame entry carries a1_cache_save_failed warning when the cache write fails
"""

from __future__ import annotations

import numpy as np


def _two_colour_cells_image() -> tuple[np.ndarray, np.ndarray, list[int], list[int]]:
    """96x96 image, 12x12 cells (n = 144 > 64): each cell is mostly colour A with
    a patch of colour B so the 2-means minority / mixel paths both run."""
    rng = np.random.default_rng(3)
    h = w = 96
    img = np.zeros((h, w, 4), dtype=np.uint8)
    img[..., 3] = 255
    a = np.array([210, 70, 60])
    b = np.array([50, 160, 220])
    for cy in range(0, h, 12):
        for cx in range(0, w, 12):
            img[cy:cy + 12, cx:cx + 12, :3] = a
            img[cy:cy + 4, cx:cx + 4, :3] = b
            # a little noise so var > gate
            noise = rng.integers(-6, 7, size=(12, 12, 3))
            img[cy:cy + 12, cx:cx + 12, :3] = np.clip(
                img[cy:cy + 12, cx:cx + 12, :3].astype(int) + noise, 0, 255).astype(np.uint8)
    fg = np.ones((h, w), dtype=bool)
    edges = list(range(0, w + 1, 12))
    return img, fg, edges, edges


def test_sample_cells_batch_matches_scalar_on_large_cells(monkeypatch):
    from gridlock import sampler

    img, fg, ex, ey = _two_colour_cells_image()
    r_batch = sampler.sample_cells(img, fg, ex, ey)
    m_batch = sampler.mixel_warning(img, fg, ex, ey, r_batch.opaque, r_batch.var)

    monkeypatch.setattr(sampler, "_BATCH_MAX_PATCH", 0)   # force the scalar 2-means path
    r_scalar = sampler.sample_cells(img, fg, ex, ey)
    m_scalar = sampler.mixel_warning(img, fg, ex, ey, r_scalar.opaque, r_scalar.var)

    assert np.array_equal(r_batch.ok, r_scalar.ok)
    assert np.array_equal(r_batch.var, r_scalar.var)
    assert np.array_equal(r_batch.opaque, r_scalar.opaque)
    assert r_batch.minority_adopted == r_scalar.minority_adopted
    assert m_batch == m_scalar


def test_corrupt_job_file_is_recorded_not_dropped(tmp_path):
    from gridlock.server.store import ProjectStore

    s = ProjectStore(tmp_path / "projects")
    s.create("p1")
    j = s.create_job("p1", "stage-a")
    jf = tmp_path / "projects" / "p1" / "jobs" / f"{j['job_id']}.json"
    jf.write_text("{not json", encoding="utf-8")

    s2 = ProjectStore(tmp_path / "projects")
    bad = s2.get_job(j["job_id"])
    assert bad is not None, "a corrupt job file must not vanish silently"
    assert bad["state"] == "FAILED" and bad["error"] == "job_file_corrupt"
    assert bad["project_id"] == "p1"


def test_cli_write_bytes_single_definition(tmp_path):
    import inspect

    from gridlock import cli

    src = inspect.getsource(cli)
    assert src.count("def _write_bytes(") == 1
    assert cli._write_bytes(str(tmp_path / "x.bin"), b"abc") is None
    # a directory path fails with OSError -> returned as text, never raised
    err = cli._write_bytes(str(tmp_path), b"abc")
    assert isinstance(err, str) and err


def test_sheet_frame_entry_warns_when_cache_save_fails(tmp_path, monkeypatch):
    import io

    from PIL import Image

    from gridlock.server import sheet as sheet_mod
    from gridlock.server import studio as studio_mod
    from gridlock.server.store import ProjectStore

    store = ProjectStore(tmp_path / "projects")
    store.create("p1")

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(studio_mod, "save_a1", boom)
    buf = io.BytesIO()
    Image.new("RGBA", (16, 16), (200, 40, 40, 255)).save(buf, format="PNG")
    out = sheet_mod.add_frames(store, "p1", [(buf.getvalue(), "f0.png", "image/png")])
    added = out["added"]
    assert added and added[0].get("warnings") == ["a1_cache_save_failed"]
