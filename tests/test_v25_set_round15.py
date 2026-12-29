"""v2.5 round 15 — UI wording cleanup + i18n audit.

- Face texture slots: the native file input text (browser language) is replaced
  by a custom button + localized "No file" placeholder; setLang re-renders them.
- Always-visible explanatory paragraphs are one line; the full text stays in the
  tooltip (data-i18n-title → title) and a click shows it as a toast.
- No computation logic changes.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "gridlock/server/static/js/app.js"
I18N = ROOT / "gridlock/server/static/js/i18n.js"
HTML = ROOT / "gridlock/server/static/index.html"
CSS = ROOT / "gridlock/server/static/styles.css"


def _blocks() -> dict[str, dict[str, str]]:
    text = I18N.read_text(encoding="utf-8")
    out: dict[str, dict[str, str]] = {}
    for lang, body in re.findall(r'^\s{2}"(\w+)":\s*\{(.*?)^\s{2}\},?\s*$', text, flags=re.S | re.M):
        out[lang] = dict(re.findall(r'"([^"]+)":\s*"((?:[^"\\]|\\.)*)"', body))
    return out


def test_face_slots_use_custom_localized_button_not_native_input():
    js = APP.read_text(encoding="utf-8")
    start = js.index("function renderFaceSlots")
    body = js[start:start + 2600]
    assert 'inp.hidden = true' in body
    assert 't("view3d.faceChoose")' in body
    assert 't("view3d.faceNone")' in body
    assert 'pick.addEventListener("click", function () { inp.click(); })' in body
    # the input keeps its id so upload / tests still work
    assert '"view3d-m-face-" : "view3d-face-") + f' in body
    # language switch re-renders the slots
    sl = js.index("function setLang")
    assert "renderFaceSlots();" in js[sl:sl + 1200]
    css = CSS.read_text(encoding="utf-8")
    assert ".face-slot input[type=file] { display: none; }" in css


def test_face_slot_texts_exist_in_four_languages():
    b = _blocks()
    for lang in ("en", "ko", "ja", "zh"):
        assert b[lang].get("view3d.faceChoose")
        assert b[lang].get("view3d.faceNone")
    assert b["en"]["view3d.faceChoose"] == "Choose file"
    assert b["ko"]["view3d.faceChoose"] == "파일 선택"
    assert b["ko"]["view3d.faceNone"] == "선택 없음"


def test_visible_hints_are_one_line_with_detail_tooltip():
    html = HTML.read_text(encoding="utf-8")
    b = _blocks()
    for key in ("view3d.hint", "view3d.facesHint", "parts.hint", "parts.empty",
                "parts.selectHint", "palette.hint", "cand.hint"):
        short = key + "Short"
        assert f'data-i18n="{short}" data-i18n-title="{key}"' in html, key
        for lang in ("en", "ko", "ja", "zh"):
            assert short in b[lang], (lang, short)
            # the one-line text is clearly shorter than the detail text
            assert len(b[lang][short]) < len(b[lang][key]), (lang, key)
            assert len(b[lang][short]) <= 46, (lang, short, b[lang][short])
    # detail stays reachable: title tooltip + click toast
    js = APP.read_text(encoding="utf-8")
    assert 'el.classList.contains("hint") && !el.dataset.helpBound' in js
    assert 'toast(el.title, false, {sticky: true})' in js


def test_atlas_hint_short_text_with_full_tooltip():
    js = APP.read_text(encoding="utf-8")
    start = js.index("function renderAtlasHint")
    body = js[start:start + 900]
    assert 't("atlas.hintShort")' in body
    assert 'hint.title = perFrame' in body
    b = _blocks()
    for lang in ("en", "ko", "ja", "zh"):
        assert len(b[lang]["atlas.hintShort"]) < len(b[lang]["atlas.hint"])


def test_i18n_keys_297_with_parity():
    text = I18N.read_text(encoding="utf-8")
    keys = re.findall(r'"([a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)"\s*:', text)
    c = Counter(keys)
    assert all(v == 4 for v in c.values()), [k for k, v in c.items() if v != 4]
    assert len(c) == 297  # 287 + 10 (faceChoose, faceNone, 8 hintShort)
    blocks = _blocks()
    assert set(blocks["en"]) == set(blocks["ko"]) == set(blocks["ja"]) == set(blocks["zh"])
