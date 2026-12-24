"""v0.6.5 round 10 — part numbers are never reused.

Owner report (2026-12-24 18:43): after deleting a part and splitting again,
"Part 2" showed up twice and the exported .aseprite / Pixelorama layer names
were duplicated.

Cause: the auto name was built from the list length (``f"Part {len(nm)+1}"``),
so once a number was deleted the next new part took it again.  Now the stored
document keeps ``next_num`` — the next number to hand out — which only goes
back to 1 on a fresh proposal / reset.  Part ids in the map still stay
contiguous 1..K (partition invariant).
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def _dragon():
    from tests.test_step4_parts_split import dragon_grid

    idx, _ = dragon_grid()
    return idx


# --- the number book ---------------------------------------------------------

def test_fill_part_names_skips_numbers_already_used():
    from gridlock import parts as P

    nm, seq = P.fill_part_names(["Part 1", "Part 3", "Part 4"], 5, 9)
    assert nm == ["Part 1", "Part 3", "Part 4", "Part 9", "Part 10"]
    assert seq == 11
    assert len(nm) == len(set(nm))


def test_fill_part_names_never_goes_below_the_highest_name():
    from gridlock import parts as P

    # no book value: infer from the names themselves
    nm, seq = P.fill_part_names(["Part 1", "Part 2"], 4, None)
    assert nm == ["Part 1", "Part 2", "Part 3", "Part 4"] and seq == 5
    # a renamed part does not consume a number, a default one does
    assert P.next_part_num(["Part 1", "Hero"], None) == 2
    assert P.next_part_num(["Hero"], 7) == 7
    assert P.next_part_num([], None) == 1


def test_delete_then_split_gives_a_new_number_not_the_deleted_one():
    from gridlock import parts as P

    idx = _dragon()
    res = P.propose_parts(idx, ["#000000", "#C8321E", "#1E50C8", "#F2C14D", "#3A7D44"])
    pm = res["part_map"].astype(np.int32)
    names = [p["name"] for p in res["parts"]]
    k = int(pm.max())
    nxt = P.next_part_num(names, None)
    assert nxt == k + 1

    # delete part 2 -> names keep 1,3..K, the book stays at K+1
    out = P.delete_parts(pm, [2])
    keep = [i for i in range(1, k + 1) if i != 2]
    nn = [names[i - 1] for i in keep]
    assert "Part 2" not in nn
    seq = P.next_part_num(nn, nxt)
    assert seq == k + 1

    # split again -> the new part is K+1, not 2
    out2 = P.split_by_line(out, idx, [(40, 80), (50, 80)])
    k2 = int(out2.max())
    nm, seq2 = P.fill_part_names(nn, k2, seq)
    assert len(nm) == k2
    assert nm[-1] == f"Part {k + 1}", nm
    assert len(nm) == len(set(nm)), nm
    assert seq2 == k + 2


def test_sync_names_with_a_book_has_no_duplicates_after_many_edits():
    from gridlock import parts as P

    idx = _dragon()
    pm = P.propose_parts(idx, ["#000000", "#C8321E", "#1E50C8", "#F2C14D", "#3A7D44"])["part_map"].astype(np.int32)
    names = [f"Part {i}" for i in range(1, int(pm.max()) + 1)]
    seq = int(pm.max()) + 1
    for _ in range(4):
        k = int(pm.max())
        if k < 3:
            break
        pm = P.delete_parts(pm, [2])
        names = [names[i] for i in range(len(names)) if i != 1]
        k = int(pm.max())
        names, seq = P.fill_part_names(names, k, seq)
        assert len(names) == len(set(names)), names
        pm = P.split_by_line(pm, idx, [(40, 80), (50, 80)]) if k < 3 else pm
    assert len(names) == len(set(names)), names


# --- through the server: the number survives delete / split / undo -----------

def _client(tmp_path):
    from fastapi.testclient import TestClient
    from PIL import Image

    from gridlock.server.app import create_app
    from gridlock.server.security import Security
    from tests.test_v065_round6 import _sprite

    buf = io.BytesIO()
    Image.fromarray(_sprite()).save(buf, format="PNG")
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": "p"}, headers=ORIGIN)
    rev = c.post("/api/projects/p/image?x=1", content=buf.getvalue(),
                 headers={**ORIGIN, "content-type": "image/png"}).json()["revision"]
    state = {"rev": rev}

    def post(op, **body):
        r = c.post("/api/projects/p/frames/0/parts/edit",
                   json={"op": op, **body},
                   headers={**ORIGIN, "if-match": f'"{state["rev"]}"'})
        if r.status_code == 200:
            state["rev"] = r.json().get("revision", state["rev"])
        return r

    post.state = state
    return c, post


def test_api_delete_then_line_split_does_not_reuse_the_number(tmp_path):
    c, post = _client(tmp_path)
    assert post("init").status_code == 200
    r = post("line", points=[[42, 0], [42, 95]])
    assert r.status_code == 200, r.text
    j = r.json()
    assert [p["name"] for p in j["parts"]] == ["Part 1", "Part 2"]
    assert j["next_num"] == 3

    r = post("delete", part_id=2)
    assert r.status_code == 200, r.text
    j = r.json()
    assert [p["name"] for p in j["parts"]] == ["Part 1"]
    assert j["next_num"] == 3

    r = post("line", points=[[20, 0], [20, 95]])
    assert r.status_code == 200, r.text
    j = r.json()
    names = [p["name"] for p in j["parts"]]
    assert names == ["Part 1", "Part 3"], names
    assert len(names) == len(set(names))
    assert j["next_num"] == 4

    # and the exported .aseprite layer names are unique too
    ex = c.post("/api/projects/p/frames/0/parts/export?format=aseprite",
                headers={**ORIGIN, "if-match": f'"{post.state["rev"]}"'})
    assert ex.status_code == 200, ex.text
    from gridlock.aseprite_io import parse_aseprite
    layers = [l["name"] for l in parse_aseprite(ex.content)["layers"]]
    assert layers == names, layers
    assert len(layers) == len(set(layers))


def test_api_propose_and_reset_start_numbering_over_at_one(tmp_path):
    c, post = _client(tmp_path)
    assert post("init").status_code == 200
    assert post("line", points=[[42, 0], [42, 95]]).status_code == 200
    assert post("delete", part_id=2).status_code == 200
    assert post("line", points=[[20, 0], [20, 95]]).json()["next_num"] == 4

    # reset -> fresh proposal numbering from 1 again
    j = post("reset").json()
    names = [p["name"] for p in j["parts"]]
    assert names == [f"Part {i}" for i in range(1, len(names) + 1)]
    assert j["next_num"] == len(names) + 1
    assert len(names) == len(set(names))


def test_api_undo_restores_the_number_book(tmp_path):
    c, post = _client(tmp_path)
    post("init")
    post("line", points=[[42, 0], [42, 95]])          # Part 1, Part 2; next 3
    r = post("delete", part_id=2)                      # Part 1; next 3
    assert r.json()["next_num"] == 3
    r = post("line", points=[[20, 0], [20, 95]])       # Part 1, Part 3; next 4
    assert r.json()["next_num"] == 4
    r = post("undo")                                   # back to Part 1 only
    j = r.json()
    assert [p["name"] for p in j["parts"]] == ["Part 1"]
    # the book only moves forward: undo does not hand Part 2 out again
    assert j["next_num"] == 4
    r = post("line", points=[[20, 0], [20, 95]])
    names = [p["name"] for p in r.json()["parts"]]
    assert names == ["Part 1", "Part 4"], names
    assert len(names) == len(set(names))


def test_api_create_and_split_use_fresh_numbers(tmp_path):
    c, post = _client(tmp_path)
    post("init")
    post("line", points=[[42, 0], [42, 95]])
    post("delete", part_id=1)
    j = post("line", points=[[20, 0], [20, 95]]).json()
    names = [p["name"] for p in j["parts"]]
    assert len(names) == len(set(names)), names
    assert names == ["Part 2", "Part 3"], names
