"""Beatmap validation and automatic repair.

Three categories:
* technical – structural validity of objects (would break the file / editor)
* timing    – alignment with the audio and beat grid
* gameplay  – parity, flow, reach, collisions, vision, walls, density

Severities: ``critical`` (blocks export), ``warning`` (should review),
``suggestion`` (optional improvement).

This is *automated* validation. It does not replace playtesting in-game.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Callable

import numpy as np

from ..core.models import DOT, DOWN_LEFT, DOWN_RIGHT, UP_LEFT, UP_RIGHT, DifficultyMap, Note, Wall
from ..core.timing import TimingModel
from ..mapping.config import DIFFICULTY_PARAMS, DENSITY_FACTOR, MappingSettings, style_params
from ..mapping.flow import (
    FOREHAND, LEFT_HAND, RIGHT_HAND, angle_change, direction_for, flip, is_vision_block, max_deviation_for_gap,
    parity_of,
)
from ..mapping.lighting import VALID_TYPES, LIGHT_TYPES, flashes_per_second_peak

CRITICAL, WARNING, SUGGESTION = "critical", "warning", "suggestion"


@dataclass
class Issue:
    severity: str
    category: str
    code: str
    beat: float
    time: float
    obj: str
    message: str
    fix: str
    fixable: bool = False
    difficulty: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Issue":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def _fin(x) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def _note_s(n: Note) -> str:
    col = "Red" if n.c == 0 else "Blue"
    from ..core.models import DIRECTION_NAMES

    d = DIRECTION_NAMES[n.d] if 0 <= n.d <= 8 else str(n.d)
    return f"{col} note ({n.x},{n.y}) {d}"


def validate(
    dm: DifficultyMap,
    tm: TimingModel,
    audio_duration: float | None = None,
    analysis=None,
    settings: MappingSettings | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    if settings is None:
        settings = MappingSettings.from_dict(dm.settings) if dm.settings else MappingSettings(difficulty=dm.difficulty)
    dp = DIFFICULTY_PARAMS.get(dm.difficulty, DIFFICULTY_PARAMS["Expert"])

    def add(sev, cat, code, beat, obj, msg, fix, fixable=False):
        t = float(tm.beat_to_time(beat)) if _fin(beat) else float("nan")
        issues.append(Issue(sev, cat, code, float(beat) if _fin(beat) else -1.0, t, obj, msg, fix, fixable, dm.difficulty))

    end_beat = tm.time_to_beat(audio_duration) if audio_duration else None

    # ------------------------------------------------------------ technical
    for m in (b for _, b in tm.bpm_changes):
        if not (10 <= m <= 1000):
            add(CRITICAL, "technical", "bpm_range", 0, "BPM", f"BPM {m} is outside the supported range.", "Correct the BPM in Beat Analysis.")
    seen = {}
    for n in dm.notes:
        if not _fin(n.b) or n.b < 0:
            add(CRITICAL, "technical", "note_time", n.b if _fin(n.b) else 0, _note_s(n), "Note has an invalid or negative beat.", "Remove the note.", True)
            continue
        if not (0 <= n.x <= 3 and 0 <= n.y <= 2):
            add(CRITICAL, "technical", "note_pos", n.b, _note_s(n), "Note position is outside the 4x3 grid.", "Clamp into the grid.", True)
        if n.c not in (0, 1):
            add(CRITICAL, "technical", "note_color", n.b, _note_s(n), f"Invalid note colour {n.c}.", "Remove the note.", True)
        if not (0 <= n.d <= 8):
            add(CRITICAL, "technical", "note_dir", n.b, _note_s(n), f"Invalid cut direction {n.d}.", "Set to a dot note.", True)
        key = (round(n.b, 4), n.x, n.y)
        if key in seen:
            add(CRITICAL, "technical", "note_dup", n.b, _note_s(n), "Two notes occupy the same position at the same time.", "Remove/move the duplicate.", True)
        seen[key] = n
        if end_beat is not None and n.b > end_beat:
            add(CRITICAL, "technical", "note_after_audio", n.b, _note_s(n), "Note occurs after the audio ends.", "Remove the note.", True)
    for w in dm.walls:
        bad = (not _fin(w.b) or w.b < 0 or not _fin(w.d) or w.d <= 0 or w.w < 1 or not (1 <= w.h <= 5)
               or not (0 <= w.y <= 2) or not (0 <= w.x <= 3))
        if bad:
            add(CRITICAL, "technical", "wall_dims", w.b if _fin(w.b) else 0, "Wall", "Wall has invalid position, size or duration.", "Remove the wall.", True)
        elif w.x + w.w > 4:
            add(WARNING, "technical", "wall_extent", w.b, "Wall", "Wall extends beyond the playfield.", "Reduce its width.", True)
        if end_beat is not None and _fin(w.b) and w.b > end_beat:
            add(CRITICAL, "technical", "wall_after_audio", w.b, "Wall", "Wall starts after the audio ends.", "Remove the wall.", True)
    note_keys = {(round(n.b, 4), n.c, n.x, n.y) for n in dm.notes}
    for a in dm.arcs:
        ok = (_fin(a.b) and _fin(a.tb) and a.tb > a.b and a.c in (0, 1) and 0 <= a.x <= 3 and 0 <= a.tx <= 3
              and 0 <= a.y <= 2 and 0 <= a.ty <= 2 and 0 <= a.d <= 8 and 0 <= a.tc <= 8 and a.m in (0, 1, 2))
        if not ok:
            add(CRITICAL, "technical", "arc_invalid", a.b if _fin(a.b) else 0, "Arc", "Arc has invalid fields (tail must come after head).", "Remove the arc.", True)
        elif (round(a.b, 4), a.c, a.x, a.y) not in note_keys or (round(a.tb, 4), a.c, a.tx, a.ty) not in note_keys:
            add(WARNING, "technical", "arc_orphan", a.b, "Arc", "Arc head or tail is not attached to a matching note.", "Remove the arc.", True)
    for c in dm.chains:
        ok = (_fin(c.b) and _fin(c.tb) and c.tb > c.b and c.c in (0, 1) and 0 <= c.x <= 3 and 0 <= c.y <= 2
              and 0 <= c.tx <= 3 and 0 <= c.ty <= 2 and 0 <= c.d <= 8 and c.sc >= 1 and _fin(c.s) and c.s > 0)
        if not ok:
            add(CRITICAL, "technical", "chain_invalid", c.b if _fin(c.b) else 0, "Chain", "Chain has invalid fields (squish 0 crashes the game).", "Remove the chain.", True)
        elif (round(c.b, 4), c.c, c.x, c.y) not in note_keys:
            add(WARNING, "technical", "chain_orphan", c.b, "Chain", "Chain head is not attached to a matching note.", "Remove the chain.", True)
    for e in dm.lights:
        if e.et not in VALID_TYPES or not _fin(e.b) or e.b < 0:
            add(CRITICAL, "technical", "light_type", e.b if _fin(e.b) else 0, f"Light event type {e.et}", "Unsupported or invalid lighting event.", "Remove the event.", True)
        elif e.et in LIGHT_TYPES and not (0 <= e.i <= 12):
            add(CRITICAL, "technical", "light_value", e.b, f"Light event type {e.et}", f"Invalid light value {e.i}.", "Remove the event.", True)
        elif e.f < 0:
            add(WARNING, "technical", "light_float", e.b, "Light event", "Negative brightness.", "Set brightness to 0.", True)

    # --------------------------------------------------------------- timing
    for n in dm.notes:
        if _fin(n.b) and abs(n.b * 48 - round(n.b * 48)) > 0.02:
            add(WARNING, "timing", "off_grid", n.b, _note_s(n), "Note is not on a standard beat subdivision (1/16 or 1/12).", "Snap to the nearest subdivision.", True)
    if analysis is not None:
        if getattr(analysis, "confidence", 1.0) < 0.5:
            add(WARNING, "timing", "low_confidence", 0, "Beat grid", "Tempo/offset confidence is low (estimate).", "Review the beat grid with the metronome before exporting.")
        if getattr(analysis, "drift_ms", 0) > 20 and not getattr(analysis, "is_variable", False):
            add(WARNING, "timing", "drift", 0, "Beat grid", f"Constant grid drifts up to {analysis.drift_ms:.0f} ms against the audio.", "Check start/middle/end alignment; consider a tempo map.")
        if dm.notes and hasattr(analysis, "curve_at"):
            silent = 0
            for n in dm.notes:
                st = float(tm.beat_to_source_time(n.b))
                if analysis.curve_at("energy", st) < 0.02:
                    silent += 1
                    if silent <= 5:
                        add(SUGGESTION, "timing", "silence", n.b, _note_s(n), "Note falls in a near-silent passage.", "Consider removing it for an intentional rest.")

    # ------------------------------------------------------------- gameplay
    notes = sorted([n for n in dm.notes if n.c in (0, 1) and 0 <= n.d <= 8], key=lambda n: (n.b, n.c))
    by_b: dict[float, list[Note]] = {}
    for n in notes:
        by_b.setdefault(round(n.b, 4), []).append(n)
    for hand in (LEFT_HAND, RIGHT_HAND):
        lst = [n for n in notes if n.c == hand]
        cross_run = 0
        for i, n in enumerate(lst):
            if (hand == LEFT_HAND and n.x >= 2) or (hand == RIGHT_HAND and n.x <= 1):
                cross_run += 1
                if cross_run == 4:
                    add(WARNING, "gameplay", "crossover_run", n.b, _note_s(n), "Extended crossover sequence.", "Return the hand to its side sooner.")
            else:
                cross_run = 0
            if i == 0:
                continue
            p = lst[i - 1]
            gap = float(tm.beat_to_time(n.b) - tm.beat_to_time(p.b))
            gap_b = n.b - p.b
            if gap < 1e-6:
                continue
            if gap < dp.min_hand_gap * 0.7:
                add(WARNING, "gameplay", "too_fast", n.b, _note_s(n), f"Same hand swings again after only {gap * 1000:.0f} ms.", "Remove or move to the other hand.", True)
            reset_ok = gap >= max(1.2, 3 * tm.seconds_per_beat(n.b))
            pp, np_ = parity_of(p.d, hand), parity_of(n.d, hand)
            if pp is not None and np_ is not None and pp == np_ and not reset_ok:
                add(WARNING, "gameplay", "parity", n.b, _note_s(n), "Parity break: two forehands/backhands in a row without time to reset.", "Flip the cut direction.", True)
            else:
                dev = angle_change(p.d, n.d)
                if dev is not None and not reset_ok and dev > max_deviation_for_gap(gap, gap_b):
                    add(WARNING, "gameplay", "flow_angle", n.b, _note_s(n), f"Awkward transition ({180 - dev:.0f}° swing change) for the available time.", "Use a more opposite direction.", True)
            if gap < 0.3 and abs(n.x - p.x) + abs(n.y - p.y) >= 4:
                add(WARNING, "gameplay", "reach", n.b, _note_s(n), "Large hand travel in a short time.", "Move the note closer to the previous one.", True)
    for b, grp in by_b.items():
        for n in grp:
            if is_vision_block(n.x, n.y):
                add(WARNING, "gameplay", "vision", n.b, _note_s(n), "Centre-middle note can block vision.", "Move to an outer lane or another row.", True)
        reds = [n for n in grp if n.c == 0]
        blues = [n for n in grp if n.c == 1]
        if reds and blues:
            r, bl = reds[0], blues[0]
            if r.x > bl.x and r.y == bl.y:
                add(WARNING, "gameplay", "crossed_double", r.b, "Double", "Double with crossed hands.", "Swap lanes.", True)
            if r.y == bl.y and abs(r.x - bl.x) == 1 and r.d == DOWN_RIGHT and bl.d == DOWN_LEFT:
                add(WARNING, "gameplay", "handclap", r.b, "Double", "Inward diagonal double – sabers may collide.", "Use straight or outward diagonals.", True)
            if r.y == bl.y and abs(r.x - bl.x) == 1 and r.d == UP_RIGHT and bl.d == UP_LEFT:
                add(WARNING, "gameplay", "handclap", r.b, "Double", "Inward diagonal double – sabers may collide.", "Use straight or outward diagonals.", True)
    # density
    if notes:
        t = np.asarray(tm.beat_to_time(np.array([n.b for n in notes])))
        avg = len(notes) / max(1.0, t[-1] - t[0])
        cap = dp.base_nps * DENSITY_FACTOR.get(int(settings.density), 1.0) * 2.4
        j = 0
        flagged = -1e9
        for i in range(len(t)):
            while t[i] - t[j] > 2.0:
                j += 1
            nps = (i - j + 1) / 2.0
            if nps > max(cap, avg * 2.4) and t[i] - flagged > 4:
                add(WARNING, "gameplay", "density_spike", notes[i].b, "Density", f"Density spike: {nps:.1f} notes/s (average {avg:.1f}).", "Thin this passage.", False)
                flagged = t[i]
        L = sum(1 for n in notes if n.c == 0)
        R = len(notes) - L
        if len(notes) > 40 and abs(L - R) / len(notes) > 0.2:
            add(WARNING, "gameplay", "imbalance", 0, "Hands", f"Left/right imbalance: {L} red vs {R} blue notes.", "Regenerate or rebalance patterns.")
        # recovery: long fast streams
        run = 0
        for i in range(1, len(t)):
            run = run + 1 if t[i] - t[i - 1] < 0.17 else 0
            if run == 24:
                add(WARNING, "gameplay", "no_recovery", notes[i].b, "Stream", "Long fast stream without recovery.", "Insert a rest.")
    # walls
    walls = sorted(dm.walls, key=lambda w: w.b)
    for w in walls:
        lanes = set(range(w.x, w.x + w.w))
        rows = set(range(w.y, min(3, w.y + w.h)))
        for n in notes:
            if n.b < w.b - 0.01:
                continue
            if n.b > w.b + w.d:
                break
            if n.x in lanes and n.y in rows:
                add(WARNING, "gameplay", "wall_note", n.b, _note_s(n), "Note is inside a wall.", "Shorten or move the wall.", True)
                break
        if float(tm.beat_to_time(w.b)) < 1.5:
            add(WARNING, "gameplay", "wall_early", w.b, "Wall", "Wall appears in the first 1.5 s – little reaction time.", "Remove or delay the wall.", True)
        if w.y >= 1 and w.w >= 3 and float(tm.beat_to_time(w.b + w.d) - tm.beat_to_time(w.b)) > 2.5:
            add(WARNING, "gameplay", "long_crouch", w.b, "Wall", "Extended crouch wall.", "Shorten the crouch section.", True)
    # unavoidable walls: lanes 1 and 2 blocked (full height) or crouch + centre wall
    for i, a in enumerate(walls):
        for b2 in walls[i + 1 :]:
            if b2.b >= a.b + a.d:
                break
            lanes = set(range(a.x, a.x + a.w)) | set(range(b2.x, b2.x + b2.w))
            full_a, full_b = a.y == 0 and a.h >= 3, b2.y == 0 and b2.h >= 3
            if full_a and full_b and {1, 2} <= lanes:
                add(CRITICAL, "gameplay", "wall_unavoidable", b2.b, "Wall", "Walls block both centre lanes at once – unavoidable.", "Remove one of the walls.", True)
    for w in walls:
        if w.y == 0 and w.h >= 3 and {1, 2} <= set(range(w.x, w.x + w.w)):
            add(CRITICAL, "gameplay", "wall_unavoidable", w.b, "Wall", "Full-height wall covers both centre lanes – unavoidable.", "Make it narrower.", True)
    # lighting
    if dm.lights and settings.reduced_flashing:
        peak = flashes_per_second_peak(dm.lights, tm)
        if peak > 3:
            add(WARNING, "gameplay", "flashing", 0, "Lighting", f"Up to {peak:.0f} flashes per second despite reduced-flashing mode.", "Regenerate lighting.", False)
    issues.sort(key=lambda i: ({CRITICAL: 0, WARNING: 1, SUGGESTION: 2}[i.severity], i.beat))
    return issues


# ----------------------------------------------------------------- repairs
def repair_flow(dm: DifficultyMap, tm: TimingModel, settings: MappingSettings, editable: Callable[[float], bool] = lambda b: True) -> int:
    """Fix parity / flow / speed problems. Returns number of changes.

    Repair order (per the design): 1) adjust cut direction, 2) adjust
    position, 3) swap hand where the other hand is free, 4) remove the note.
    Only notes for which ``editable(beat)`` is true are modified.
    """
    dp = DIFFICULTY_PARAMS.get(settings.difficulty, DIFFICULTY_PARAMS["Expert"])
    changes = 0
    remove: set[int] = set()
    by_b: dict[float, list[Note]] = {}
    for n in dm.notes:
        by_b.setdefault(round(n.b, 4), []).append(n)
    for _pass in range(2):
        for hand in (LEFT_HAND, RIGHT_HAND):
            lst = sorted([n for n in dm.notes if n.c == hand and id(n) not in remove], key=lambda n: n.b)
            prev = None
            expected = FOREHAND
            for n in lst:
                if prev is None:
                    prev = n
                    p0 = parity_of(n.d, hand)
                    expected = flip(p0) if p0 else FOREHAND
                    continue
                gap = float(tm.beat_to_time(n.b) - tm.beat_to_time(prev.b))
                gap_b = n.b - prev.b
                reset_ok = gap >= max(1.2, 3 * tm.seconds_per_beat(n.b))
                if gap < dp.min_hand_gap * 0.7 and editable(n.b):
                    # repair 3: give it to the other hand if that hand is free and side is fine
                    other = [m for m in dm.notes if m.c == 1 - hand and id(m) not in remove]
                    t_n = float(tm.beat_to_time(n.b))
                    free = all(abs(float(tm.beat_to_time(m.b)) - t_n) >= dp.min_hand_gap for m in other)
                    if free and not any(m.c != hand for m in by_b.get(round(n.b, 4), [])):
                        n.c = 1 - hand
                        n.x = 3 - n.x if (n.c == RIGHT_HAND and n.x <= 1) or (n.c == LEFT_HAND and n.x >= 2) else n.x
                        n.d = direction_for(n.c, FOREHAND, "straight")
                    else:
                        remove.add(id(n))  # repair 4
                    changes += 1
                    continue
                if n.d == DOT:
                    expected = flip(expected)
                    prev = n
                    continue
                par = parity_of(n.d, hand)
                dev = angle_change(prev.d, n.d) if prev.d != DOT else None
                allowed = max_deviation_for_gap(gap, gap_b)
                ok = reset_ok or ((par == expected) and (dev is None or dev <= allowed))
                if not ok and editable(n.b):
                    partner = [m for m in by_b.get(round(n.b, 4), []) if m is not n and m.c != hand]
                    styles = ("straight", "diag_out") if partner else ("straight", "diag_in", "diag_out", "horiz")
                    best = None
                    for st in styles:
                        if st == "horiz" and not dp.allow_horizontal:
                            continue
                        d2 = direction_for(hand, expected, st)
                        dv = angle_change(prev.d, d2) if prev.d != DOT else 0.0
                        dv = 0.0 if dv is None else dv
                        if best is None or dv < best[0]:
                            best = (dv, d2)
                    if best is not None:
                        n.d = best[1]
                        changes += 1
                        par = expected
                        if best[0] > allowed and gap < 0.35:
                            remove.add(id(n))
                            continue
                    # repair 2: position – horizontal arrows read better in the middle/outer rows
                    if is_vision_block(n.x, n.y):
                        n.x = 0 if hand == LEFT_HAND else 3
                p_now = parity_of(n.d, hand)
                expected = flip(p_now if p_now else expected)
                prev = n
    if remove:
        dm.notes = [n for n in dm.notes if id(n) not in remove]
    return changes + len(remove)


def autofix(dm: DifficultyMap, tm: TimingModel, settings: MappingSettings | None = None, audio_duration: float | None = None,
            editable: Callable[[float], bool] = lambda b: True) -> int:
    """Apply all automatic fixes. Returns the number of changes made."""
    settings = settings or (MappingSettings.from_dict(dm.settings) if dm.settings else MappingSettings(difficulty=dm.difficulty))
    changes = 0
    end_beat = tm.time_to_beat(audio_duration) if audio_duration else None
    # technical
    good = []
    seen = set()
    for n in dm.notes:
        if _fin(n.b) and not editable(n.b):
            good.append(n)
            continue
        if not _fin(n.b) or n.b < 0 or n.c not in (0, 1) or (end_beat is not None and n.b > end_beat):
            changes += 1
            continue
        n.x, n.y = int(min(3, max(0, n.x))), int(min(2, max(0, n.y)))
        if not (0 <= n.d <= 8):
            n.d = DOT
            changes += 1
        if abs(n.b * 48 - round(n.b * 48)) > 0.02:
            from ..core.timing import quantize_beat

            n.b = quantize_beat(n.b, (4, 3))[0]
            changes += 1
        key = (round(n.b, 4), n.x, n.y)
        if key in seen:
            changes += 1
            continue
        seen.add(key)
        good.append(n)
    dm.notes = good
    changes += repair_flow(dm, tm, settings, editable)
    # vision blocks & doubles
    by_b: dict[float, list[Note]] = {}
    for n in dm.notes:
        by_b.setdefault(round(n.b, 4), []).append(n)
    for b, grp in by_b.items():
        if not editable(b):
            continue
        for n in grp:
            if is_vision_block(n.x, n.y):
                tx = 0 if n.c == 0 else 3
                if all((m.x, m.y) != (tx, n.y) for m in grp if m is not n):
                    n.x = tx
                else:
                    n.y = 0 if all((m.x, m.y) != (n.x, 0) for m in grp if m is not n) else 2
                changes += 1
        reds = [n for n in grp if n.c == 0]
        blues = [n for n in grp if n.c == 1]
        if reds and blues:
            r, bl = reds[0], blues[0]
            if r.x > bl.x and r.y == bl.y:
                r.x, bl.x = bl.x, r.x
                changes += 1
            if r.y == bl.y and abs(r.x - bl.x) == 1 and {r.d, bl.d} in ({DOWN_RIGHT, DOWN_LEFT}, {UP_RIGHT, UP_LEFT}):
                if r.d == DOWN_RIGHT and bl.d == DOWN_LEFT:
                    r.d, bl.d = DOWN_LEFT, DOWN_RIGHT
                    changes += 1
                elif r.d == UP_RIGHT and bl.d == UP_LEFT:
                    r.d, bl.d = UP_LEFT, UP_RIGHT
                    changes += 1
    # reach
    for hand in (0, 1):
        lst = sorted([n for n in dm.notes if n.c == hand], key=lambda n: n.b)
        for p, n in zip(lst[:-1], lst[1:]):
            if not editable(n.b):
                continue
            gap = float(tm.beat_to_time(n.b) - tm.beat_to_time(p.b))
            if gap < 0.3 and abs(n.x - p.x) + abs(n.y - p.y) >= 4:
                n.y = p.y
                if is_vision_block(n.x, n.y):
                    n.x = p.x
                changes += 1
    # orphans
    keys = {(round(n.b, 4), n.c, n.x, n.y) for n in dm.notes}
    na = [a for a in dm.arcs if (round(a.b, 4), a.c, a.x, a.y) in keys and (round(a.tb, 4), a.c, a.tx, a.ty) in keys and a.tb > a.b]
    # arcs: keep head/tail directions in sync with notes after direction repairs
    nmap = {(round(n.b, 4), n.c, n.x, n.y): n for n in dm.notes}
    for a in na:
        a.d = nmap[(round(a.b, 4), a.c, a.x, a.y)].d
        a.tc = nmap[(round(a.tb, 4), a.c, a.tx, a.ty)].d
    changes += len(dm.arcs) - len(na)
    dm.arcs = na
    nc = []
    for c in dm.chains:
        n = nmap.get((round(c.b, 4), c.c, c.x, c.y))
        if n is None or c.s <= 0 or c.tb <= c.b:
            changes += 1
            continue
        if c.d != n.d:
            from ..mapping.arcs_chains import chain_tail

            tail = chain_tail(n)
            if tail is None:
                changes += 1
                continue
            c.d, (c.tx, c.ty) = n.d, tail
            changes += 1
        nc.append(c)
    dm.chains = nc
    # walls
    notes = sorted(dm.notes, key=lambda n: n.b)
    kept: list[Wall] = []
    for w in sorted(dm.walls, key=lambda w: w.b):
        if not editable(w.b):
            kept.append(w)
            continue
        if not (_fin(w.b) and w.b >= 0 and _fin(w.d) and w.d > 0 and w.w >= 1 and 1 <= w.h <= 5 and 0 <= w.x <= 3 and 0 <= w.y <= 2):
            changes += 1
            continue
        if end_beat is not None and w.b > end_beat:
            changes += 1
            continue
        if float(tm.beat_to_time(w.b)) < 1.5:
            changes += 1
            continue
        w.w = min(w.w, 4 - w.x)
        lanes, rows = set(range(w.x, w.x + w.w)), set(range(w.y, min(3, w.y + w.h)))
        if w.y == 0 and w.h >= 3 and {1, 2} <= lanes:
            changes += 1
            continue
        conflict = [n for n in notes if w.b - 0.01 <= n.b <= w.b + w.d and n.x in lanes and n.y in rows]
        if conflict:
            first = conflict[0].b
            if first - w.b >= 0.5:
                w.d = round(first - w.b - 0.25, 4)
                changes += 1
            else:
                changes += 1
                continue
        if w.y >= 1 and w.w >= 3:
            maxd = float(tm.time_to_beat(tm.beat_to_time(w.b) + 2.5) - w.b)
            if w.d > maxd:
                w.d = round(maxd, 4)
                changes += 1
        clash = False
        for k in kept:
            if k.b < w.b + w.d and w.b < k.b + k.d:
                ln = set(range(k.x, k.x + k.w)) | lanes
                if k.y == 0 and w.y == 0 and k.h >= 3 and w.h >= 3 and {1, 2} <= ln:
                    clash = True
        if clash:
            changes += 1
            continue
        kept.append(w)
    dm.walls = kept
    # lights
    nl = [e for e in dm.lights if e.et in VALID_TYPES and _fin(e.b) and e.b >= 0 and (e.et not in LIGHT_TYPES or 0 <= e.i <= 12)]
    changes += len(dm.lights) - len(nl)
    for e in nl:
        if e.f < 0:
            e.f = 0.0
    dm.lights = nl
    dm.sort()
    return changes


def summarize(issues: list[Issue]) -> dict:
    return {
        "critical": sum(1 for i in issues if i.severity == CRITICAL),
        "warning": sum(1 for i in issues if i.severity == WARNING),
        "suggestion": sum(1 for i in issues if i.severity == SUGGESTION),
    }


def status_text(issues: list[Issue]) -> str:
    s = summarize(issues)
    if s["critical"]:
        return f"Blocked: {s['critical']} critical error(s)"
    if s["warning"]:
        return f"Valid with {s['warning']} warning(s) – review recommended"
    return "Passed automated checks (in-game playtest still required)"
