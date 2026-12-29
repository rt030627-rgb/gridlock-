"""v2.5 round 12 — lazy candidates, candidate cache, alpha-input speed (2026-12-29).

1. Upload renders only the first successful candidate; the rest of the top-3
   list are "click to compute" placeholders (pending=True, no thumbnail).
2. Clicking a pending candidate (stage-a/preview with candidate_index) renders
   it once and stores its thumbnail; the same preview again is served from the
   per-candidate cache without re-running Stage A.
3. A candidate that hits the dense-grid budget is marked failed with its reason
   and can be retried (a later successful preview clears the failure).
4. Candidate card states are computed / click-to-compute / failed — the old
   "skipped" wording is gone and the 4-language keys stay in parity.
"""

from __future__ import annotations

import io
from pathlib import Path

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
    return c.post(f"/api/projects/{pid}/image", content=png,
                  headers={**h, "content-type": "image/png"})


# --- 1) upload renders only the first candidate -----------------------------

def test_upload_renders_only_first_candidate_rest_pending(tmp_path):
    src = _sprite(tmp_path / "s.png")
    c, h = _client(tmp_path)
    r = _upload(c, h, src.read_bytes())
    assert r.status_code == 200, r.text
    j = r.json()
    cands = j["candidates"]
    assert len(cands) >= 2
    assert cands[0]["thumb_b64"] and not cands[0].get("pending") and not cands[0].get("failed")
    assert j["params"]["candidate_index"] == 0
    for cand in cands[1:]:
        assert cand.get("pending") is True
        assert cand.get("thumb_b64") is None
        assert not cand.get("failed")
    # the placeholder still carries its grid numbers so the card can show them
    assert cands[1]["cols"] > 0 and cands[1]["rows"] > 0
    assert cands[1]["pitch_x"] > 0


# --- 2) click to compute + cache --------------------------------------------

def test_click_candidate_computes_once_then_serves_from_cache(tmp_path, monkeypatch):
    from gridlock.server import studio

    src = _sprite(tmp_path / "s.png")
    c, h = _client(tmp_path)
    calls = {"n": 0}
    real_run = studio.run_stage_a

    def counting(rgba, **kw):
        calls["n"] += 1
        return real_run(rgba, **kw)

    monkeypatch.setattr(studio, "run_stage_a", counting)

    r = _upload(c, h, src.read_bytes())
    assert r.status_code == 200, r.text
    j = r.json()
    assert calls["n"] == 1                      # only the first candidate ran
    assert len(j["candidates"]) >= 2

    p1 = c.post("/api/projects/p1/stage-a/preview", json={"candidate_index": 1}, headers=h)
    assert p1.status_code == 200, p1.text
    j1 = p1.json()
    assert calls["n"] == 2                      # clicked candidate computed once
    assert j1["size"] == [j["candidates"][1]["cols"], j["candidates"][1]["rows"]]
    c1 = j1["candidates"][1]
    assert c1.get("thumb_b64") and not c1.get("pending")

    # same candidate again → cache hit, Stage A not re-run
    p2 = c.post("/api/projects/p1/stage-a/preview", json={"candidate_index": 1}, headers=h)
    assert p2.status_code == 200
    assert calls["n"] == 2
    assert p2.json()["idx_b64"] == j1["idx_b64"]

    # the recommended candidate (rendered at upload) is cached too
    p0 = c.post("/api/projects/p1/stage-a/preview", json={"candidate_index": 0}, headers=h)
    assert p0.status_code == 200
    assert calls["n"] == 2

    # a changed param is a new render (not the cached one)
    p3 = c.post("/api/projects/p1/stage-a/preview",
                json={"candidate_index": 1, "palette_size": 8}, headers=h)
    assert p3.status_code == 200
    assert calls["n"] == 3


# --- 3) budget failure → failed + retry -------------------------------------

def test_candidate_budget_failure_marks_failed_and_can_retry(tmp_path, monkeypatch):
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import studio

    src = _sprite(tmp_path / "s.png")
    c, h = _client(tmp_path)
    r = _upload(c, h, src.read_bytes())
    assert r.status_code == 200, r.text
    assert r.json()["candidates"][1].get("pending") is True

    real_run = studio.run_stage_a
    state = {"fail": True}

    def flaky(rgba, **kw):
        if state["fail"]:
            raise BudgetExceeded("dense_grid_budget_exceeded", phase="a4",
                                 budget_s=20.0, elapsed_s=20.5,
                                 grid={"cols": 1, "rows": 1}, hint="pitch를 키워 보세요")
        return real_run(rgba, **kw)

    monkeypatch.setattr(studio, "run_stage_a", flaky)

    bad = c.post("/api/projects/p1/stage-a/preview", json={"candidate_index": 1}, headers=h)
    assert bad.status_code == 400
    body = bad.json()
    assert body["error_code"] == "E_DENSE_GRID_BUDGET"
    assert body.get("budget", {}).get("reason") == "dense_grid_budget_exceeded"

    st = c.get("/api/projects/p1/stage-a", headers=h).json()
    c1 = st["candidates"][1]
    assert c1.get("failed") is True
    assert c1.get("reason") == "dense_grid_budget"
    assert not c1.get("pending")
    assert c1.get("message")

    # retry succeeds → the failure is cleared and the thumbnail is stored
    state["fail"] = False
    ok = c.post("/api/projects/p1/stage-a/preview", json={"candidate_index": 1}, headers=h)
    assert ok.status_code == 200, ok.text
    c1 = ok.json()["candidates"][1]
    assert c1.get("thumb_b64") and not c1.get("failed") and not c1.get("pending")


# --- 4) card states + i18n ---------------------------------------------------

def test_candidate_card_states_and_no_skipped_wording():
    js = (ROOT / "gridlock/server/static/js/app.js").read_text(encoding="utf-8")
    i18n = (ROOT / "gridlock/server/static/js/i18n.js").read_text(encoding="utf-8")
    css = (ROOT / "gridlock/server/static/styles.css").read_text(encoding="utf-8")
    assert "cand.clickToCompute" in js
    assert "isPending" in js and "cand.pending" in css
    assert i18n.count('"cand.clickToCompute"') == 4
    assert i18n.count('"cand.retryHint"') == 4
    # v2.5 round 14: the failed card shows cand.failedShort (retryHint is no
    # longer a second line on the card)
    assert "건너뜀" not in i18n
    assert "thumbSkipped" not in i18n and "thumbSkipped" not in js
    # every pending/failed card is clickable (retry), no dead cards
    assert 'd.addEventListener("click"' in js and "selectCandidate(i)" in js
