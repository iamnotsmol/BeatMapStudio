"""Wall (obstacle) generation for the Dance / Flow experience.

Wall vocabulary (v3: x lane, y row, w width, h height):
* dodge wall left  – full height at lane 1 -> player leans right
* dodge wall right – full height at lane 2 -> player leans left
* side accent      – full height at lane 0 or 3 (decorative frame)
* crouch wall      – y=2, h=3 across all lanes (wiki: crouch = layer 2, height 3)

Safety rules: never block lanes 1 and 2 at the same time (the head always
has an escape), never combine crouch and dodge walls, minimum spacing and
reaction time between walls, limited crouching, and no overlap with lanes
used by notes during (and shortly around) a wall.
"""
from __future__ import annotations

import numpy as np

from ..core.models import Note, Section, Wall
from ..core.timing import TimingModel
from .config import MappingSettings, StyleParams

WALL_RATE = {"Off": 0.0, "Minimal": 1.5, "Moderate": 4.0, "High": 8.0}  # walls per minute target


def _note_conflict(notes_by_beat: list[Note], b0: float, b1: float, lanes: set[int], rows: set[int]) -> bool:
    for n in notes_by_beat:
        if n.b < b0:
            continue
        if n.b > b1:
            break
        if n.x in lanes and n.y in rows:
            return True
    return False


def _wall_lanes(w: Wall) -> set[int]:
    return set(range(w.x, w.x + w.w))


def _wall_rows(w: Wall) -> set[int]:
    return set(range(max(0, w.y), min(3, w.y + w.h)))


def generate_walls(
    notes: list[Note],
    sections: list[Section],
    tm: TimingModel,
    settings: MappingSettings,
    sp: StyleParams,
    rng: np.random.Generator,
    start_beat: float = 0.0,
    end_beat: float | None = None,
    existing: list[Wall] | None = None,
) -> list[Wall]:
    rate = WALL_RATE.get(settings.walls, 0.0) * sp.wall_mult
    if rate <= 0 or not sections:
        return []
    if settings.difficulty == "Easy":
        rate *= 0.4
    notes = sorted(notes, key=lambda n: n.b)
    walls: list[Wall] = list(existing or [])
    end_beat = sections[-1].end if end_beat is None else end_beat
    last_wall_end = -1e9
    last_side = 1
    last_crouch = -1e9

    def free(cand: Wall) -> bool:
        b0, b1 = cand.b - 0.5, cand.b + cand.d + 0.25
        if _note_conflict(notes, b0, b1, _wall_lanes(cand), _wall_rows(cand)):
            return False
        for w in walls:
            if w.b < cand.b + cand.d + 1.0 and cand.b < w.b + w.d + 1.0:
                # overlapping in time (with 1 beat reaction margin)
                lanes = _wall_lanes(w) | _wall_lanes(cand)
                if {1, 2} <= lanes:
                    return False
                if (w.y == 2) != (cand.y == 2):
                    return False
        return True

    for sec in sections:
        s0, s1 = max(sec.start, start_beat, float(tm.time_to_beat(2.0))), min(sec.end, end_beat)
        if s1 - s0 < 4:
            continue
        dur_min = (float(tm.beat_to_time(s1)) - float(tm.beat_to_time(s0))) / 60.0
        n_target = rate * dur_min * (0.6 + 0.8 * sec.energy)
        if sec.label in ("Intro", "Outro"):
            n_target *= 0.5
        if sec.label in ("Chorus", "Drop", "Build-up"):
            n_target *= 1.3
        bpb = tm.beats_per_bar
        # candidate times: bar starts (and half bars in busy sections)
        cands = list(np.arange(np.ceil((s0 - tm.downbeat_beat) / bpb) * bpb + tm.downbeat_beat, s1 - 1, bpb))
        if n_target > len(cands) * 0.6:
            cands += [c + bpb / 2 for c in cands]
        cands.sort()
        if not cands:
            continue
        # spread selection evenly
        k = int(round(min(len(cands), n_target)))
        if k <= 0:
            continue
        picks = sorted(set(int(round(i)) for i in np.linspace(0, len(cands) - 1, k)))
        spb = tm.seconds_per_beat(s0)
        for idx in picks:
            b = float(cands[idx])
            if b < last_wall_end + 1.0:
                continue
            dur_beats = float(np.clip(round((0.8 + 0.6 * rng.random()) / spb * 2) / 2, 0.5, 2.0))
            # choose wall type
            options = []
            if sec.label == "Build-up" and settings.walls in ("Moderate", "High") and b - last_crouch > 16 and b > (s0 + s1) / 2:
                options.append(Wall(b=b, x=0, y=2, d=min(1.5, dur_beats), w=4, h=3, tag="crouch"))
            side = 1 - last_side
            dodge = Wall(b=b, x=1 if side == 0 else 2, y=0, d=dur_beats, w=1, h=5, tag="dodge")
            frame = Wall(b=b, x=0 if side == 0 else 3, y=0, d=dur_beats * 2, w=1, h=5, tag="side")
            if sec.label in ("Intro", "Outro", "Breakdown", "Bridge"):
                options += [frame, dodge]
            else:
                options += [dodge, frame]
            for cand in options:
                if cand.tag != "crouch" and rng.random() < 0.15:
                    continue
                if free(cand):
                    walls.append(cand)
                    last_wall_end = cand.b + cand.d
                    if cand.tag == "crouch":
                        last_crouch = cand.b
                    else:
                        last_side = side
                    break
                # try a shorter version
                short = Wall(b=cand.b, x=cand.x, y=cand.y, d=0.5, w=cand.w, h=cand.h, tag=cand.tag)
                if free(short):
                    walls.append(short)
                    last_wall_end = short.b + short.d
                    last_side = side
                    break
    walls.sort(key=lambda w: w.b)
    return walls
