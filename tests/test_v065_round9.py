"""v0.6.5 round 9 — parts panel UI only.

Owner report (2026-12-24 18:15):
1. Switching the language to English left the hide/delete buttons in Korean —
   the row buttons were never re-rendered on a language switch.
2. Hide/Delete labels wrapped onto two lines — no nowrap on the row buttons.
3. No per-row delete button: one "delete selected" beside "merge selected",
   acting on the checked parts only.
4. With many parts the list scrolled inside itself and the bottom row (select
   all / merge / export) drifted out of reach — one scroll for the panel now,
   with the action bar pinned at the bottom of the panel.

Only the parts panel UI changed; the partition rules and delete behaviour stay
as round 8 left them (pixels join the longest-border neighbour, undoable, the
last remaining part cannot be deleted).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


def _dragon():
    from tests.test_step4_parts_split import dragon_grid

    idx, _ = dragon_grid()
    return idx


# --- delete_parts: several at once ------------------------------------------

def test_delete_parts_removes_several_and_keeps_the_partition():
    from gridlock import parts as P

    idx = _dragon()
    pm = P.propose_parts(idx, ["#000000", "#C8321E", "#1E50C8", "#F2C14D", "#3A7D44"])["part_map"].astype(np.int32)
    k = int(pm.max())
    out = P.delete_parts(pm, [2, 3, 4])
    P.check_partition(idx, out)
    assert int(out.max()) == k - 3
    assert (out[pm == 2] > 0).all() and (out[pm == 3] > 0).all() and (out[pm == 4] > 0).all()


def test_delete_parts_refuses_to_remove_every_part():
    from gridlock import parts as P

    idx = _dragon()
    pm = P.propose_parts(idx, ["#000000", "#C8321E", "#1E50C8", "#F2C14D", "#3A7D44"])["part_map"].astype(np.int32)
    k = int(pm.max())
    with pytest.raises(ValueError, match="E_CANT_DELETE_LAST"):
        P.delete_parts(pm, list(range(1, k + 1)))
    # all but one is fine
    out = P.delete_parts(pm, list(range(1, k)))
    P.check_partition(idx, out)
    assert int(out.max()) == 1


def test_delete_parts_rejects_bad_ids():
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    with pytest.raises(ValueError, match="E_BAD_PART_ID"):
        P.delete_parts(pm, [2])
    with pytest.raises(ValueError, match="E_BAD_PART_ID"):
        P.delete_parts(pm, [])


# --- the panel markup ---------------------------------------------------------

def test_panel_has_one_delete_selected_button_and_no_row_delete():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert 'id="parts-delete-selected"' in html
    assert 'data-i18n="parts.deleteSelected"' in html
    # the row only builds a checkbox, swatch, name, pixel count and hide button
    assert 'row.appendChild(cb); row.appendChild(sw); row.appendChild(nm); row.appendChild(px); row.appendChild(eye);' in js
    assert "partsDeletePart" not in js


def _load_dicts():
    import json
    import re

    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    return json.loads(m.group(1))


def test_four_languages_have_the_new_keys():
    d = _load_dicts()
    assert set(d) == {"en", "ko", "ja", "zh"}
    for lang in ("en", "ko", "ja", "zh"):
        for key in ("parts.deleteSelected", "parts.deleteSelectedTitle"):
            v = d[lang][key]
            assert isinstance(v, str) and v.strip() and v != key, (lang, key)
        assert "{n}" in d[lang]["toast.partsDeleted"], lang
    # every language says it differently — no untranslated copy-paste
    assert len({d[l]["parts.deleteSelected"] for l in d}) == 4


def test_all_dictionaries_share_the_same_keys():
    d = _load_dicts()
    keys = set(d["en"])
    for lang, table in d.items():
        assert set(table) == keys, lang


# --- headless: language switch, no wrap, scroll reach -------------------------

def _open(tmp_path):
    import socket
    import threading
    import time

    import uvicorn
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="warning", log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    return sec, port, srv


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_language_switch_relabels_parts_buttons(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import time

    from PIL import Image
    from playwright.sync_api import sync_playwright

    from tests.test_v065_round6 import _sprite

    src = tmp_path / "dragon.png"
    Image.fromarray(_sprite()).save(src)
    sec, port, srv = _open(tmp_path)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=str(CHROME),
                                    args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1280, "height": 620}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.4)
            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.click("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            pg.wait_for_timeout(400)

            # only the hide button on a row, never wrapping
            btns = pg.evaluate("Array.from(document.querySelectorAll('#parts-list .parts-row:first-child button')).map(b=>b.innerText)")
            assert btns == ["숨기기"], btns
            box = pg.evaluate("(() => { const b = document.querySelector('#parts-list .parts-row button');"
                              " const r = b.getBoundingClientRect(); const lh = parseFloat(getComputedStyle(b).lineHeight) || 14;"
                              " return {h: r.height, ws: getComputedStyle(b).whiteSpace}; })()")
            assert box["ws"] == "nowrap"
            assert box["h"] < 34, box

            for lang, hide, dele in (("en", "Hide", "Delete selected"), ("ja", "非表示", "選択を削除"),
                                     ("zh", "隐藏", "删除所选"), ("ko", "숨기기", "선택 삭제")):
                pg.select_option("#lang-select", lang)
                pg.wait_for_timeout(250)
                got = pg.evaluate("Array.from(document.querySelectorAll('#parts-list .parts-row:first-child button')).map(b=>b.innerText)")
                assert got == [hide], (lang, got)
                assert pg.evaluate("document.getElementById('parts-delete-selected').innerText") == dele
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_many_parts_keep_the_action_bar_in_reach(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import time

    from PIL import Image
    from playwright.sync_api import sync_playwright

    from tests.test_v065_round6 import _sprite

    src = tmp_path / "dragon.png"
    Image.fromarray(_sprite()).save(src)
    sec, port, srv = _open(tmp_path)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=str(CHROME),
                                    args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1280, "height": 620}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.4)
            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.fill("#parts-max", "40")
            pg.fill("#parts-target-parts", "16")
            pg.fill("#parts-min-px", "2")
            pg.click("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            pg.wait_for_timeout(400)
            n = pg.evaluate("window.__gl.parts.count")
            assert n >= 12, n

            # the list does not scroll on its own any more
            ls = pg.evaluate("(() => { const l = document.getElementById('parts-list');"
                             " return {sh: l.scrollHeight, ch: l.clientHeight, oy: getComputedStyle(l).overflowY}; })()")
            assert ls["sh"] <= ls["ch"] + 1, ls
            assert ls["oy"] == "visible", ls

            # the panel is the one scroller, and its bottom row is reachable
            pg.evaluate("document.querySelector('.panel.right').scrollTop = 99999")
            pg.wait_for_timeout(200)
            vis = pg.evaluate("(() => { const p = document.querySelector('.panel.right').getBoundingClientRect();"
                              " return ['parts-select-all', 'parts-merge', 'parts-delete-selected'].map(id => {"
                              "   const r = document.getElementById(id).getBoundingClientRect();"
                              "   return r.top >= p.top && r.bottom <= p.bottom + 1 && r.height > 0; }); })()")
            assert vis == [True, True, True], vis
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_delete_selected_removes_only_checked_parts(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import time

    from PIL import Image
    from playwright.sync_api import sync_playwright

    from tests.test_v065_round6 import _sprite

    src = tmp_path / "dragon.png"
    Image.fromarray(_sprite()).save(src)
    sec, port, srv = _open(tmp_path)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=str(CHROME),
                                    args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1280, "height": 620}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.4)
            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.click("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            pg.wait_for_timeout(400)
            n = pg.evaluate("window.__gl.parts.count")
            assert n >= 4
            assert pg.evaluate("document.getElementById('parts-delete-selected').disabled") is True

            # one checked part -> enabled, deletes only that one
            pg.click("#parts-list .parts-row:nth-child(2) input")
            pg.wait_for_function("!document.getElementById('parts-delete-selected').disabled", timeout=10000)
            pg.click("#parts-delete-selected")
            pg.wait_for_function(f"window.__gl.parts.count === {n - 1}", timeout=20000)

            # two checked -> two removed
            n2 = pg.evaluate("window.__gl.parts.count")
            pg.click("#parts-list .parts-row:nth-child(1) input")
            pg.click("#parts-list .parts-row:nth-child(2) input")
            pg.wait_for_function("!document.getElementById('parts-delete-selected').disabled", timeout=10000)
            pg.click("#parts-delete-selected")
            pg.wait_for_function(f"window.__gl.parts.count === {n2 - 2}", timeout=20000)

            # undo restores
            pg.click("#parts-undo")
            pg.wait_for_function(f"window.__gl.parts.count === {n2}", timeout=20000)

            # selecting every part disables delete (the last part must remain)
            pg.click("#parts-select-all")
            pg.wait_for_timeout(200)
            assert pg.evaluate("document.getElementById('parts-delete-selected').disabled") is True
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True
