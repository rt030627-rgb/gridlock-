"""GridLock 3.0 Step 1 — animation input (spec §1, §8).

GIF fixtures are written by a tiny hand-rolled GIF89a writer in this file so the
tests control disposal, the frame rectangle, transparency, local colour tables,
interlacing and the delay exactly.  (Pillow's GIF writer only sets one global
disposal value, which cannot exercise disposal 3 / per-frame disposal.)
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gridlock.anim_input import (
    AnimError,
    MAX_ANIM_FRAMES_HARD,
    detect_input_kind,
    load_anim_set,
    load_folder,
    load_sheet,
)


# ---------------------------------------------------------------------------
# minimal GIF89a writer (literal-only LZW with periodic clear codes)
# ---------------------------------------------------------------------------

class _Bits:
    def __init__(self) -> None:
        self.buf = bytearray()
        self.cur = 0
        self.n = 0

    def write(self, code: int, nbits: int) -> None:
        for i in range(nbits):
            self.cur |= ((code >> i) & 1) << self.n
            self.n += 1
            if self.n == 8:
                self.buf.append(self.cur)
                self.cur = 0
                self.n = 0

    def flush(self) -> bytes:
        if self.n:
            self.buf.append(self.cur)
            self.cur = 0
            self.n = 0
        return bytes(self.buf)


def _lzw_literals(idx: bytes) -> bytes:
    """Literal-only LZW stream with clear codes every 200 symbols."""
    clear, eoi, size = 256, 257, 9
    b = _Bits()
    b.write(clear, size)
    n = 0
    for v in idx:
        b.write(v, size)
        n += 1
        if n >= 200:
            b.write(clear, size)
            n = 0
    b.write(eoi, size)
    return b.flush()


def _subblocks(data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 255):
        chunk = data[i : i + 255]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


def _gct(colors: list[tuple[int, int, int]]) -> bytes:
    table = bytearray()
    for c in colors:
        table += bytes(c)
    table += b"\x00" * (768 - len(table))
    return bytes(table)


def write_gif(
    path: Path,
    width: int,
    height: int,
    frames: list[dict],
    colors: list[tuple[int, int, int]] | None = None,
    loop: int | None = 0,
) -> None:
    """frames: list of dicts with keys
    idx (2D uint8 array), left, top, disposal, delay_cs, transparent (idx|None),
    interlace (bool), local_colors (list | None)."""
    base = colors or [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
    out = bytearray(b"GIF89a")
    out += struct.pack("<HHBBB", width, height, 0xF7, 0, 0)  # GCT flag + 256 entries
    out += _gct(base)
    if loop is not None:
        out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01" + struct.pack("<H", loop) + b"\x00"
    for fr in frames:
        idx = np.asarray(fr["idx"], dtype=np.uint8)
        fh, fw = idx.shape
        disposal = int(fr.get("disposal", 0))
        trans = fr.get("transparent")
        packed = (disposal << 2) | (1 if trans is not None else 0)
        out += b"\x21\xF9\x04" + bytes([packed]) + struct.pack("<H", int(fr.get("delay_cs", 10)))
        out += bytes([int(trans) if trans is not None else 0, 0])
        ipacked = 0x40 if fr.get("interlace") else 0x00
        lc = fr.get("local_colors")
        if lc is not None:
            ipacked |= 0x80 | 7
        out += b"\x2C" + struct.pack("<HHHHB", int(fr.get("left", 0)), int(fr.get("top", 0)), fw, fh, ipacked)
        if lc is not None:
            out += _gct(lc)
        data = idx
        if fr.get("interlace"):
            rows = []
            for start, step in ((0, 8), (4, 8), (2, 4), (1, 2)):
                for y in range(start, fh, step):
                    rows.append(idx[y])
            data = np.stack(rows).astype(np.uint8)
        out += bytes([8]) + _subblocks(_lzw_literals(data.tobytes()))
    out += b"\x3B"
    path.write_bytes(bytes(out))


# colours used in the fixtures: 0 red, 1 green, 2 blue, 3 white
RED, GREEN, BLUE, WHITE = 0, 1, 2, 3


def _full(v: int, h: int = 4, w: int = 4) -> np.ndarray:
    return np.full((h, w), v, dtype=np.uint8)


def test_gif_disposal_1_keeps_previous_frame(tmp_path: Path):
    p = tmp_path / "keep.gif"
    f0 = {"idx": _full(RED), "disposal": 1}
    f1 = {"idx": np.array([[GREEN, GREEN], [GREEN, GREEN]], dtype=np.uint8), "left": 1, "top": 1,
          "disposal": 1, "transparent": None}
    write_gif(p, 4, 4, [f0, f1])
    aset = load_anim_set(p)
    assert aset.source_kind == "gif"
    assert aset.count == 2 and (aset.width, aset.height) == (4, 4)
    a1 = aset.frames[1].rgba
    assert tuple(a1[1, 1]) == (0, 255, 0, 255)      # green patch
    assert tuple(a1[0, 0]) == (255, 0, 0, 255)      # red kept around it


def test_gif_disposal_2_clears_the_frame_rectangle(tmp_path: Path):
    p = tmp_path / "clear.gif"
    f0 = {"idx": _full(RED), "disposal": 1}
    f1 = {"idx": np.array([[GREEN, GREEN], [GREEN, GREEN]], dtype=np.uint8), "left": 1, "top": 1,
          "disposal": 2, "transparent": None}
    f2 = {"idx": np.array([[BLUE, BLUE], [BLUE, BLUE]], dtype=np.uint8), "left": 0, "top": 0,
          "disposal": 1, "transparent": None}
    write_gif(p, 4, 4, [f0, f1, f2])
    aset = load_anim_set(p)
    a2 = aset.frames[2].rgba
    # disposal 2 cleared the 2x2 rect (1,1)-(2,2); frame 2 then draws blue at (0,0)-(1,1)
    assert a2[2, 2, 3] == 0
    assert a2[1, 1, 3] == 255 and tuple(a2[1, 1]) == (0, 0, 255, 255)
    assert tuple(a2[0, 0]) == (0, 0, 255, 255)
    # outside the cleared rect, red is still there
    assert tuple(a2[3, 3]) == (255, 0, 0, 255)


def test_gif_disposal_3_restores_the_previous_canvas(tmp_path: Path):
    p = tmp_path / "restore.gif"
    f0 = {"idx": _full(RED), "disposal": 1}
    f1 = {"idx": _full(GREEN, 2, 2), "left": 1, "top": 1, "disposal": 3, "transparent": None}
    f2 = {"idx": _full(BLUE, 1, 1), "left": 0, "top": 0, "disposal": 1, "transparent": None}
    write_gif(p, 4, 4, [f0, f1, f2])
    aset = load_anim_set(p)
    a2 = aset.frames[2].rgba
    # frame 1 (green 2x2) was undone by disposal 3 → frame 2 has red where green was
    assert tuple(a2[1, 1]) == (255, 0, 0, 255)
    assert tuple(a2[0, 0]) == (0, 0, 255, 255)
    assert aset.disposal_methods == [1, 3, 1]


def test_gif_transparent_index_does_not_cover_previous_frame(tmp_path: Path):
    p = tmp_path / "trans.gif"
    f0 = {"idx": _full(RED), "disposal": 1}
    # 2x2 patch: top-left green, the rest transparent (index 0)
    patch = np.array([[GREEN, 0], [0, 0]], dtype=np.uint8)
    f1 = {"idx": patch, "left": 1, "top": 1, "disposal": 1, "transparent": 0}
    write_gif(p, 4, 4, [f0, f1])
    aset = load_anim_set(p)
    a1 = aset.frames[1].rgba
    assert tuple(a1[1, 1]) == (0, 255, 0, 255)   # green
    assert tuple(a1[1, 2]) == (255, 0, 0, 255)   # transparent index → previous red kept
    assert tuple(a1[2, 2]) == (255, 0, 0, 255)


def test_gif_frame_rectangle_offset_and_size(tmp_path: Path):
    p = tmp_path / "offset.gif"
    f0 = {"idx": _full(RED, 8, 8), "disposal": 1}
    f1 = {"idx": _full(GREEN, 2, 3), "left": 5, "top": 4, "disposal": 1}
    write_gif(p, 8, 8, [f0, f1])
    aset = load_anim_set(p)
    a1 = aset.frames[1].rgba
    assert tuple(a1[4, 5]) == (0, 255, 0, 255)
    assert tuple(a1[5, 7]) == (0, 255, 0, 255)
    assert tuple(a1[4, 4]) == (255, 0, 0, 255)   # left of the patch
    assert tuple(a1[3, 5]) == (255, 0, 0, 255)   # above the patch


def test_gif_interlaced_frame_decodes_to_the_same_pixels(tmp_path: Path):
    p = tmp_path / "interlace.gif"
    idx = np.array([[0, 1, 2, 3], [1, 2, 3, 0], [2, 3, 0, 1], [3, 0, 1, 2],
                    [0, 0, 1, 1], [1, 1, 2, 2], [2, 2, 3, 3], [3, 3, 0, 0]], dtype=np.uint8)
    write_gif(p, 4, 8, [{"idx": idx, "disposal": 1, "interlace": True}])
    aset = load_anim_set(p)
    got = aset.frames[0].rgba[..., 0]  # red channel differs per palette index
    pal = np.array([(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)], dtype=np.uint8)
    assert np.array_equal(got, pal[idx][..., 0])


def test_gif_local_colour_table(tmp_path: Path):
    p = tmp_path / "local.gif"
    f0 = {"idx": _full(0), "disposal": 1}
    lc = [(10, 20, 30), (40, 50, 60), (70, 80, 90), (1, 2, 3)]
    f1 = {"idx": _full(1, 2, 2), "left": 0, "top": 0, "disposal": 1, "local_colors": lc}
    write_gif(p, 4, 4, [f0, f1], colors=[(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)])
    aset = load_anim_set(p)
    assert tuple(aset.frames[1].rgba[0, 0]) == (40, 50, 60, 255)
    assert tuple(aset.frames[1].rgba[3, 3]) == (255, 0, 0, 255)


def test_gif_delay_and_loop_are_read(tmp_path: Path):
    p = tmp_path / "delay.gif"
    write_gif(p, 4, 4, [
        {"idx": _full(RED), "disposal": 1, "delay_cs": 5},
        {"idx": _full(GREEN), "disposal": 1, "delay_cs": 0},
    ], loop=3)
    aset = load_anim_set(p)
    assert aset.durations_ms == [50, 100]   # 0 → default 100 ms
    assert aset.loop == 3


def test_gif_bad_data_raises_decode_error(tmp_path: Path):
    p = tmp_path / "bad.gif"
    p.write_bytes(b"GIF89a" + b"\x00" * 20)
    with pytest.raises(AnimError) as e:
        load_anim_set(p)
    assert e.value.code == "E_ANIM_DECODE"


def test_gif_truncated_file_raises_decode_error(tmp_path: Path):
    p = tmp_path / "trunc.gif"
    write_gif(p, 4, 4, [{"idx": _full(RED), "disposal": 1}])
    data = p.read_bytes()
    p.write_bytes(data[: len(data) // 2])
    with pytest.raises(AnimError) as e:
        load_anim_set(p)
    assert e.value.code in ("E_ANIM_DECODE", "E_ANIM_NO_FRAMES")


# ---------------------------------------------------------------------------
# folder / sheet / guards
# ---------------------------------------------------------------------------

def _save_rgba(path: Path, arr: np.ndarray) -> None:
    Image.fromarray(arr, mode="RGBA").save(path)


def test_folder_natural_sort(tmp_path: Path):
    for name, col in (("frame_10.png", 10), ("frame_2.png", 2), ("frame_1.png", 1)):
        arr = np.zeros((4, 4, 4), dtype=np.uint8)
        arr[..., 0] = col
        arr[..., 3] = 255
        _save_rgba(tmp_path / name, arr)
    aset = load_anim_set(tmp_path)
    assert aset.source_kind == "folder"
    assert aset.count == 3
    assert [int(f.rgba[0, 0, 0]) for f in aset.frames] == [1, 2, 10]


def test_folder_size_mismatch_error(tmp_path: Path):
    _save_rgba(tmp_path / "a.png", np.zeros((4, 4, 4), dtype=np.uint8))
    _save_rgba(tmp_path / "b.png", np.zeros((5, 4, 4), dtype=np.uint8))
    with pytest.raises(AnimError) as e:
        load_anim_set(tmp_path)
    assert e.value.code == "E_ANIM_FRAME_SIZE_MISMATCH"
    assert e.value.details["frame_index"] == 1


def test_folder_empty_error(tmp_path: Path):
    with pytest.raises(AnimError) as e:
        load_folder(tmp_path)
    assert e.value.code == "E_ANIM_NO_FRAMES"


def _make_sheet(tmp_path: Path) -> Path:
    sheet = np.zeros((8, 8, 4), dtype=np.uint8)
    sheet[0:4, 0:4, 0] = 1
    sheet[0:4, 4:8, 0] = 2
    sheet[4:8, 0:4, 0] = 3
    sheet[4:8, 4:8, 0] = 4
    sheet[..., 3] = 255
    p = tmp_path / "sheet.png"
    Image.fromarray(sheet, mode="RGBA").save(p)
    return p


def test_sheet_json_frames(tmp_path: Path):
    p = _make_sheet(tmp_path)
    js = {"frames": [
        {"filename": "f0", "frame": {"x": 0, "y": 0, "w": 4, "h": 4}, "duration": 80},
        {"filename": "f1", "frame": {"x": 4, "y": 0, "w": 4, "h": 4}, "duration": 120},
        {"filename": "f2", "frame": {"x": 0, "y": 4, "w": 4, "h": 4}},
    ]}
    jp = tmp_path / "sheet.json"
    jp.write_text(json.dumps(js), encoding="utf-8")
    aset = load_anim_set(p, input_kind="sheet", sheet_json=jp)
    assert aset.count == 3
    assert [int(f.rgba[0, 0, 0]) for f in aset.frames] == [1, 2, 3]
    assert aset.durations_ms == [80, 120, 100]


def test_sheet_grid_and_cell(tmp_path: Path):
    p = _make_sheet(tmp_path)
    aset = load_sheet(p, grid="2x2", cell="4x4")
    assert [int(f[0, 0, 0]) for f in aset["frames"]] == [1, 2, 3, 4]


def test_sheet_without_meta_is_an_error(tmp_path: Path):
    p = _make_sheet(tmp_path)
    with pytest.raises(AnimError) as e:
        load_sheet(p)
    assert e.value.code == "E_ANIM_SHEET_META"


def test_sheet_grid_that_does_not_fit(tmp_path: Path):
    p = _make_sheet(tmp_path)
    with pytest.raises(AnimError) as e:
        load_sheet(p, grid="3x3", cell="4x4")
    assert e.value.code == "E_ANIM_SHEET_META"


def test_too_many_frames_error(tmp_path: Path):
    p = tmp_path / "many.gif"
    frames = [{"idx": _full(RED, 2, 2), "disposal": 1} for _ in range(5)]
    write_gif(p, 2, 2, frames)
    with pytest.raises(AnimError) as e:
        load_anim_set(p, max_frames=3)
    assert e.value.code == "E_ANIM_TOO_MANY_FRAMES"
    assert e.value.details["frames"] == 5 and e.value.details["limit"] == 3
    # default limit 64 passes
    assert load_anim_set(p).count == 5


def test_max_frames_is_capped_at_the_hard_limit(tmp_path: Path):
    from gridlock.anim_input import MAX_ANIM_FRAMES_DEFAULT
    p = tmp_path / "few.gif"
    write_gif(p, 2, 2, [{"idx": _full(RED, 2, 2), "disposal": 1}])
    assert load_anim_set(p, max_frames=10_000).count == 1
    assert MAX_ANIM_FRAMES_HARD >= MAX_ANIM_FRAMES_DEFAULT


def test_detect_input_kind_and_video_rejected(tmp_path: Path):
    p = tmp_path / "clip.mp4"
    p.write_bytes(b"not really")
    assert detect_input_kind(tmp_path) == "folder"
    with pytest.raises(AnimError) as e:
        detect_input_kind(p)
    assert e.value.code == "E_ANIM_DECODE"


def test_animated_webp_and_apng_if_pillow_can_write_them(tmp_path: Path):
    # WebP animation (Pillow needs libwebp for save)
    frames = []
    for c in ((255, 0, 0), (0, 255, 0)):
        arr = np.zeros((4, 4, 4), dtype=np.uint8)
        arr[..., 0] = c[0]; arr[..., 1] = c[1]; arr[..., 3] = 255
        frames.append(Image.fromarray(arr, mode="RGBA"))
    wp = tmp_path / "anim.webp"
    try:
        frames[0].save(wp, save_all=True, append_images=frames[1:], duration=60, loop=0)
        aset = load_anim_set(wp)
        assert aset.count == 2 and aset.source_kind == "webp"
        assert aset.durations_ms == [60, 60]
    except (OSError, ValueError):
        pytest.skip("Pillow here cannot write animated WebP")
    ap = tmp_path / "anim.png"
    try:
        frames[0].save(ap, save_all=True, append_images=frames[1:], duration=70, loop=0)
        aset2 = load_anim_set(ap)
        assert aset2.count == 2
    except (OSError, ValueError):
        pytest.skip("Pillow here cannot write APNG")
