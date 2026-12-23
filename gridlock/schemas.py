"""Shared schemas and the parameter registry (spec §6.2, §6.3)."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

DEFAULT_PARAMS: dict[str, Any] = {
    "tau_bg": 0.06,
    "w_alpha": 0.5,
    "w_e": 1.0,
    "w_w": 2.0,
    "lambda_cell": 0.05,          # v0.9 정정 1
    "grid_ambiguous_margin": 0.03,
    "alpha_core_ratio": 0.5,
    "alpha_bg_ratio": 0.35,
    "bin_size": 0.04,
    "leader_radius": 0.04,
    "minority_ratio": [0.15, 0.45],
    "minority_delta_e": 0.25,
    "palette_size": 16,
    "merge_delta_e": 0.03,
    "k_seed": 42,
    "selout_target_dl": 0.18,
    "gate_height_tol_px": 1,
    "gate_flicker_ratio": 0.15,
    "gate_hist_l1": 0.25,
    "max_retries": 3,
    "ai_timeout_s": 300,
    "alpha_threshold": 13,        # §4.2 alpha < 13 fully transparent
    "palette_max": 64,
    "dp_band_factor": 0.5,
    "dp_band_min": 4,
    "dp_drift_band_factor": 1.3,
    "dp_drift_band_floor": 0.7,
}


@dataclass
class GridCandidate:
    pitch_x: float
    pitch_y: float
    phases_x: list[float] = field(default_factory=list)
    phases_y: list[float] = field(default_factory=list)
    score_uniform: float = 0.0
    score_dp: float = 0.0
    chosen: bool = False


@dataclass
class DiagnosticReport:
    tool_version: str
    revision: int = 1
    input_sha256: str = ""
    config_hash: str = ""
    bg_mode: str = "unknown"
    bg_confidence: float = 0.0
    grid_candidates: list[dict[str, Any]] = field(default_factory=list)
    grid_score_uniform: float = 0.0
    grid_score_dp: float = 0.0
    grid_chosen: Optional[dict[str, Any]] = None
    phase_x: float = 0.0
    phase_y: float = 0.0
    palette_hex: list[str] = field(default_factory=list)
    semantic_digest: str = ""
    zlib_impl: str = ""
    warnings: list[str] = field(default_factory=list)
    topology_fixes: list[dict[str, Any]] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    # v0.6.5: purely diagnostic mixed-pixel-size (mixel) warning
    mixel_warning: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def canonical_json(obj: Any) -> str:
    """JSON normalisation rule: sorted keys, floats to 6 decimals, LF."""
    import json

    def _norm(v: Any) -> Any:
        if isinstance(v, float):
            return round(v, 6)
        if isinstance(v, dict):
            return {k: _norm(v[k]) for k in sorted(v)}
        if isinstance(v, (list, tuple)):
            return [_norm(x) for x in v]
        return v

    return json.dumps(_norm(obj), ensure_ascii=False, sort_keys=True) + "\n"
