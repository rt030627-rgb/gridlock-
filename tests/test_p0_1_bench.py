"""P0.1 benchmark generator tests: 30+ originals, 16 corruptions, strict split."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.bench.generator import (  # noqa: E402
    CORRUPTIONS,
    SIZES,
    TYPES,
    build_originals,
    corrupt,
    original_to_array,
)


def test_originals_count_and_coverage():
    origs = build_originals()
    assert len(origs) >= 30
    assert set(SIZES) == set({o.logical_w for o in origs})
    assert set(TYPES) == set({o.kind for o in origs})


def test_split_strict():
    origs = build_originals()
    cal = [o for o in origs if o.split == "calibration"]
    ev = [o for o in origs if o.split == "evaluation"]
    assert cal and ev
    assert set(o.name for o in cal).isdisjoint(o.name for o in ev)
    # identical names never cross the split
    assert len({o.name for o in origs}) == len(origs)


def test_reproducible():
    a = build_originals()
    b = build_originals()
    assert [(o.name, o.index_grid) for o in a] == [(o.name, o.index_grid) for o in b]


def test_16_corruptions_present():
    assert len(CORRUPTIONS) == 16
    assert len(set(CORRUPTIONS)) == 16


def test_every_corruption_runs():
    o = build_originals()[0]  # character 16
    for cat in CORRUPTIONS:
        im, meta = corrupt(o, cat, k=4, seed=11)
        assert im.size[0] > 0 and im.size[1] > 0
        assert meta["category"] == cat


def test_original_array_shape():
    o = build_originals()[0]
    arr = original_to_array(o)
    assert arr.shape == (o.logical_h, o.logical_w, 4)
    assert arr.dtype.name == "uint8"
    # transparent pixels exist for characters
    assert (arr[:, :, 3] == 0).any()
