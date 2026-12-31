"""GridLock 3.0 — background handling keep|remove|auto and the explicit --pitch
ambiguity fix (owner real-machine re-check 2026-12-31).

Real-machine report that this file locks down:

* ``--pitch 4 --pitch-lock`` still failed with ``E_AMBIGUOUS_GRID`` (exit 3) on a
  GIF with a background, although the pitch was given by the user: the ambiguity
  gate also fired on the ``bg_needs_hitl`` warning, and the message asked again
  for the option the user had already passed.
* ``--background keep|remove|auto`` with one background model from the reference
  frame, per-frame numbers and an honest fallback when the model is unsure.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gridlock import mcp_tools
from gridlock.anim_bg import BG_MODES, build_bg_model
from gridlock.anim_input import AnimError, AnimFrame, AnimSet
from gridlock.anim_set import run_anim_set
from gridlock.cli import main

BG = (10, 8, 18)
GOLD = (230, 180, 60)


# ----------------------------------------------------------------------------
# fixtures
# ----------------------------------------------------------------------------

def _set(frames: list[np.ndarray]) -> AnimSet:
    h, w = frames[0].shape[0], frames[0].shape[1]
    return AnimSet(
        frames=[AnimFrame(index=i, rgba=f, duration_ms=100) for i, f in enumerate(frames)],
        source_kind="folder", width=w, height=h, durations_ms=[100] * len(frames),
    )


def _solid_bg(offset: int = 0, size: int = 64, pitch: int = 8) -> np.ndarray:
    """Opaque flat background with one bright 2x2-cell block (moves with ``offset``)."""
    img = np.zeros((size, size, 4), np.uint8)
    img[..., :3] = BG
    img[..., 3] = 255
    y0 = 2 * pitch
    x0 = pitch + offset * pitch
    img[y0:y0 + 2 * pitch, x0:x0 + 2 * pitch, :3] = GOLD
    return img


def _glow(size: int = 64) -> np.ndarray:
    """Background glow that reaches the border → A0 says needs_hitl."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    r = np.hypot(yy - size / 2, xx - size / 2)
    g = np.clip(1.0 - r / (size * 0.62), 0.0, 1.0) ** 1.5
    img = np.zeros((size, size, 4), np.uint8)
    img[..., 3] = 255
    img[..., :3] = np.clip(np.array(BG)[None, None, :] + g[..., None] * 150.0, 0, 255).astype(np.uint8)
    img[r < 6, :3] = (240, 200, 120)
    return img


def _ring(size: int = 64) -> np.ndarray:
    """Ring effect: the background shows through the middle (an enclosed hole)."""
    img = np.zeros((size, size, 4), np.uint8)
    img[..., :3] = BG
    img[..., 3] = 255
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    r = np.hypot(yy - size / 2, xx - size / 2)
    img[(r > size * 0.30) & (r < size * 0.42), :3] = (220, 90, 240)
    return img


def _dark_skill(size: int = 64) -> np.ndarray:
    """A dark subject touching the border (dark background + dark skill)."""
    img = np.zeros((size, size, 4), np.uint8)
    img[..., :3] = BG
    img[..., 3] = 255
    img[size // 4: size * 3 // 4, 0: size // 2, :3] = (30, 15, 40)
    img[8:24, 40:56, :3] = GOLD
    return img


def _halo(size: int = 64) -> np.ndarray:
    """Bright core with a short glow halo (blend between the core and the background)."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    r = np.hypot(yy - size / 2, xx - size / 2)
    bg = np.array(BG, dtype=np.float64)
    core = np.array([240, 200, 120], dtype=np.float64)
    g = np.clip(1.0 - (r - size * 0.15) / (size * 0.12), 0.0, 1.0) ** 1.5
    img = np.zeros((size, size, 4), np.uint8)
    img[..., 3] = 255
    img[..., :3] = np.clip(bg[None, None, :] + g[..., None] * (core - bg)[None, None, :],
                           0, 255).astype(np.uint8)
    img[r < size * 0.15, :3] = core.astype(np.uint8)
    return img


def _vignette(size: int = 64) -> np.ndarray:
    """Smooth gradient backdrop (vignette) with a bright core: solid fails, field fits."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    v = 1.0 - np.hypot((yy - size / 2) / (size / 2), (xx - size / 2) / (size / 2)) * 0.9
    col = (12 + 26 * v)[..., None] * np.array([1.0, 0.9, 1.3])[None, None, :]
    img = np.zeros((size, size, 4), np.uint8)
    img[..., :3] = np.clip(col, 0, 255).astype(np.uint8)
    img[..., 3] = 255
    r = np.hypot(yy - size / 2, xx - size / 2)
    img[r < size * 0.19, :3] = (230, 120, 240)
    return img


def _flash(i: int, size: int = 64) -> np.ndarray:
    """Frame 0 is a full-frame pink flash; later frames are the dark backdrop + an orb."""
    img = np.zeros((size, size, 4), np.uint8)
    img[..., 3] = 255
    img[..., :3] = BG
    if i == 0:
        img[..., :3] = (230, 120, 200)
    else:
        yy, xx = np.mgrid[0:size, 0:size]
        cx = 8 + i * 6
        img[np.hypot(yy - 32, xx - cx) < 8, :3] = (240, 150, 220)
    return img


def _border_block(i: int, size: int = 64) -> np.ndarray:
    """A gold bar covers the top border on frame 0, then slides away (moving subject)."""
    img = np.zeros((size, size, 4), np.uint8)
    img[..., 3] = 255
    img[..., :3] = BG
    y = 0 if i == 0 else 10 + i * 4
    img[y:y + 8, :, :3] = GOLD
    return img


def _noise(seed: int = 0, size: int = 64) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.zeros((size, size, 4), np.uint8)
    img[..., :3] = rng.integers(0, 255, (size, size, 3), dtype=np.uint8)
    img[..., 3] = 255
    return img


# ----------------------------------------------------------------------------
# 1) explicit --pitch skips the ambiguity gate (real-machine bug)
# ----------------------------------------------------------------------------

def test_explicit_pitch_skips_the_ambiguity_gate():
    anim = _set([_glow(), _glow()])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim)
    assert e.value.code == "E_AMBIGUOUS_GRID"
    assert e.value.details["cause"] == "background"

    res = run_anim_set(anim, pitch=(8.0, 8.0))
    assert res.pitch_source == "manual"
    assert res.pitch == (8.0, 8.0)
    assert len(res.frames) == 2


def test_explicit_pitch_with_pitch_lock_also_skips_the_gate():
    anim = _set([_glow(), _glow()])
    res = run_anim_set(anim, pitch=(8.0, 8.0), phase_per_frame=True)
    assert res.phase_per_frame is True
    assert res.pitch == (8.0, 8.0)


def test_ambiguity_message_does_not_ask_for_options_already_given():
    anim = _set([_glow(), _glow()])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim, ref_frame=0)
    msg = e.value.message
    assert "--pitch K" in msg
    assert "--ref-frame" not in msg           # already given
    assert "--background" in msg              # the new way out of a bg_needs_hitl stop


def test_grid_ambiguity_message_offers_only_pitch_when_ref_frame_is_given(monkeypatch):
    import gridlock.anim_set as mod
    from types import SimpleNamespace

    grid = SimpleNamespace(pitch_x=8.0, pitch_y=8.0, phase_x=0.0, phase_y=0.0, cols=8, rows=8,
                           ambiguous=True, candidates=[{"pitch_x": 8.0}],
                           top_pairs=[{"pitch_x": 8.0}], warnings=[])
    fake = SimpleNamespace(grid=grid, report=SimpleNamespace(warnings=[]),
                           idx=np.zeros((8, 8), dtype=np.uint8))
    monkeypatch.setattr(mod, "run_stage_a", lambda *a, **k: fake)
    anim = _set([_solid_bg(0), _solid_bg(1)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim, ref_frame=0)
    assert e.value.code == "E_AMBIGUOUS_GRID"
    assert e.value.details["cause"] == "grid"
    assert "--pitch K" in e.value.message and "--ref-frame" not in e.value.message


# ----------------------------------------------------------------------------
# 2) --background keep / remove / auto
# ----------------------------------------------------------------------------

def test_background_keep_leaves_the_background_opaque():
    anim = _set([_solid_bg(0), _solid_bg(1)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="keep")
    assert res.background["requested"] == "keep"
    assert res.background["chosen"] == "keep"
    for f in res.frames:
        assert f.result.a0.bg_mode == "keep"
        assert f.result.a0.fg.all()
        assert int((f.result.idx == 0).sum()) == 0     # nothing made transparent


def test_background_remove_cuts_a_solid_background_and_reports_per_frame_numbers():
    anim = _set([_solid_bg(0), _solid_bg(1)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["requested"] == "remove" and bg["chosen"] == "remove"
    assert bg["model"] == "solid" and bg["fallback"] is False
    assert len(bg["frames"]) == 2
    f0 = bg["frames"][0]
    for key in ("frame", "removed_px", "removed_ratio", "fg_px", "fg_ratio",
                "holes_removed", "hole_px", "leftover_bg_px", "leftover_bg_blobs",
                "edge_px", "edge_residue_px", "edge_residue_ratio", "glow_px"):
        assert key in f0
    assert f0["removed_ratio"] > 0.7
    assert "summary" in bg
    assert bg["summary"]["frames"] == 2
    # the background became transparent cells in the output grid
    assert int((res.frames[0].result.idx == 0).sum()) > 0
    assert int((res.frames[0].result.idx > 0).sum()) > 0


def test_background_remove_uses_one_model_for_every_frame():
    anim = _set([_solid_bg(0), _solid_bg(1), _solid_bg(2)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    # identical background model applied to every frame → the removed share only
    # moves with the effect, never by a frame-specific re-detection
    ratios = [f["removed_ratio"] for f in res.background["frames"]]
    assert max(ratios) - min(ratios) < 0.05
    assert res.background["source"] == "ref_frame"


def test_background_remove_treats_the_enclosed_hole_as_background():
    anim = _set([_ring(), _ring()])
    res = run_anim_set(anim, background="remove")
    bg = res.background
    assert bg["chosen"] == "remove"
    f0 = bg["frames"][0]
    assert f0["holes_removed"] >= 1
    assert f0["hole_px"] > 20


def test_background_remove_keeps_a_dark_skill_that_touches_the_border():
    anim = _set([_dark_skill(), _dark_skill()])
    res = run_anim_set(anim, background="remove")
    assert res.background["chosen"] == "remove"
    idx = res.frames[0].result.idx
    # the dark block occupies the left half of the middle rows → its cells stay opaque
    mid = idx[idx.shape[0] // 2, : idx.shape[1] // 3]
    assert (mid > 0).any()


def test_background_remove_blends_the_glow_fringe_into_partial_alpha():
    anim = _set([_halo(), _halo()])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    assert res.background["chosen"] == "remove"
    assert res.background["summary"]["glow_px"] > 0
    a = res.frames[0].result.a0.rgba[..., 3]
    assert int(((a > 0) & (a < 255)).sum()) > 0


def test_background_remove_uses_a_smooth_field_when_the_backdrop_is_a_gradient():
    anim = _set([_vignette(), _vignette()])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "remove" and bg["model"] == "gradient"
    assert bg["fallback"] is False
    assert bg["frames"][0]["removed_ratio"] > 0.7


def test_motion_fit_uses_the_backdrop_when_the_reference_frame_is_a_flash():
    # frame 0 is all effect: a single-frame fit picks the flash colour and flips
    # background and subject (owner re-check: Shadow slash kept the floor and erased
    # the skill).  The temporal median is the backdrop.
    anim = _set([_flash(i) for i in range(6)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "remove" and bg["model"] == "solid"
    assert bg["color"] == "#0A0812"                    # the backdrop, not the flash
    assert bg["motion"]["moving_ratio"] > 0.5
    assert bg["summary"]["subject_kept_ratio_min"] >= 0.9


def test_background_model_ignores_a_subject_that_covers_the_border_in_one_frame():
    anim = _set([_border_block(i) for i in range(4)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "remove" and bg["color"] == "#0A0812"
    assert bg["summary"]["subject_kept_ratio_min"] >= 0.9
    assert bg["frames"][0]["subject_px"] > 0


def test_background_remove_rejects_a_model_that_matches_the_moving_subject(monkeypatch):
    from gridlock import anim_bg
    from gridlock.anim_bg import BgModel
    from gridlock.color_arr import rgb8_to_oklab_arr

    lab = rgb8_to_oklab_arr(np.array([[GOLD]], dtype=np.uint8))[0, 0]
    bad = BgModel(kind="solid", color_lab=(float(lab[0]), float(lab[1]), float(lab[2])),
                  color_rgb=GOLD, tau=0.03, tau_soft=0.06, noise=0.0,
                  border_support=1.0, confidence=1.0, reason="test: the subject colour")
    monkeypatch.setattr(anim_bg, "build_bg_models", lambda *a, **k: [bad])
    anim = _set([_solid_bg(0), _solid_bg(1), _solid_bg(2)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert "static backdrop" in bg["fallback_reason"]
    assert any(w.startswith("background_remove_uncertain") for w in res.warnings)
    assert int((res.frames[0].result.idx == 0).sum()) == 0     # nothing half-removed


def test_background_remove_rejects_a_dark_skill_that_falls_inside_tau():
    # Dark noisy backdrop -> tau ~0.06; a dark purple skill (OKLab ΔE 0.04 from the
    # backdrop) sits inside tau, so the colour-based subject test cannot see it.
    # Motion alone must catch that the cut ate the subject (owner re-check 3:
    # Necromancy kept the stone floor and erased the skill).
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 9.0, (64, 64, 1))
    yy, xx = np.mgrid[0:64, 0:64]

    def frame(i: int) -> np.ndarray:
        img = np.zeros((64, 64, 3))
        img[:] = BG
        img = img + noise
        img[16:48, 6:28] = (92, 86, 80)                       # stone floor patch
        r = 12 + 3 * np.sin(2 * np.pi * i / 8)
        img[np.hypot(yy - 32, xx - 46) < r] = (22, 14, 30)    # dark purple skill
        return np.dstack([np.clip(img, 0, 255).astype(np.uint8),
                          np.full((64, 64), 255, np.uint8)])

    anim = _set([frame(i) for i in range(8)])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert "moving subject" in bg["fallback_reason"]
    assert bg["moving_kept_ratio"] < 0.5
    assert int((res.frames[0].result.idx == 0).sum()) == 0     # nothing half-removed


def test_background_remove_falls_back_to_keep_when_the_model_is_unsure():
    anim = _set([_noise(0), _noise(1)])
    res = run_anim_set(anim, background="remove")
    bg = res.background
    assert bg["model"] == "uncertain"
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert bg.get("fallback_reason")
    assert any(w.startswith("background_remove_uncertain") for w in res.warnings)
    # nothing half-removed: the background was left alone
    assert int((res.frames[0].result.idx == 0).sum()) == 0


def test_background_remove_falls_back_when_the_cut_runs_through_a_gradient():
    anim = _set([_glow(), _glow()])
    res = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["fallback"] is True and bg["chosen"] == "keep"
    assert "gradient" in bg["fallback_reason"]
    assert any(w.startswith("background_remove_uncertain") for w in res.warnings)


def test_background_auto_reports_what_a0_chose():
    solid = run_anim_set(_set([_solid_bg(0)]), pitch=(8.0, 8.0))
    assert solid.background["requested"] == "auto" and solid.background["source"] == "a0"
    assert solid.background["chosen"] == "remove"
    assert solid.background["ref_bg_mode"] == "solid"
    assert any(w.startswith("background: auto removed") for w in solid.warnings)

    glow = run_anim_set(_set([_glow()]), pitch=(8.0, 8.0))
    assert glow.background["chosen"] == "keep"
    assert glow.background["ref_bg_mode"] == "needs_hitl"
    assert any(w.startswith("background: auto kept") for w in glow.warnings)


def test_background_mode_is_validated():
    anim = _set([_solid_bg(0)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim, background="bogus")
    assert e.value.code == "E_ANIM_BG_MODE"
    assert set(BG_MODES) == {"auto", "keep", "remove"}


def test_build_bg_model_returns_alpha_when_frames_carry_transparency():
    img = _solid_bg(0).copy()
    img[..., 3] = 0
    img[16:32, 16:32] = (GOLD[0], GOLD[1], GOLD[2], 255)
    m = build_bg_model(img)
    assert m.kind == "alpha"


# ----------------------------------------------------------------------------
# 3) CLI + MCP surface
# ----------------------------------------------------------------------------

def _run(argv: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = main(argv)
    payload = {}
    for line in reversed(buf.getvalue().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            payload = json.loads(line)
            break
    return rc, payload


def _folder(tmp_path: Path, n: int = 2) -> Path:
    d = tmp_path / "frames"
    d.mkdir()
    for i in range(n):
        Image.fromarray(_solid_bg(offset=i), mode="RGBA").save(d / f"frame_{i}.png")
    return d


def test_cli_animate_background_remove_reports_the_background_object(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(folder), "-o", str(out), "--json",
                        "--pitch", "8", "--background", "remove"])
    assert rc == 0, payload
    bg = payload["background"]
    assert bg["requested"] == "remove" and bg["chosen"] == "remove"
    assert bg["model"] == "solid" and len(bg["frames"]) == 2
    assert (out / "sheet.zip").exists()


def test_cli_animate_default_background_is_auto(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(folder), "-o", str(out), "--json", "--pitch", "8"])
    assert rc == 0, payload
    assert payload["background"]["requested"] == "auto"
    assert payload["background"]["chosen"] == "remove"


def test_cli_animate_background_keep_keeps_the_background(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(folder), "-o", str(out), "--json",
                        "--pitch", "8", "--background", "keep"])
    assert rc == 0, payload
    assert payload["background"]["chosen"] == "keep"


def test_cli_animate_background_fallback_is_visible_to_a_person_and_in_the_exit_code(tmp_path):
    # Owner re-check 3: --background remove fell back to keep and only the JSON said
    # so.  A person looking at the preview must be told, and the exit code must not
    # read as a plain success.
    d = tmp_path / "glow"
    d.mkdir()
    for i in range(2):
        Image.fromarray(_glow(), mode="RGBA").save(d / f"frame_{i}.png")
    out = tmp_path / "out"
    err = io.StringIO()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = main(["animate", str(d), "-o", str(out), "--json", "--pitch", "8",
                   "--background", "remove"])
    payload = json.loads([l for l in buf.getvalue().splitlines() if l.startswith("{")][-1])
    assert payload["background"]["fallback"] is True
    assert payload["background_fallback"] is True
    assert payload["outcome"] == "background_fallback"
    assert rc == 4                                   # EXIT_GATE: the gate refused
    assert "fell back to keep" in err.getvalue()
    assert "STILL in the output" in err.getvalue()

    # a successful remove stays a plain success
    folder = _folder(tmp_path)
    rc2, payload2 = _run(["animate", str(folder), "-o", str(tmp_path / "out2"), "--json",
                          "--pitch", "8", "--background", "remove"])
    assert rc2 == 0 and payload2["background_fallback"] is False
    assert payload2["outcome"] == "ok"


def test_mcp_animate_passes_the_background_option(tmp_path):
    folder = _folder(tmp_path)
    out = tmp_path / "out"
    payload = mcp_tools.animate(str(folder), str(out), pitch="8", background="keep")
    assert payload["background"]["requested"] == "keep"
    assert payload["background"]["chosen"] == "keep"


# ----------------------------------------------------------------------------
# 4) --background-edge soft (owner request 2026-12-31 17:44)
# ----------------------------------------------------------------------------

def _growing_glow(n: int = 6, size: int = 64) -> list[np.ndarray]:
    """A soft glow that grows on a dark backdrop — the Necromancy shape.

    Hard cut: the rim is a gradient -> the edge_soft gate falls back to keep.
    Soft edge: the rim band fades to partial alpha -> remove.
    """
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    r = np.hypot(yy - size / 2, xx - size / 2)
    back = np.array([25, 38, 40], np.float64)
    core = np.array([120, 70, 150], np.float64)
    out: list[np.ndarray] = []
    for i in range(n):
        radius = size * 0.35 + size * 0.25 * i / (n - 1)
        t = np.clip(1.0 - r / radius, 0.0, 1.0) ** 1.5
        rgb = np.clip(back + t[..., None] * (core - back), 0, 255).astype(np.uint8)
        out.append(np.dstack([rgb, np.full((size, size), 255, np.uint8)]))
    return out


def test_background_edge_soft_removes_a_growing_glow_that_hard_refuses():
    anim = _set(_growing_glow())
    hard = run_anim_set(anim, pitch=(8.0, 8.0), background="remove")
    assert hard.background["chosen"] == "keep" and hard.background["fallback"] is True
    assert "gradient" in hard.background["fallback_reason"]
    assert hard.background["edge_mode"] == "hard"

    soft = run_anim_set(anim, pitch=(8.0, 8.0), background="remove",
                        background_edge="soft")
    bg = soft.background
    assert bg["edge_mode"] == "soft"
    assert bg["chosen"] == "remove" and bg["fallback"] is False
    f0 = bg["frames"][0]
    assert f0["edge_soft_ratio"] == 0.0          # the rim is faded, not a hard cut
    assert f0["fade_px"] > 0
    assert 0.0 < f0["fade_fg_ratio"] < 0.5       # a rim, not the body
    assert bg["summary"]["subject_kept_ratio_min"] >= 0.5
    assert bg["moving_kept_ratio"] >= 0.5
    a = soft.frames[0].result.a0.rgba[:, :, 3]
    assert ((a > 0) & (a < 255)).any()           # partial alpha really exists
    assert (a == 255).any()                      # and the core is still solid


def test_background_edge_soft_still_keeps_a_dark_skill_inside_tau():
    # the dark-skill fixture from the moving_kept gate: the skill colour sits
    # inside tau, so no rim fade can save it — the gate must still refuse.
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 9.0, (64, 64, 1))
    yy, xx = np.mgrid[0:64, 0:64]

    def frame(i: int) -> np.ndarray:
        img = np.zeros((64, 64, 3))
        img[:] = BG
        img = img + noise
        img[16:48, 6:28] = (92, 86, 80)
        r = 12 + 3 * np.sin(2 * np.pi * i / 8)
        img[np.hypot(yy - 32, xx - 46) < r] = (22, 14, 30)
        return np.dstack([np.clip(img, 0, 255).astype(np.uint8),
                          np.full((64, 64), 255, np.uint8)])

    res = run_anim_set(_set([frame(i) for i in range(8)]), pitch=(8.0, 8.0),
                       background="remove", background_edge="soft")
    bg = res.background
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert bg["moving_kept_ratio"] < 0.5


def test_background_edge_soft_rejects_when_the_whole_foreground_fades():
    # A block whose colour sits inside tau_soft (d 0.046, tau 0.03) is the whole
    # foreground: fading it would dissolve the subject, so it must be refused.
    def frame(i: int) -> np.ndarray:
        img = np.zeros((64, 64, 4), np.uint8)
        img[..., :3] = (10, 8, 18)
        img[..., 3] = 255
        x = 16 + i * 4
        img[24:40, x:x + 16, :3] = (22, 16, 30)
        return img

    res = run_anim_set(_set([frame(i) for i in range(4)]), pitch=(8.0, 8.0),
                       background="remove", background_edge="soft")
    bg = res.background
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert "soft edge faded most of the foreground" in bg["fallback_reason"]


def test_background_edge_mode_is_validated():
    anim = _set([_solid_bg(0)])
    with pytest.raises(AnimError) as e:
        run_anim_set(anim, background="remove", background_edge="bogus")
    assert e.value.code == "E_ANIM_BG_EDGE"


def test_cli_animate_background_edge_soft(tmp_path):
    d = tmp_path / "glow"
    d.mkdir()
    for i, f in enumerate(_growing_glow()):
        Image.fromarray(f, mode="RGBA").save(d / f"frame_{i}.png")
    out = tmp_path / "out"
    rc, payload = _run(["animate", str(d), "-o", str(out), "--json", "--pitch", "8",
                        "--background", "remove", "--background-edge", "soft"])
    assert rc == 0, payload
    assert payload["background"]["edge_mode"] == "soft"
    assert payload["background"]["chosen"] == "remove"

    rc2, payload2 = _run(["animate", str(d), "-o", str(tmp_path / "out2"), "--json",
                          "--pitch", "8", "--background", "remove"])
    assert payload2["background"]["edge_mode"] == "hard"
    assert rc2 == 4 and payload2["background_fallback"] is True


def _stone_glow(i: int) -> np.ndarray:
    img = np.zeros((128, 128, 3))
    img[:] = (25, 38, 40)                          # dark teal backdrop
    img[16:112, 8:44] = (90, 85, 80)               # static stone floor (opaque fg)
    cx = 74 + 12 * np.sin(2 * np.pi * i / 8)
    cy = 64 + 8 * np.cos(2 * np.pi * i / 8)
    r = np.hypot(*np.mgrid[0:128, 0:128] - np.array([cy, cx])[:, None, None])
    img[r < 30] = (35, 50, 55)                     # glow body inside tau..tau_soft
    img[r < 8] = (60, 110, 120)                    # a small bright core (teal fragment)
    return np.dstack([img.astype(np.uint8), np.full((128, 128), 255, np.uint8)])


def test_background_edge_soft_rejects_when_the_fade_eats_the_moving_glow():
    """Owner re-check 4 (2026-12-31 17:58): the real Necromancy soft run removed the
    skill body and left only teal fragments, exit 0.  The static stone floor kept
    fade_fg_ratio low, so the gate could not see it.  Measure the MOVING area:
    a frame must keep most of its moving foreground opaque."""
    res = run_anim_set(_set([_stone_glow(i) for i in range(8)]), pitch=(8.0, 8.0),
                       background="remove", background_edge="soft")
    bg = res.background
    # Owner re-check 6 (2026-12-31 18:29): the soft edge was refused, so the hard
    # cut takes over -- soft must never be worse than hard.
    assert bg["chosen"] == "remove"
    assert bg["edge_requested"] == "soft" and bg["edge_mode"] == "hard"
    assert bg["edge_downgraded"] is True
    assert "soft fade wiped the moving subject" in bg["edge_downgrade_reason"]
    assert any("background_edge_downgraded" in w for w in res.warnings)


def _glow_frame(i: int, n: int, bright: bool) -> np.ndarray:
    img = np.zeros((128, 128, 3))
    img[:] = (25, 38, 40)
    img[16:112, 8:44] = (90, 85, 80)                   # static stone floor
    cx = 74 + 12 * np.sin(2 * np.pi * i / n)
    cy = 64 + 8 * np.cos(2 * np.pi * i / n)
    yy, xx = np.mgrid[0:128, 0:128]
    r = np.hypot(yy - cy, xx - cx)
    if bright:
        t = np.clip(1 - r / 30, 0, 1) ** 1.5
        col = np.array([25, 38, 40]) + t[..., None] * (np.array([120, 70, 150]) - np.array([25, 38, 40]))
        img = np.where((r < 30)[..., None], col, img)
    else:
        img[r < 30] = (35, 50, 55)
    return np.dstack([np.clip(img, 0, 255).astype(np.uint8),
                      np.full((128, 128), 255, np.uint8)])


def test_background_edge_soft_rejects_early_frames_wiped_even_with_high_median():
    """Owner re-check 5 (2026-12-31 18:13): real Necromancy had median 0.67 but
    frame 0 = 0.06 and 7/64 frames below 0.5.  The distribution gate must catch it."""
    frames = [_glow_frame(i, 16, bright=(i >= 3)) for i in range(16)]
    res = run_anim_set(_set(frames), pitch=(8.0, 8.0),
                       background="remove", background_edge="soft")
    bg = res.background
    assert bg["edge_downgraded"] is True
    assert bg["chosen"] == "remove" and bg["edge_mode"] == "hard"
    assert "soft fade wiped the moving subject" in bg["edge_downgrade_reason"]
    assert bg["summary"]["moving_opaque_ratio_median"] > 0.5   # median alone would pass


def test_background_edge_soft_keeps_a_normal_fade_in():
    """A spell that grows in from a small disk: the opening frames have a SMALLER
    subject (area changes), not a semi-transparent one.  Every frame keeps 100% of
    its moving foreground opaque, so the soft gate must pass."""
    yy, xx = np.mgrid[0:128, 0:128]
    frames = []
    for i in range(16):
        img = np.zeros((128, 128, 3))
        img[:] = (25, 38, 40)
        rad = 8 + (i / 15) * 22
        cx = 64 + 10 * np.sin(2 * np.pi * i / 16)
        cy = 64 + 6 * np.cos(2 * np.pi * i / 16)
        img[np.hypot(yy - cy, xx - cx) < rad] = (120, 70, 150)
        frames.append(np.dstack([img.astype(np.uint8), np.full((128, 128), 255, np.uint8)]))
    res = run_anim_set(_set(frames), pitch=(8.0, 8.0),
                       background="remove", background_edge="soft")
    bg = res.background
    assert bg["chosen"] == "remove"
    assert bg["summary"]["moving_opaque_ratio_min"] == 1.0
    assert bg["summary"]["moving_opaque_bad_frame_share"] == 0.0


def test_cli_animate_background_edge_soft_downgrade_is_reported(tmp_path):
    """Owner re-check 6 (2026-12-31 18:29): when the soft edge is refused and the
    hard cut takes over, a person and the JSON both see it, and the run is exit 0."""
    d = tmp_path / "glow"
    d.mkdir()
    for i in range(8):
        Image.fromarray(_stone_glow(i), mode="RGBA").save(d / f"frame_{i}.png")
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = main(["animate", str(d), "-o", str(tmp_path / "out"), "--json", "--pitch", "8",
                   "--background", "remove", "--background-edge", "soft"])
    payload = {}
    for line in reversed(buf.getvalue().splitlines()):
        if line.strip().startswith("{"):
            payload = json.loads(line)
            break
    assert rc == 0
    assert payload["background"]["chosen"] == "remove"
    assert payload["background"]["edge_downgraded"] is True
    assert payload["background"]["edge_requested"] == "soft"
    assert payload["background"]["edge_mode"] == "hard"
    assert payload["background_edge_downgraded"] is True
    assert payload["outcome"] == "ok"
    assert any("background_edge_downgraded" in w for w in payload["warnings"])
    assert "--background-edge soft was refused" in err.getvalue()


def _soft_blob(n: int = 8, size: int = 128) -> list[np.ndarray]:
    """A bright core inside a wide soft glow: the cut lands in the gradient
    (edge_soft 1.0) but the moving subject survives -- the Magic_circle shape."""
    yy, xx = np.mgrid[0:size, 0:size].astype(float)
    back = np.array([25, 38, 40], float)
    core = np.array([150, 90, 190], float)
    out = []
    for i in range(n):
        cx = size / 2 + 8 * np.sin(2 * np.pi * i / n)
        cy = size / 2 + 6 * np.cos(2 * np.pi * i / n)
        t = np.clip(1 - np.hypot(yy - cy, xx - cx) / 45, 0, 1)
        img = back + t[..., None] * (core - back)
        out.append(np.dstack([np.clip(img, 0, 255).astype(np.uint8),
                              np.full((size, size), 255, np.uint8)]))
    return out


def test_background_gradient_cut_is_allowed_when_the_moving_subject_survives():
    """Owner re-check 7 (2026-12-31 19:05): Magic_circle / Shadow_slash are cut through
    a glow gradient (edge_soft 77% / 84%) yet the moving subject survives, while
    Necromancy's dark skill does not (edge_soft 79% -- the ratio cannot tell them
    apart).  The gradient gate now follows the moving subject."""
    res = run_anim_set(_set(_soft_blob()), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["frames"][0]["edge_gradient"] is True
    assert bg["frames"][0]["edge_soft_ratio"] > 0.5
    assert bg["moving_kept_ratio"] >= 0.5
    assert bg["chosen"] == "remove" and bg["fallback"] is False
    assert any("moving subject survives" in w for w in res.warnings)


def test_background_gradient_cut_keeps_when_the_moving_subject_does_not_survive():
    """The dark-skill shape: the cut runs through a gradient AND the moving skill
    is eaten, so the background stays."""
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 9.0, (64, 64, 1))
    yy, xx = np.mgrid[0:64, 0:64]

    def frame(i: int) -> np.ndarray:
        img = np.zeros((64, 64, 3))
        img[:] = BG
        img = img + noise
        img[16:48, 6:28] = (92, 86, 80)
        r = 12 + 3 * np.sin(2 * np.pi * i / 8)
        img[np.hypot(yy - 32, xx - 46) < r] = (22, 14, 30)
        return np.dstack([np.clip(img, 0, 255).astype(np.uint8),
                          np.full((64, 64), 255, np.uint8)])

    res = run_anim_set(_set([frame(i) for i in range(8)]), pitch=(8.0, 8.0),
                       background="remove")
    bg = res.background
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert bg["moving_kept_ratio"] < 0.5


def _speckled_blob(n: int = 6, size: int = 64, step: int = 3) -> list[np.ndarray]:
    """A bright blob with tiny background specks inside: leftover bg stays, by ratio."""
    yy, xx = np.mgrid[0:size, 0:size]
    out = []
    for i in range(n):
        img = np.zeros((size, size, 3))
        img[:] = BG
        cx = size / 2 + 2 * np.sin(2 * np.pi * i / n)
        m = (np.abs(yy - size / 2) < 18) & (np.abs(xx - cx) < 18)
        img[m] = (120, 70, 150)
        img[m & ((yy % step) == 0) & ((xx % step) == 0)] = BG
        out.append(np.dstack([img.astype(np.uint8), np.full((size, size), 255, np.uint8)]))
    return out


def test_background_leftover_is_judged_by_ratio_and_kept_as_a_warning():
    """Owner re-check 8 (2026-12-31 19:21): leftover background must be a share of the
    foreground, and Magic_circle / Shadow_slash level specks are a warning, not a
    rejection."""
    res = run_anim_set(_set(_speckled_blob()), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "remove" and bg["fallback"] is False
    f0 = bg["frames"][0]
    assert f0["leftover_bg_ratio"] > 0.05
    assert f0["leftover_bg_ratio"] == round(f0["leftover_bg_px"] / f0["fg_px"], 4)
    assert any("leftover background" in w and "% of the foreground" in w
               for w in res.warnings)


def test_background_leftover_over_half_the_foreground_is_rejected(monkeypatch):
    import gridlock.anim_bg as ab
    monkeypatch.setattr(ab, "LEFTOVER_BG_HARD_RATIO", 0.05)
    res = run_anim_set(_set(_speckled_blob()), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert "leftover background is" in bg["fallback_reason"]


def _noisy_blob(sigma: float = 15.0, n: int = 8, size: int = 128) -> list[np.ndarray]:
    """A bright glow on a backdrop that changes every frame: the motion map swallows
    the whole frame (the Necromancy shape: floor texture counted as subject)."""
    rng = np.random.default_rng(7)
    out = []
    for f in _soft_blob(n=n, size=size):
        noise = rng.normal(0, sigma, (size, size, 3))
        rgb = np.clip(f[:, :, :3].astype(float) + noise, 0, 255).astype(np.uint8)
        out.append(np.dstack([rgb, np.full((size, size), 255, np.uint8)]))
    return out


def test_background_gradient_cut_is_refused_when_the_motion_map_covers_the_frame():
    """Owner re-check 9 (2026-12-31 19:43): real moving_ratio was 0.72-0.79 for the
    good GIFs and 0.9365 for Necromancy, where the floor texture was counted as
    moving.  Above MOTION_RATIO_MAX the motion map cannot excuse a gradient cut."""
    res = run_anim_set(_set(_noisy_blob()), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["moving_ratio"] > 0.85
    assert bg["motion_trusted"] is False
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert "motion map covers" in bg["fallback_reason"]


def test_background_motion_ratio_is_trusted_for_a_normal_glow():
    res = run_anim_set(_set(_soft_blob()), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["motion_trusted"] is True
    assert bg["moving_ratio"] <= 0.85
    assert bg["chosen"] == "remove"


def test_background_solid_backdrop_removes_even_when_the_motion_map_is_untrusted():
    """Owner re-check 10: with motion untrusted, a flat backdrop colour is still a
    numeric basis to cut, and the warning says so."""
    res = run_anim_set(_set([_flash(i) for i in range(6)]), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["motion_trusted"] is False and bg["model"] == "solid"
    assert bg["chosen"] == "remove"
    assert any("flat backdrop colour alone" in w for w in res.warnings)


def test_background_field_model_keeps_when_the_motion_map_is_untrusted(monkeypatch):
    """Owner re-check 10 (2026-12-31 19:57): Necromancy was removed with
    motion_trusted=false because the soft path never looked at it.  A smooth field
    model can absorb a glow; with the motion map covering the frame there is no
    basis left to cut."""
    import gridlock.anim_bg as ab
    orig = ab.build_bg_models

    def patched(*a, **k):
        ms = orig(*a, **k)
        for m in ms:
            m.kind = "gradient"
            m.reason = "smooth background field fits 100% of the border band (range 0.05)"
        return ms

    monkeypatch.setattr(ab, "build_bg_models", patched)
    res = run_anim_set(_set(_noisy_blob()), pitch=(8.0, 8.0), background="remove")
    bg = res.background
    assert bg["motion_trusted"] is False
    assert bg["chosen"] == "keep" and bg["fallback"] is True
    assert "not a flat colour" in bg["fallback_reason"]
