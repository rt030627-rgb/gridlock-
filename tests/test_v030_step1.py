"""v0.3.0 Step 1 tests: manual grid override (--pitch / --grid), phase-only path,
studio manual form, ambiguous banner."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.cli import _parse_grid, _parse_pitch, main as cli_main  # noqa: E402
from gridlock.grid_recover import (  # noqa: E402
    MAX_MANUAL_CELLS, GridResult, recover_grid, recover_grid_manual,
)
from gridlock.pipeline import run_stage_a  # noqa: E402
from gridlock.preprocess import InputError, step_a0  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def _make_rgba(cols=8, rows=6, k=4):
    """2-colour pixel grid upscaled by nearest k."""
    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    return arr


# --- recover_grid_manual ----------------------------------------------------

def test_manual_grid_matches_truth_phase_and_size():
    rgba = _make_rgba(8, 6, 4)
    a0 = step_a0(rgba)
    g = recover_grid_manual(rgba, a0.fg, cols=8, rows=6)
    assert g.cols == 8 and g.rows == 6
    assert g.pitch_x == pytest.approx(32 / 8) and g.pitch_y == pytest.approx(24 / 6)
    assert -4 <= g.phase_x <= 4 and -4 <= g.phase_y <= 4
    assert g.ambiguous is False
    assert "manual_grid" in g.warnings
    assert len(g.top_pairs) == 1


def test_manual_pitch_matches_grid_equivalent():
    rgba = _make_rgba(8, 6, 4)
    a0 = step_a0(rgba)
    g1 = recover_grid_manual(rgba, a0.fg, cols=8, rows=6)
    g2 = recover_grid_manual(rgba, a0.fg, pitch_x=4.0, pitch_y=4.0)
    assert (g1.pitch_x, g1.pitch_y, g1.phase_x, g1.phase_y) == \
        pytest.approx((g2.pitch_x, g2.pitch_y, g2.phase_x, g2.phase_y))
    assert g2.cols == 8 and g2.rows == 6


def test_manual_grid_override_invalid_values_raise():
    rgba = _make_rgba(4, 4, 4)
    a0 = step_a0(rgba)
    for kw in ({"pitch_x": 0.5, "pitch_y": 4.0}, {"pitch_x": 4.0, "pitch_y": 0.2},
               {"cols": 0, "rows": 4}, {"cols": 4, "rows": MAX_MANUAL_CELLS + 1}):
        with pytest.raises(InputError) as ei:
            recover_grid_manual(rgba, a0.fg, **kw)
        assert ei.value.code == "E_BAD_GRID_OVERRIDE"


def test_run_stage_a_manual_grid_skips_a1_and_reports_warning():
    rgba = _make_rgba(8, 6, 4)
    res = run_stage_a(rgba, manual_grid=(8, 6))
    assert res.idx.shape == (6, 8)
    assert "manual_grid" in res.report.warnings
    # the auto path stays unchanged (same call without the override picks its own grid)
    res_auto = run_stage_a(rgba)
    assert res_auto.idx.shape == (6, 8)


def test_cli_parsers():
    assert _parse_pitch("4") == (4.0, 4.0)
    assert _parse_pitch("4,6") == (4.0, 6.0)
    assert _parse_pitch("4x6") == (4.0, 6.0)
    assert _parse_grid("8x6") == (8, 6)
    assert _parse_grid("8×6") == (8, 6)
    with pytest.raises(ValueError):
        _parse_pitch("a,b")
    with pytest.raises(ValueError):
        _parse_grid("8x")


def test_cli_snap_manual_grid_and_pitch(tmp_path):
    from PIL import Image

    src = tmp_path / "in.png"
    Image.fromarray(_make_rgba(8, 6, 4)).save(src)

    out = tmp_path / "out.png"
    rep = tmp_path / "rep.json"
    rc = cli_main(["snap", str(src), "-o", str(out), "--report", str(rep), "--grid", "8x6"])
    assert rc == 0
    assert out.exists()
    import json
    r = json.loads(rep.read_text(encoding="utf-8"))
    assert r["grid_chosen"]["cols"] == 8 and r["grid_chosen"]["rows"] == 6
    assert "manual_grid" in r["warnings"]

    out2 = tmp_path / "out2.png"
    rc2 = cli_main(["snap", str(src), "-o", str(out2), "--pitch", "4,4"])
    assert rc2 == 0 and out2.exists()


def test_cli_snap_bad_override_and_exclusive(tmp_path, capsys):
    from PIL import Image

    src = tmp_path / "in.png"
    Image.fromarray(_make_rgba(8, 6, 4)).save(src)
    rc = cli_main(["snap", str(src), "-o", str(tmp_path / "x.png"), "--pitch", "0.5"])
    assert rc == 2
    assert "E_BAD_GRID_OVERRIDE" in capsys.readouterr().err

    rc_both = cli_main(["snap", str(src), "--pitch", "4", "--grid", "8x6"])
    assert rc_both == 2  # argparse mutual-exclusion -> EXIT_INPUT


# --- studio -----------------------------------------------------------------

def _client(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, ROOT / "gridlock" / "server" / "static")
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    return c


def _upload(c, pid):
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(_make_rgba(8, 6, 4)).save(buf, format="PNG")
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    r = c.post(f"/api/projects/{pid}/image", content=buf.getvalue(),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    return r.json()


def test_studio_manual_grid_preview_and_auto_return(tmp_path):
    c = _client(tmp_path)
    up = _upload(c, "mg")
    # ambiguous flag: exact expected value is the auto decision (may be True or False)
    assert isinstance(up["ambiguous"], bool)

    r = c.post("/api/projects/mg/stage-a/preview",
               json={"manual": {"kind": "grid", "cols": 8, "rows": 6}}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["size"] == [8, 6]
    assert j["ambiguous"] is False
    assert j["manual"] == {"kind": "grid", "cols": 8, "rows": 6}
    assert "manual_grid" in j["warnings"]

    # pitch variant
    r = c.post("/api/projects/mg/stage-a/preview",
               json={"manual_pitch": [4.0, 4.0]}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    j2 = r.json()
    assert j2["size"] == [8, 6] and j2["manual"]["kind"] == "pitch"

    # auto return: manual cleared, ambiguous comes back to the state value
    r = c.post("/api/projects/mg/stage-a/preview", json={"manual": None}, headers=ORIGIN)
    assert r.status_code == 200
    j3 = r.json()
    assert j3["manual"] is None
    assert j3["ambiguous"] == up["ambiguous"]

    # persisted through GET /stage-a
    r = c.get("/api/projects/mg/stage-a")
    assert r.status_code == 200
    assert "manual" in r.json()


def test_studio_manual_grid_bad_override_is_400_with_code(tmp_path):
    c = _client(tmp_path)
    _upload(c, "mgb")
    r = c.post("/api/projects/mgb/stage-a/preview",
               json={"manual": {"kind": "grid", "cols": 0, "rows": 6}}, headers=ORIGIN)
    assert r.status_code == 400
    assert r.json()["error_code"] == "E_BAD_GRID_OVERRIDE"
    r = c.post("/api/projects/mgb/stage-a/preview",
               json={"manual": {"kind": "pitch", "pitch_x": 0.5, "pitch_y": 4}}, headers=ORIGIN)
    assert r.status_code == 400
    assert r.json()["error_code"] == "E_BAD_GRID_OVERRIDE"


def test_pair_gap_ambiguity_helper():
    from gridlock.server.studio import _pair_gap_ambiguous

    assert _pair_gap_ambiguous([]) is False
    assert _pair_gap_ambiguous([{"score": 1.0}]) is False
    assert _pair_gap_ambiguous([{"score": 1.0}, {"score": 0.99}]) is True
    assert _pair_gap_ambiguous([{"score": 1.0}, {"score": 0.9}]) is False


def test_studio_static_has_manual_form_and_banner():
    html = (ROOT / "gridlock" / "server" / "static" / "index.html").read_text(encoding="utf-8")
    for needle in ('id="manual-kind"', 'id="manual-apply"', 'id="manual-auto"',
                   'id="ambiguous-banner"', 'id="ambiguous-dismiss"'):
        assert needle in html, needle
    js = (ROOT / "gridlock" / "server" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "updateBanner" in js and "manual" in js
