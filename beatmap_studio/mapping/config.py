"""Mapping settings and difficulty / style parameter tables."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

STYLES = ["Dance / Flow", "Balanced", "Technical", "Speed / Challenge", "Fitness / Full-body", "Custom"]
WALL_LEVELS = ["Off", "Minimal", "Moderate", "High"]
FX_LEVELS = ["Off", "Low", "Medium", "High"]
LIGHT_PRESETS = ["Off", "Minimal", "Ambient", "Dance", "Concert", "High Energy", "Custom"]
DENSITY_LABELS = {1: "Sparse and relaxed", 2: "Light", 3: "Moderate and balanced", 4: "Dense", 5: "Highly intensive"}
DENSITY_FACTOR = {1: 0.55, 2: 0.75, 3: 1.0, 4: 1.25, 5: 1.5}


@dataclass
class MappingSettings:
    difficulty: str = "Expert"
    characteristic: str = "Standard"
    style: str = "Dance / Flow"
    density: int = 3
    pattern_complexity: int = 2  # 1..5
    walls: str = "Moderate"
    arcs: str = "Medium"
    chains: str = "Low"
    lighting: str = "Dance"
    reduced_flashing: bool = True
    bombs: bool = False
    parity_validation: bool = True
    flow_validation: bool = True
    crossovers: bool = True
    njs: float | None = None  # None = automatic
    njs_offset: float | None = None
    seed: int = 1
    style_profile: str = ""  # path to a My Mapping Style profile (optional)
    style_influence: float = 0.0  # 0..1
    custom: dict[str, Any] = field(default_factory=dict)  # Custom style overrides (StyleParams fields) + "lighting" dict

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MappingSettings":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass(frozen=True)
class DifficultyParams:
    name: str
    base_nps: float  # notes per second at density 3, mid energy
    min_hand_gap: float  # seconds between swings of the same hand
    min_event_gap: float  # seconds between any two swing events
    subdivisions: tuple[int, ...]
    diag_rate: float
    top_row_rate: float
    double_rate: float
    max_angle_fast: int  # max deviation (deg) from a perfect reversal at short gaps
    allow_crossover: bool
    allow_horizontal: bool
    njs: float
    target_jd: float
    max_complexity: int


DIFFICULTY_PARAMS: dict[str, DifficultyParams] = {
    "Easy": DifficultyParams("Easy", 1.0, 0.85, 0.55, (1, 2), 0.0, 0.05, 0.06, 45, False, False, 10, 18, 1),
    "Normal": DifficultyParams("Normal", 1.6, 0.55, 0.36, (1, 2), 0.1, 0.10, 0.08, 45, False, True, 10, 19, 2),
    "Hard": DifficultyParams("Hard", 2.4, 0.38, 0.22, (1, 2, 3, 4), 0.3, 0.15, 0.10, 45, False, True, 12, 21, 3),
    "Expert": DifficultyParams("Expert", 3.3, 0.26, 0.13, (1, 2, 3, 4, 6), 0.45, 0.2, 0.12, 45, True, True, 16, 23, 4),
    "ExpertPlus": DifficultyParams("ExpertPlus", 4.4, 0.19, 0.095, (1, 2, 3, 4, 6, 8), 0.5, 0.25, 0.12, 45, True, True, 18, 25, 5),
}


@dataclass(frozen=True)
class StyleParams:
    name: str
    nps_mult: float = 1.0
    diag_mult: float = 1.0
    horizontal: float = 0.1
    double_mult: float = 1.0
    crossover_rate: float = 0.02
    wide: float = 0.15  # outer-lane / vertical movement preference
    stream_tolerance: float = 1.0  # >1 allows longer fast streams
    pattern_weights: dict = field(default_factory=dict)
    arc_mult: float = 1.0
    wall_mult: float = 1.0
    complexity_bonus: int = 0


STYLE_PARAMS: dict[str, StyleParams] = {
    "Dance / Flow": StyleParams("Dance / Flow", 0.95, 1.2, 0.12, 1.0, 0.03, 0.2, 0.8,
                                {"diag_flow": 3.0, "pendulum": 2.0, "side_to_side": 1.5, "wave": 1.5, "mirror_pair": 1.5,
                                 "double_v": 1.2, "call_response": 1.2, "sweep": 1.0, "alt_stream": 1.0, "burst": 0.5,
                                 "staircase": 0.8, "crossover": 0.6, "same_hand": 0.8, "double_hit": 1.0}, 1.3, 1.0, 0),
    "Balanced": StyleParams("Balanced", 1.0, 1.0, 0.1, 1.0, 0.02, 0.15, 1.0, {}, 1.0, 1.0, 0),
    "Technical": StyleParams("Technical", 1.05, 1.4, 0.2, 1.1, 0.05, 0.2, 1.1,
                             {"staircase": 2.0, "crossover": 1.5, "side_to_side": 1.5, "burst": 1.5, "same_hand": 1.4},
                             0.8, 0.8, 1),
    "Speed / Challenge": StyleParams("Speed / Challenge", 1.3, 0.9, 0.05, 0.8, 0.01, 0.1, 1.6,
                                     {"alt_stream": 3.0, "burst": 2.0, "diag_flow": 1.5}, 0.5, 0.7, 1),
    "Fitness / Full-body": StyleParams("Fitness / Full-body", 0.9, 1.1, 0.15, 1.3, 0.04, 0.6, 0.8,
                                       {"sweep": 3.0, "side_to_side": 2.0, "wave": 2.0, "double_hit": 1.5, "double_v": 1.5},
                                       1.0, 1.8, 0),
    "Custom": StyleParams("Custom"),
}

SECTION_DENSITY = {
    "Intro": 0.65, "Verse": 0.9, "Pre-chorus": 1.0, "Chorus": 1.15, "Bridge": 0.8, "Instrumental": 0.95,
    "Build-up": 1.0, "Drop": 1.2, "Breakdown": 0.6, "Outro": 0.6, "Section": 1.0,
}


def style_params(settings: MappingSettings) -> StyleParams:
    base = STYLE_PARAMS.get(settings.style, STYLE_PARAMS["Balanced"])
    if settings.style == "Custom" and settings.custom:
        d = asdict(base)
        d.update({k: v for k, v in settings.custom.items() if k in d})
        return StyleParams(**d)
    return base


def half_jump_duration(bpm: float, njs: float, offset: float) -> float:
    """Beat Saber's half jump duration in beats (game formula)."""
    hjd = 4.0
    spb = 60.0 / bpm
    while njs * spb * hjd > 17.999:
        hjd /= 2.0
    hjd += offset
    return max(hjd, 0.25)


def jump_distance(bpm: float, njs: float, offset: float) -> float:
    return njs * (60.0 / bpm) * half_jump_duration(bpm, njs, offset) * 2.0


def auto_njs(difficulty: str, bpm: float) -> tuple[float, float]:
    """Sensible NJS + start-beat offset for a difficulty and tempo."""
    p = DIFFICULTY_PARAMS[difficulty]
    njs = p.njs
    # faster songs need slightly faster notes for readability
    if bpm > 160 and difficulty in ("Expert", "ExpertPlus"):
        njs += 2
    if bpm < 90 and difficulty in ("Expert", "ExpertPlus"):
        njs -= 2
    # choose offset (multiples of 0.125) giving a jump distance close to target
    best = (1e9, 0.0)
    for k in range(-16, 17):
        off = k * 0.125
        jd = jump_distance(bpm, njs, off)
        hjd_s = half_jump_duration(bpm, njs, off) * 60.0 / bpm
        if hjd_s < 0.45:  # too little reaction time
            continue
        err = abs(jd - p.target_jd) + abs(off) * 0.5
        if err < best[0]:
            best = (err, off)
    return float(njs), float(best[1])
