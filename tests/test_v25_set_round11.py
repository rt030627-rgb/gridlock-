"""v2.5 speed pass — output-stability locks and error-code consistency.

1. ``kmeans_pp`` after the speed pass (chunked distance matrix, in-place
   arithmetic, stable argsort cluster update) must return the exact same
   centres and labels as before: the digest below was recorded from the
   pre-optimisation implementation and is locked here.
2. ``gridlock batch`` records the same ``error_code`` vocabulary as the
   single-file CLI for an unreadable image (``E_INPUT_FORMAT``) instead of
   a PIL exception class name.
"""

from __future__ import annotations

import hashlib

import numpy as np

from gridlock.batch import run_batch
from gridlock.palette import kmeans_pp


def test_kmeans_pp_digest_is_bit_stable():
    rng = np.random.default_rng(7)
    pts = rng.random((300, 3))
    ws = rng.random(300) + 0.05
    c, labels = kmeans_pp(pts, ws, 8, seed=42)
    digest = hashlib.sha256(c.tobytes() + labels.astype(np.int64).tobytes()).hexdigest()
    assert digest == "ff9deb4c297db69008571c55db8aa83317aaf06ba52d5dd2b442ef03ba9dae17"
    assert c.shape == (8, 3) and labels.shape == (300,)


def test_batch_bad_image_error_code_matches_cli(tmp_path):
    from PIL import Image

    src = tmp_path / "in"
    src.mkdir()
    (src / "bad.png").write_bytes(b"not an image at all")
    ok = np.zeros((16, 16, 4), dtype=np.uint8)
    ok[..., 3] = 255
    ok[4:12, 4:12, :3] = 180
    Image.fromarray(ok, "RGBA").save(src / "good.png")
    rep = run_batch(src, tmp_path / "out")
    bad = next(f for f in rep["files"] if f["rel_path"] == "bad.png")
    assert bad["status"] == "error"
    assert bad["error_code"] == "E_INPUT_FORMAT"
    assert bad["error_code"].startswith("E_")
    good = next(f for f in rep["files"] if f["rel_path"] == "good.png")
    assert good["status"] in ("ok", "ambiguous")
