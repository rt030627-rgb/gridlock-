"""v2.5 round 13 — dense candidates pre-judged by cell count (owner re-check 13).

1. A candidate denser than CANDIDATE_AUTO_MAX_CELLS (150,000 cells) is never
   attempted automatically: it stays pending with pending_reason="dense_grid".
2. The first screen renders the best-scoring candidate at or below the cap
   only; the remaining candidates are pending (pending_reason="click_to_compute").
   If no candidate is at or below the cap, the least dense one is attempted.
3. Clicking a pending candidate computes it (pending_reason cleared); a budget
   failure marks it failed with the reason.
4. Sheet frame candidates carry the same pending_reason rule.
5. Candidate card shows the dense pending reason (4-language key parity).
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0) -> Path:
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


def _client(tmp_path):
    from fastapi.testclient import TestClient

    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "p1"}, headers=h)
    return c, h


def _upload(c, h, png: bytes, pid: str = "p1"):
    return c.post(f"/api/projects/{pid}/image?force_snap=1", content=png,
                  headers={**h, "content-type": "image/png"})


# --- 1) dense pair is pre-judged: pending, never attempted ------------------

def test_dense_pair_is_pending_and_never_attempted(tmp_path, monkeypatch):
    from gridlock.server import studio

    src = _sprite(tmp_path / "s.png")
    c, h = _client(tmp_path)
    dense = {"score": 4.9, "pitch_x": 2.0, "pitch_y": 2.0, "phase_x": 0.0,
             "phase_y": 0.0, "cols": 672, "rows": 378}
    monkeypatch.setattr(studio, "recover_grid",
                        lambda rgba, fg, **kw: SimpleNamespace(
                            top_pairs=[dense], ambiguous=False, score_dp=4.9,
                            pitch_x=2.0, pitch_y=2.0, phase_x=0.0, phase_y=0.0,
                            cols=672, rows=378, warnings=[], candidates=[]))
    real_run = studio.run_stage_a
    cells_seen = []

    def fake_run(rgba, **kw):
        g = kw.get("grid_override") or {}
        cells_seen.append(int(g.get("cols", 0)) * int(g.get("rows", 0)))
        if int(g.get("cols", 0)) * int(g.get("rows", 0)) >= 65536:
            raise AssertionError("dense grid must never be run automatically")
        return real_run(rgba, **kw)

    monkeypatch.setattr(studio, "run_stage_a", fake_run)
    r = _upload(c, h, src.read_bytes())
    assert r.status_code == 200, r.text
    j = r.json()
    cands = j["candidates"]
    assert cands[0].get("pending") is True and cands[0].get("pending_reason") == "dense_grid"
    assert cands[0].get("thumb_b64") is None and not cands[0].get("failed")
    assert all(c_ <= 150_000 for c_ in cells_seen)
    # the rendered candidate is the best-scoring one at/below the 150,000 cap
    # (escalated pitch 3: 448x252 = 112,896 cells)
    sel = j["params"]["candidate_index"]
    assert sel != 0 and cands[sel].get("thumb_b64") and not cands[sel].get("pending")
    assert cands[sel]["cols"] * cands[sel]["rows"] <= 150_000
    assert cands[sel]["pitch_x"] == 3.0
    # every other candidate says why it is pending
    for i, cand in enumerate(cands):
        if i == sel:
            continue
        assert cand.get("pending") is True
        assert cand.get("pending_reason") in ("dense_grid", "click_to_compute")


def test_pending_click_computes_and_clears_reason(tmp_path):
    src = _sprite(tmp_path / "s.png")
    c, h = _client(tmp_path)
    r = _upload(c, h, src.read_bytes())
    assert r.status_code == 200, r.text
    j = r.json()
    sel = j["params"]["candidate_index"]
    pend = [i for i, cand in enumerate(j["candidates"]) if cand.get("pending")]
    assert pend, j["candidates"]
    i = pend[0]
    p = c.post("/api/projects/p1/stage-a/preview", json={"candidate_index": i}, headers=h)
    assert p.status_code == 200, p.text
    c1 = p.json()["candidates"][i]
    assert c1.get("thumb_b64") and not c1.get("pending")
    assert "pending_reason" not in c1
    assert sel >= 0


# --- 2) sheet frame candidates use the same rule ----------------------------

def test_sheet_frame_candidates_carry_pending_reason():
    from gridlock.server.sheet import build_frame_candidates

    res = SimpleNamespace(
        grid=SimpleNamespace(score_dp=1.0, pitch_x=2.0, pitch_y=2.0,
                             phase_x=0.0, phase_y=0.0, top_pairs=[
                                 {"score": 1.0, "pitch_x": 2.0, "pitch_y": 2.0,
                                  "phase_x": 0.0, "phase_y": 0.0, "cols": 672, "rows": 378},
                                 {"score": 0.9, "pitch_x": 4.0, "pitch_y": 4.0,
                                  "phase_x": 0.0, "phase_y": 0.0, "cols": 336, "rows": 189},
                             ]),
        idx=np.zeros((2, 2), dtype=np.uint8),
        palette=SimpleNamespace(rgb=[(0, 0, 0)]),
    )
    out = build_frame_candidates(np.zeros((4, 4, 4), dtype=np.uint8), res)
    assert out[0].get("thumb_b64") and not out[0].get("pending")
    assert out[1].get("pending") is True
    assert out[1].get("pending_reason") == "click_to_compute"
    # exactly at the cap (150,000) is eligible → click_to_compute
    res.grid.top_pairs = [res.grid.top_pairs[0],
                          {"score": 0.9, "pitch_x": 2.5, "pitch_y": 2.5,
                           "phase_x": 0.0, "phase_y": 0.0, "cols": 500, "rows": 300}]
    assert 500 * 300 == 150_000
    out3 = build_frame_candidates(np.zeros((4, 4, 4), dtype=np.uint8), res)
    assert out3[1].get("pending_reason") == "click_to_compute"
    # one cell over the cap → dense_grid reason
    res.grid.top_pairs = [res.grid.top_pairs[0],
                          {"score": 0.9, "pitch_x": 2.5, "pitch_y": 2.5,
                           "phase_x": 0.0, "phase_y": 0.0, "cols": 500, "rows": 301}]
    out2 = build_frame_candidates(np.zeros((4, 4, 4), dtype=np.uint8), res)
    assert out2[1].get("pending_reason") == "dense_grid"


# --- 3) card states + i18n --------------------------------------------------

def test_dense_pending_card_and_i18n_parity():
    js = (ROOT / "gridlock/server/static/js/app.js").read_text(encoding="utf-8")
    i18n = (ROOT / "gridlock/server/static/js/i18n.js").read_text(encoding="utf-8")
    assert "pending_reason" in js and "cand.densePending" in js
    assert i18n.count('"cand.densePending"') == 4
    keys = re.findall(r'"([a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)"\s*:', i18n)
    from collections import Counter

    counts = Counter(keys)
    assert all(v == 4 for v in counts.values()), [k for k, v in counts.items() if v != 4]
    assert len(counts) == 287  # v2.5 round 14: 285 + failedShort + failedDetail
    assert "건너뜀" not in i18n


# --- 4) 150,000 cell cap boundary + empty-eligible fallback ------------------

def test_auto_cap_boundary_and_least_dense_fallback():
    from gridlock.cancel import CANDIDATE_AUTO_MAX_CELLS

    assert CANDIDATE_AUTO_MAX_CELLS == 150_000
    from gridlock.server.studio import _candidate_plan

    # dragon-like plan: pitch 2 255,067 (>cap) · pitch 3 113,597 (<=cap) ·
    # pitch 4 64,030 (<=cap)
    pairs = [{"score": 4.99, "pitch_x": 2.0, "pitch_y": 2.0, "phase_x": 0.0,
              "phase_y": 0.0, "cols": 673, "rows": 379}]
    plan = _candidate_plan(pairs, 1344, 756)
    cells = [e["pair"]["cols"] * e["pair"]["rows"] for e in plan]
    assert cells[0] > 150_000
    assert cells[1] == 448 * 253 or cells[1] <= 150_000
    elig = [i for i, c in enumerate(cells) if c <= 150_000]
    assert elig and elig[0] == 1        # pitch 3 is the first eligible


def test_no_eligible_candidate_attempts_least_dense(tmp_path, monkeypatch):
    from gridlock.server import studio

    src = _sprite(tmp_path / "s.png")
    c, h = _client(tmp_path)
    # a plan where every entry is over the 150,000-cell auto cap (candidate_plan
    # normally escalates below it, so fake the plan directly)
    big = {"score": 9.0, "pitch_x": 1.0, "pitch_y": 1.0, "phase_x": 0.0,
           "phase_y": 0.0, "cols": 400, "rows": 400}      # 160,000 cells
    bigger = {"score": 8.0, "pitch_x": 0.8, "pitch_y": 0.8, "phase_x": 0.0,
              "phase_y": 0.0, "cols": 500, "rows": 400}   # 200,000 cells
    monkeypatch.setattr(studio, "recover_grid",
                        lambda rgba, fg, **kw: SimpleNamespace(
                            top_pairs=[bigger, big], ambiguous=False, score_dp=9.0,
                            pitch_x=1.0, pitch_y=1.0, phase_x=0.0, phase_y=0.0,
                            cols=400, rows=400, warnings=[], candidates=[]))
    monkeypatch.setattr(studio, "_candidate_plan",
                        lambda pairs, w, h: [{"pair": bigger, "escalated": False},
                                             {"pair": big, "escalated": False}])
    real_run = studio.run_stage_a
    tried = []

    def fake_run(rgba, **kw):
        g = kw.get("grid_override") or {}
        tried.append(int(g.get("cols", 0)) * int(g.get("rows", 0)))
        return real_run(rgba, **kw)

    monkeypatch.setattr(studio, "run_stage_a", fake_run)
    r = _upload(c, h, src.read_bytes())
    assert r.status_code == 200, r.text
    j = r.json()
    assert tried == [160000], "the least dense entry is the one attempted"
    sel = j["params"]["candidate_index"]
    assert sel == 1 and j["candidates"][sel].get("thumb_b64")
    assert j["candidates"][0].get("pending_reason") == "dense_grid"
