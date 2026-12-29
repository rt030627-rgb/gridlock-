"""v2.5 round 14 — candidate failure card text stays within two lines.

The owner's dragon run: clicking the pitch 2 candidate hit the 20 s dense
budget and the failure card filled the candidate list with the long guidance.
Round 14 keeps the card to a short line ("시간 상한 초과 · 다시 누르면 재시도")
and moves the full guidance (raise pitch / lower Pixelize) to the tooltip
(title) and the click toast.  No candidate-computation logic changes.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "gridlock/server/static/js/app.js"
I18N = ROOT / "gridlock/server/static/js/i18n.js"


def _i18n_blocks() -> dict[str, dict[str, str]]:
    """Parse the four language blocks of i18n.js into {lang: {key: value}}."""
    text = I18N.read_text(encoding="utf-8")
    blocks: dict[str, dict[str, str]] = {}
    for lang, body in re.findall(r'^\s{2}"(\w+)":\s*\{(.*?)^\s{2}\},?\s*$', text, flags=re.S | re.M):
        blocks[lang] = dict(re.findall(r'"([^"]+)":\s*"((?:[^"\\]|\\.)*)"', body))
    return blocks


def test_failed_card_uses_short_line_and_moves_detail_to_tooltip_toast():
    js = APP.read_text(encoding="utf-8")
    # the failed branch shows only the short text — no long message, no 2nd line
    start = js.index("if (c.failed) {", js.index("function renderCandidates"))
    branch = js[start:start + 700]
    assert 't("cand.failedShort")' in branch
    assert 't("cand.failedDetail")' in branch
    assert "c.budget" in branch and "code" in branch   # code only in the tooltip
    assert "c.message" not in branch
    assert "cand.retryHint" not in branch
    # clicking a failed card shows the detail as a toast before retrying
    click = js.index("d.addEventListener(\"click\"", js.index("function renderCandidates"))
    block = js[click:click + 260]
    assert 'toast(t("cand.failedDetail")' in block
    assert "selectCandidate(i)" in block


def test_failed_texts_exist_in_four_languages_and_keep_the_guidance():
    blocks = _i18n_blocks()
    assert set(blocks) >= {"en", "ko", "ja", "zh"}
    for lang in ("en", "ko", "ja", "zh"):
        short = blocks[lang]["cand.failedShort"]
        detail = blocks[lang]["cand.failedDetail"]
        # short line stays a single short sentence (2-line card at 11px sidebar)
        assert len(short) <= 40, (lang, short)
        # detail keeps the real guidance: pitch and Pixelize, plus the numbers
        assert "pitch" in detail.lower() and "Pixelize" in detail
        assert "65,536" in detail and "255" in detail and "20" in detail


def test_i18n_key_count_and_parity_after_round14():
    text = I18N.read_text(encoding="utf-8")
    keys = re.findall(r'"([a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)"\s*:', text)
    counts = Counter(keys)
    assert all(v == 4 for v in counts.values()), [k for k, v in counts.items() if v != 4]
    assert len(counts) == 297  # 285 + failedShort + failedDetail
    blocks = _i18n_blocks()
    assert set(blocks["en"]) == set(blocks["ko"]) == set(blocks["ja"]) == set(blocks["zh"])


def test_dense_pending_text_is_one_short_line():
    blocks = _i18n_blocks()
    for lang in ("en", "ko", "ja", "zh"):
        t = blocks[lang]["cand.densePending"]
        assert "\n" not in t and len(t) <= 34, (lang, t)


def test_candidate_logic_untouched_by_round14():
    """Round 14 is text only: the auto cap and pending reasons stay as in 13b."""
    from gridlock.cancel import CANDIDATE_AUTO_MAX_CELLS

    assert CANDIDATE_AUTO_MAX_CELLS == 150_000
    studio = (ROOT / "gridlock/server/studio.py").read_text(encoding="utf-8")
    assert '"pending_reason": "dense_grid" if dense else "click_to_compute"' in studio


def test_internal_error_code_is_never_card_text():
    """dense_grid_budget_exceeded must not show on the card — tooltip only."""
    js = APP.read_text(encoding="utf-8")
    start = js.index("if (c.failed) {", js.index("function renderCandidates"))
    branch = js[start:start + 700]
    # the visible text is the i18n short line, not c.message / c.reason
    assert "why.textContent = t(\"cand.failedShort\")" in branch
    assert "why.textContent = c.message" not in branch
    assert "why.textContent = c.reason" not in branch
    # the code goes into d.title (tooltip)
    assert "d.title = t(\"cand.failedDetail\")" in branch
    blocks = _i18n_blocks()
    for lang in ("en", "ko", "ja", "zh"):
        assert "dense_grid_budget" not in blocks[lang]["cand.failedShort"]
        assert "dense_grid_budget" not in blocks[lang]["cand.failedDetail"]
