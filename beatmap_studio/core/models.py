"""Map object models (engine-internal, close to the v3 beatmap schema).

Coordinates follow the vanilla Beat Saber playfield:
``x`` = lane 0..3 (left to right), ``y`` = row 0..2 (bottom to top).
Colour ``c``: 0 = red (left saber), 1 = blue (right saber).
Cut direction ``d``: 0 up, 1 down, 2 left, 3 right, 4 up-left, 5 up-right,
6 down-left, 7 down-right, 8 any (dot).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

RED, BLUE = 0, 1
UP, DOWN, LEFT, RIGHT, UP_LEFT, UP_RIGHT, DOWN_LEFT, DOWN_RIGHT, DOT = range(9)

DIRECTION_NAMES = ["Up", "Down", "Left", "Right", "Up-Left", "Up-Right", "Down-Left", "Down-Right", "Any"]
DIRECTION_ARROWS = ["↑", "↓", "←", "→", "↖", "↗", "↙", "↘", "•"]
# unit vectors (dx, dy) of the swing for each direction (y up)
DIRECTION_VECTORS = {
    UP: (0.0, 1.0), DOWN: (0.0, -1.0), LEFT: (-1.0, 0.0), RIGHT: (1.0, 0.0),
    UP_LEFT: (-0.7071, 0.7071), UP_RIGHT: (0.7071, 0.7071),
    DOWN_LEFT: (-0.7071, -0.7071), DOWN_RIGHT: (0.7071, -0.7071),
}
DIRECTION_ANGLE = {UP: 180, DOWN: 0, LEFT: 270, RIGHT: 90, UP_LEFT: 225, UP_RIGHT: 135, DOWN_LEFT: 315, DOWN_RIGHT: 45}
OPPOSITE = {UP: DOWN, DOWN: UP, LEFT: RIGHT, RIGHT: LEFT, UP_LEFT: DOWN_RIGHT,
            DOWN_RIGHT: UP_LEFT, UP_RIGHT: DOWN_LEFT, DOWN_LEFT: UP_RIGHT, DOT: DOT}
MIRROR_X = {UP: UP, DOWN: DOWN, LEFT: RIGHT, RIGHT: LEFT, UP_LEFT: UP_RIGHT,
            UP_RIGHT: UP_LEFT, DOWN_LEFT: DOWN_RIGHT, DOWN_RIGHT: DOWN_LEFT, DOT: DOT}

DIFFICULTIES = ["Easy", "Normal", "Hard", "Expert", "ExpertPlus"]
DIFFICULTY_LABELS = {"Easy": "Easy", "Normal": "Normal", "Hard": "Hard", "Expert": "Expert", "ExpertPlus": "Expert+"}
DIFFICULTY_RANK = {"Easy": 1, "Normal": 3, "Hard": 5, "Expert": 7, "ExpertPlus": 9}


class _Obj:
    def to_dict(self) -> dict:
        return asdict(self)  # type: ignore[arg-type]

    @classmethod
    def from_dict(cls, d: dict):
        names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class Note(_Obj):
    b: float
    x: int
    y: int
    c: int
    d: int
    a: int = 0
    tag: str = ""  # engine annotation (pattern name), not exported


@dataclass
class Bomb(_Obj):
    b: float
    x: int
    y: int


@dataclass
class Wall(_Obj):
    b: float
    x: int
    y: int
    d: float
    w: int
    h: int
    tag: str = ""


@dataclass
class Arc(_Obj):
    c: int
    b: float
    x: int
    y: int
    d: int
    mu: float
    tb: float
    tx: int
    ty: int
    tc: int
    tmu: float
    m: int = 0


@dataclass
class Chain(_Obj):
    c: int
    b: float
    x: int
    y: int
    d: int
    tb: float
    tx: int
    ty: int
    sc: int
    s: float = 1.0


@dataclass
class LightEvent(_Obj):
    b: float
    et: int
    i: int
    f: float = 1.0


@dataclass
class BoostEvent(_Obj):
    b: float
    o: bool


@dataclass
class Section(_Obj):
    start: float  # beat
    end: float  # beat
    label: str = "Section"
    energy: float = 0.5  # 0..1 relative intensity
    cluster: int = 0  # sections with the same cluster are musically similar
    locked: bool = False


@dataclass
class DifficultyMap:
    difficulty: str = "Expert"
    characteristic: str = "Standard"
    njs: float = 16.0
    njs_offset: float = 0.0
    notes: list[Note] = field(default_factory=list)
    bombs: list[Bomb] = field(default_factory=list)
    walls: list[Wall] = field(default_factory=list)
    arcs: list[Arc] = field(default_factory=list)
    chains: list[Chain] = field(default_factory=list)
    lights: list[LightEvent] = field(default_factory=list)
    boosts: list[BoostEvent] = field(default_factory=list)
    seed: int = 0
    settings: dict[str, Any] = field(default_factory=dict)

    @property
    def filename(self) -> str:
        return f"{self.difficulty}{self.characteristic}.dat"

    def sort(self) -> None:
        self.notes.sort(key=lambda n: (n.b, n.c, n.x, n.y))
        self.bombs.sort(key=lambda n: n.b)
        self.walls.sort(key=lambda w: w.b)
        self.arcs.sort(key=lambda a: a.b)
        self.chains.sort(key=lambda c: c.b)
        self.lights.sort(key=lambda e: (e.b, e.et))
        self.boosts.sort(key=lambda e: e.b)

    def to_dict(self) -> dict:
        return {
            "difficulty": self.difficulty,
            "characteristic": self.characteristic,
            "njs": self.njs,
            "njs_offset": self.njs_offset,
            "seed": self.seed,
            "settings": self.settings,
            "notes": [o.to_dict() for o in self.notes],
            "bombs": [o.to_dict() for o in self.bombs],
            "walls": [o.to_dict() for o in self.walls],
            "arcs": [o.to_dict() for o in self.arcs],
            "chains": [o.to_dict() for o in self.chains],
            "lights": [o.to_dict() for o in self.lights],
            "boosts": [o.to_dict() for o in self.boosts],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DifficultyMap":
        return cls(
            difficulty=d.get("difficulty", "Expert"),
            characteristic=d.get("characteristic", "Standard"),
            njs=float(d.get("njs", 16.0)),
            njs_offset=float(d.get("njs_offset", 0.0)),
            seed=int(d.get("seed", 0)),
            settings=dict(d.get("settings", {})),
            notes=[Note.from_dict(x) for x in d.get("notes", [])],
            bombs=[Bomb.from_dict(x) for x in d.get("bombs", [])],
            walls=[Wall.from_dict(x) for x in d.get("walls", [])],
            arcs=[Arc.from_dict(x) for x in d.get("arcs", [])],
            chains=[Chain.from_dict(x) for x in d.get("chains", [])],
            lights=[LightEvent.from_dict(x) for x in d.get("lights", [])],
            boosts=[BoostEvent.from_dict(x) for x in d.get("boosts", [])],
        )

    def copy(self) -> "DifficultyMap":
        return DifficultyMap.from_dict(self.to_dict())
