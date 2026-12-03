"""Map statistics (counts, density, balance, estimated difficulty)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

from ..core.models import DifficultyMap, Section
from ..core.timing import TimingModel


@dataclass
class MapStats:
    notes: int = 0
    left: int = 0
    right: int = 0
    walls: int = 0
    arcs: int = 0
    chains: int = 0
    lights: int = 0
    bombs: int = 0
    avg_nps: float = 0.0
    peak_nps: float = 0.0  # rolling 2 s window
    mapped_duration: float = 0.0
    section_nps: list[dict] = field(default_factory=list)
    est_difficulty: float = 0.0  # 0..12, heuristic estimate
    intensity: str = ""
    doubles: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def compute_stats(dm: DifficultyMap, tm: TimingModel, sections: list[Section] | None = None) -> MapStats:
    s = MapStats()
    s.notes = len(dm.notes)
    s.left = sum(1 for n in dm.notes if n.c == 0)
    s.right = sum(1 for n in dm.notes if n.c == 1)
    s.walls, s.arcs, s.chains, s.bombs = len(dm.walls), len(dm.arcs), len(dm.chains), len(dm.bombs)
    s.lights = len(dm.lights) + len(dm.boosts)
    if not dm.notes:
        s.intensity = "Empty"
        return s
    t = np.sort(np.asarray(tm.beat_to_time(np.array([n.b for n in dm.notes]))))
    beats = [round(n.b, 5) for n in dm.notes]
    s.doubles = len(beats) - len(set(beats))
    s.mapped_duration = float(max(1.0, t[-1] - t[0]))
    s.avg_nps = round(s.notes / s.mapped_duration, 2)
    j, peak = 0, 0
    for i in range(len(t)):
        while t[i] - t[j] > 2.0:
            j += 1
        peak = max(peak, i - j + 1)
    s.peak_nps = round(peak / 2.0, 2)
    for sec in sections or []:
        a, b = float(tm.beat_to_time(sec.start)), float(tm.beat_to_time(sec.end))
        n = int(((t >= a) & (t < b)).sum())
        s.section_nps.append({"label": sec.label, "start": sec.start, "end": sec.end, "notes": n, "nps": round(n / max(0.5, b - a), 2)})
    # heuristic difficulty estimate (not an official rating)
    dirs_changes = 0
    for c in (0, 1):
        lst = [n for n in dm.notes if n.c == c]
        for a, b in zip(lst[:-1], lst[1:]):
            if abs(a.x - b.x) + abs(a.y - b.y) >= 2:
                dirs_changes += 1
    movement = dirs_changes / max(1, s.notes)
    s.est_difficulty = round(float(0.9 * s.avg_nps + 0.35 * s.peak_nps + 2.0 * movement), 2)
    e = s.est_difficulty
    s.intensity = "Relaxed" if e < 2.5 else "Moderate" if e < 4.5 else "Intense" if e < 7 else "Extreme"
    return s
