"""Reusable choreography pattern library.

A pattern is a short sequence of *steps* applied to consecutive rhythm
events. Each step describes *how* to swing, not *when* (timing comes from the
music). Parity is never hard-coded: the realiser derives forehand/backhand
from each hand's state, so every pattern is parity-correct by construction.

Step fields
-----------
hand : 'alt' (other hand than previous single) | 'same' | 'both' | 'L' | 'R'
ang  : 'flow' (down=in, up=out – the natural dance diagonal), 'pendulum'
       (down=out, up=in), 'straight', 'diag_in', 'diag_out', 'horiz', 'dot'
lane : 'home' | 'inner' | 'outer' | 'cross'
row  : 'auto' | 'low' | 'mid' | 'high' | 'swing' (high for down, low for up)
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Step:
    hand: str = "alt"
    ang: str = "flow"
    lane: str = "home"
    row: str = "auto"


@dataclass(frozen=True)
class Pattern:
    name: str
    title: str
    steps: tuple[Step, ...]
    difficulty: int  # 1 (easy) .. 5 (very hard)
    energy: tuple[float, float]  # suitable section energy range 0..1
    density: tuple[float, float]  # suitable local events-per-second range
    min_gap: float  # minimum seconds between consecutive events inside the pattern
    min_same_hand_gap: float = 0.0  # extra requirement for 'same' steps
    entry_hand: str = "any"  # hand of first step relative to previous: 'alt', 'both', 'any'
    exit_hand: str = "alt"  # 'alt' (continues alternation), 'both'
    entry_swing: str = "any"  # 'any' or 'down' (requires next swing to be a forehand)
    exit_swing: str = "flip"  # documentation: swings flip each step
    variations: tuple[str, ...] = ("mirror", "row_shift")
    tags: tuple[str, ...] = field(default_factory=tuple)

    def __len__(self) -> int:
        return len(self.steps)


S = Step
PATTERNS: dict[str, Pattern] = {}


def _add(p: Pattern) -> None:
    PATTERNS[p.name] = p


_add(Pattern("alt_stream", "Alternating stream", (S("alt", "straight"), S("alt", "straight"), S("alt", "flow"), S("alt", "flow")),
             1, (0.0, 1.0), (0.0, 9.0), 0.08, tags=("stream",)))
_add(Pattern("diag_flow", "Diagonal flow", (S("alt", "flow"), S("alt", "flow"), S("alt", "flow"), S("alt", "flow")),
             1, (0.0, 1.0), (0.0, 7.0), 0.1, tags=("dance",)))
_add(Pattern("pendulum", "Pendulum", (S("alt", "pendulum", "outer"), S("alt", "pendulum", "outer"), S("alt", "flow"), S("alt", "flow")),
             2, (0.2, 1.0), (0.0, 5.0), 0.22, tags=("dance",)))
_add(Pattern("side_to_side", "Side-to-side swings", (S("alt", "horiz", "home", "mid"), S("alt", "horiz", "home", "mid"), S("alt", "flow"), S("alt", "flow")),
             2, (0.2, 1.0), (0.0, 4.0), 0.3, variations=("mirror",), tags=("dance", "horizontal")))
_add(Pattern("sweep", "Up/down sweeps", (S("alt", "straight", "home", "swing"), S("alt", "straight", "home", "swing"), S("alt", "flow", "home", "swing"), S("alt", "flow", "home", "swing")),
             2, (0.3, 1.0), (0.0, 4.5), 0.25, tags=("fitness",)))
_add(Pattern("wave", "Wave", (S("alt", "flow", "inner", "low"), S("alt", "flow", "outer", "mid"), S("alt", "flow", "outer", "high"), S("alt", "flow", "inner", "low")),
             2, (0.2, 1.0), (0.0, 4.5), 0.25, tags=("dance",)))
_add(Pattern("staircase", "Staircase", (S("alt", "flow", "outer", "low"), S("alt", "flow", "inner", "low"), S("alt", "flow", "outer", "high"), S("alt", "flow", "inner", "low")),
             3, (0.3, 1.0), (0.0, 5.5), 0.18, tags=("technical",)))
_add(Pattern("mirror_pair", "Mirrored choreography", (S("alt", "pendulum", "outer", "high"), S("alt", "pendulum", "outer", "high"), S("alt", "flow", "inner", "low"), S("alt", "flow", "inner", "low")),
             2, (0.3, 1.0), (0.0, 4.0), 0.25, tags=("dance",)))
_add(Pattern("call_response", "Call and response", (S("alt", "flow"), S("same", "flow"), S("alt", "flow"), S("same", "flow")),
             2, (0.2, 0.9), (0.0, 3.5), 0.25, min_same_hand_gap=0.4, tags=("dance",)))
_add(Pattern("same_hand", "Directional repetition with recovery", (S("alt", "straight"), S("same", "straight"), S("alt", "flow")),
             2, (0.0, 0.8), (0.0, 3.0), 0.3, min_same_hand_gap=0.45, tags=("rest",)))
_add(Pattern("double_hit", "Double notes", (S("both", "straight"), S("alt", "flow"), S("alt", "flow")),
             1, (0.45, 1.0), (0.0, 5.0), 0.2, entry_hand="both", tags=("accent", "double")))
_add(Pattern("double_v", "V doubles", (S("both", "diag_out", "home", "auto"), S("alt", "flow"), S("alt", "flow")),
             2, (0.55, 1.0), (0.0, 5.0), 0.22, entry_hand="both", tags=("accent", "double", "dance")))
_add(Pattern("crossover", "Controlled crossover", (S("alt", "flow"), S("alt", "straight", "cross", "low"), S("alt", "flow"), S("alt", "flow")),
             3, (0.3, 0.9), (0.0, 3.0), 0.45, tags=("crossover",)))
_add(Pattern("burst", "Rhythmic burst", (S("alt", "straight"), S("alt", "straight"), S("alt", "straight"), S("alt", "straight")),
             3, (0.5, 1.0), (3.0, 12.0), 0.07, tags=("burst", "stream")))
_add(Pattern("rest_dots", "Rest and recovery", (S("alt", "straight", "home", "low"), S("alt", "straight", "home", "low")),
             1, (0.0, 0.4), (0.0, 1.5), 0.5, tags=("rest",)))
_add(Pattern("arc_transition", "Arc-based transition", (S("alt", "flow", "home", "low"), S("alt", "flow", "outer", "high"), S("alt", "flow")),
             2, (0.1, 0.8), (0.0, 2.5), 0.4, tags=("arc", "melodic")))


def pattern_metadata() -> list[dict]:
    """Human-readable metadata for the UI / documentation."""
    out = []
    for p in PATTERNS.values():
        out.append({
            "name": p.name, "title": p.title, "steps": len(p), "difficulty": p.difficulty,
            "energy": p.energy, "density": p.density, "min_gap_s": p.min_gap, "entry_hand": p.entry_hand,
            "exit_hand": p.exit_hand, "entry_swing": p.entry_swing, "variations": p.variations, "tags": p.tags,
        })
    return out
