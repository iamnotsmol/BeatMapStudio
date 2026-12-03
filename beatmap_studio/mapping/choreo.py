"""State-aware choreography: turns rhythm events into colour notes.

Both hands are tracked independently (parity, last direction, position,
time). Patterns are chosen per phrase by a weighted, seeded selection that
checks timing feasibility, energy/density suitability, difficulty, style
preference, repetition and the previous pattern. Each step is realised
against the current hand state with flow repairs (direction alternatives,
position adjustments, hand reassignment) applied *during* generation.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..core.models import DOT, Note, Section
from ..core.timing import TimingModel
from .config import DifficultyParams, MappingSettings, StyleParams
from .flow import (
    BACKHAND, FOREHAND, LEFT_HAND, RIGHT_HAND, angle_change, direction_for, flip, is_vision_block,
    max_deviation_for_gap, parity_of,
)
from .patterns import PATTERNS, Pattern, Step
from .rhythm import RhythmEvent


@dataclass
class HandState:
    hand: int
    next_parity: str = FOREHAND
    last_dir: int | None = None
    last_time: float = -10.0
    last_beat: float = -10.0
    x: int = 1
    y: int = 0

    def gap(self, t: float) -> float:
        return t - self.last_time


@dataclass
class ChoreoResult:
    notes: list[Note] = field(default_factory=list)
    pattern_log: list[tuple[float, str]] = field(default_factory=list)
    skipped: int = 0


class Choreographer:
    def __init__(
        self,
        tm: TimingModel,
        dp: DifficultyParams,
        sp: StyleParams,
        settings: MappingSettings,
        sections: list[Section],
        rng: np.random.Generator,
        preference: dict | None = None,
    ):
        self.tm, self.dp, self.sp, self.settings = tm, dp, sp, settings
        self.sections = sections
        self.rng = rng
        self.pref = preference or {}
        self.hands = [HandState(LEFT_HAND, x=1), HandState(RIGHT_HAND, x=2)]
        self.last_single = RIGHT_HAND  # so the first single note is left... then right
        self.recent_patterns: list[str] = []
        self.cluster_patterns: dict[int, list[str]] = {}
        self.notes: list[Note] = []

    # ------------------------------------------------------------ state init
    def init_from_notes(self, notes: list[Note]) -> None:
        """Initialise hand states from notes that precede a regenerated region."""
        for n in sorted(notes, key=lambda n: n.b):
            if n.c not in (0, 1):
                continue
            h = self.hands[n.c]
            par = parity_of(n.d, n.c)
            par = par if par is not None else h.next_parity
            h.next_parity = flip(par)
            h.last_dir = n.d if n.d != DOT else (1 if par == FOREHAND else 0)
            h.last_time = float(self.tm.beat_to_time(n.b))
            h.last_beat = n.b
            h.x, h.y = n.x, n.y
        if notes:
            last = max(notes, key=lambda n: n.b)
            self.last_single = last.c

    # ------------------------------------------------------- pattern choice
    def _allowed(self, p: Pattern) -> bool:
        limit = min(self.dp.max_complexity + self.sp.complexity_bonus, int(self.settings.pattern_complexity) + 1)
        if p.difficulty > max(1, limit):
            return False
        if "crossover" in p.tags and not (self.settings.crossovers and self.dp.allow_crossover):
            return False
        if "horizontal" in p.tags and not self.dp.allow_horizontal:
            return False
        return True

    def _choose(self, upcoming: list[RhythmEvent], sec: Section) -> Pattern:
        names, weights = [], []
        times = [e.time for e in upcoming]
        gaps = np.diff(times) if len(times) > 1 else np.array([1.0])
        span = (times[-1] - times[0]) if len(times) > 1 else 1.0
        local_eps = (len(times) - 1) / span if span > 0 else 1.0
        melodic = float(np.mean([e.melodic for e in upcoming])) if upcoming else 0.0
        equal_parity = self.hands[0].next_parity == self.hands[1].next_parity
        for p in PATTERNS.values():
            if not self._allowed(p):
                continue
            n = min(len(p), len(upcoming))
            if n >= 2 and gaps[: n - 1].min() < p.min_gap:
                continue
            if p.entry_hand == "both" and not (upcoming and upcoming[0].double and equal_parity):
                continue
            w = self.sp.pattern_weights.get(p.name, 1.0) * self.pref.get(p.name, 1.0)
            w *= 1.0 if p.energy[0] <= sec.energy <= p.energy[1] else 0.3
            w *= 1.0 if p.density[0] <= local_eps <= p.density[1] else 0.25
            if "arc" in p.tags or "melodic" in p.tags:
                w *= 0.5 + 2 * melodic
            if "rest" in p.tags and sec.label not in ("Intro", "Outro", "Breakdown", "Bridge", "Verse"):
                w *= 0.4
            if self.recent_patterns and self.recent_patterns[-1] == p.name:
                w *= 0.35
            elif p.name in self.recent_patterns[-3:]:
                w *= 0.7
            if w > 0:
                names.append(p.name)
                weights.append(w)
        if not names:
            return PATTERNS["alt_stream"]
        w = np.array(weights)
        return PATTERNS[names[int(self.rng.choice(len(names), p=w / w.sum()))]]

    # ----------------------------------------------------------- realising
    def run(self, events: list[RhythmEvent]) -> ChoreoResult:
        out = ChoreoResult()
        i = 0
        cur_section = -1
        queue: list[str] = []
        sec_patterns: list[str] = []
        n_events = len(events)
        while i < n_events:
            ev = events[i]
            if ev.section != cur_section:
                if cur_section >= 0 and sec_patterns:
                    cl = self.sections[cur_section].cluster
                    self.cluster_patterns.setdefault(cl, sec_patterns)
                cur_section = ev.section
                sec = self.sections[cur_section]
                queue = list(self.cluster_patterns.get(sec.cluster, []))
                # controlled variation on repeats
                if queue and self.rng.random() < 0.5:
                    k = int(self.rng.integers(len(queue)))
                    queue[k] = ""
                sec_patterns = []
            sec = self.sections[cur_section]
            upcoming = [e for e in events[i : i + 6] if e.section == cur_section] or [ev]
            name = queue.pop(0) if queue else ""
            pat = PATTERNS.get(name)
            if pat is None or not self._allowed(pat) or not self._feasible(pat, upcoming):
                pat = self._choose(upcoming, sec)
            sec_patterns.append(pat.name)
            self.recent_patterns.append(pat.name)
            out.pattern_log.append((ev.beat, pat.name))
            mirror = bool(self.rng.random() < 0.5) and "mirror" in pat.variations
            for step in pat.steps:
                if i >= n_events or events[i].section != cur_section:
                    break
                placed = self._realise(events[i], step, pat, sec, mirror)
                if not placed:
                    out.skipped += 1
                i += 1
        out.notes = sorted(self.notes, key=lambda n: (n.b, n.c))
        return out

    def _feasible(self, p: Pattern, upcoming: list[RhythmEvent]) -> bool:
        n = min(len(p), len(upcoming))
        if n < 2:
            return True
        gaps = np.diff([e.time for e in upcoming[:n]])
        return gaps.min() >= p.min_gap

    def _pick_hand(self, ev: RhythmEvent, step: Step, pat: Pattern, mirror: bool) -> list[int]:
        t = ev.time
        L, R = self.hands
        mg = self.dp.min_hand_gap
        both_ok = L.gap(t) >= mg and R.gap(t) >= mg and L.next_parity == R.next_parity
        want_double = step.hand == "both" or (ev.double and self.rng.random() < 0.6 * self.sp.double_mult * self.pref.get("_double_mult", 1.0))
        if want_double and both_ok:
            return [LEFT_HAND, RIGHT_HAND]
        if step.hand == "same":
            h = self.last_single
            need = max(mg, pat.min_same_hand_gap)
            if self.hands[h].gap(t) < need:
                h = 1 - h
        elif step.hand in ("L", "R"):
            h = LEFT_HAND if step.hand == "L" else RIGHT_HAND
            if mirror:
                h = 1 - h
        else:
            h = 1 - self.last_single
            # after a double, continue with the hand that has rested longest
            if L.last_time == R.last_time:
                h = LEFT_HAND if self.rng.random() < 0.5 else RIGHT_HAND
        if self.hands[h].gap(t) < mg:
            h = 1 - h
            if self.hands[h].gap(t) < mg:
                return []
        return [h]

    def _angle_style(self, step: Step, parity: str, gap: float) -> str:
        diag_p = min(1.0, self.dp.diag_rate * self.sp.diag_mult * self.pref.get("_diag_mult", 1.0))
        ang = step.ang
        if ang == "horiz":
            if not self.dp.allow_horizontal or gap < 0.3:
                ang = "flow"
            else:
                return "horiz"
        if ang == "flow":
            ang = "diag_in" if parity == FOREHAND else "diag_out"
        elif ang == "pendulum":
            ang = "diag_out" if parity == FOREHAND else "diag_in"
        if ang in ("diag_in", "diag_out") and self.rng.random() > diag_p:
            ang = "straight"
        return ang

    def _lane(self, hand: int, step: Step, gap_other: float, gap: float) -> int:
        inner = 1 if hand == LEFT_HAND else 2
        outer = 0 if hand == LEFT_HAND else 3
        lane = step.lane
        if lane == "cross":
            ok = (self.settings.crossovers and self.dp.allow_crossover and gap >= 0.45 and gap_other >= 0.45
                  and self.rng.random() < max(0.25, self.sp.crossover_rate * 10))
            if ok:
                return 2 if hand == LEFT_HAND else 1
            lane = "home"
        if lane == "inner":
            return inner
        if lane == "outer":
            return outer
        return outer if self.rng.random() < (self.sp.wide * 0.6 + 0.1) * self.pref.get("_wide_mult", 1.0) else inner

    def _row(self, step: Step, parity: str, x: int) -> int:
        top = self.dp.top_row_rate * (1 + self.sp.wide) * self.pref.get("_top_mult", 1.0)
        r = step.row
        if r == "low":
            return 0
        if r == "high":
            return 2 if self.dp.top_row_rate > 0.06 else 0
        if r == "mid":
            return 1
        if r == "swing":
            return 2 if parity == FOREHAND and self.dp.top_row_rate > 0.06 else 0
        u = self.rng.random()
        if parity == FOREHAND:
            return 2 if u < top * 0.6 else 0
        if u < top:
            return 2
        if u < top + 0.25 and x in (0, 3) and self.dp.name not in ("Easy",):
            return 1
        return 0

    def _realise(self, ev: RhythmEvent, step: Step, pat: Pattern, sec: Section, mirror: bool) -> bool:
        hands = self._pick_hand(ev, step, pat, mirror)
        if not hands:
            return False
        t = ev.time
        double = len(hands) == 2
        placed: list[Note] = []
        for h in hands:
            st = self.hands[h]
            gap = st.gap(t)
            gap_b = ev.beat - st.last_beat
            # long rest -> natural reset to a downswing
            if gap >= max(1.2, 3 * self.tm.seconds_per_beat(ev.beat)):
                st.next_parity = FOREHAND
            parity = st.next_parity
            ang = self._angle_style(step, parity, gap)
            if double and ang in ("diag_in", "horiz"):
                ang = "diag_out" if self.rng.random() < self.dp.diag_rate else "straight"
            if self.dp.name == "Easy" and ang not in ("straight",):
                ang = "straight"
            d = direction_for(h, parity, ang)
            # flow repair 1: direction alternatives
            if st.last_dir is not None and d != DOT:
                allowed = max_deviation_for_gap(gap, gap_b)
                dev = angle_change(st.last_dir, d)
                if dev is not None and dev > allowed:
                    best = None
                    for alt in ("straight", "diag_in", "diag_out"):
                        if double and alt == "diag_in":
                            continue
                        dd = direction_for(h, parity, alt)
                        dv = angle_change(st.last_dir, dd)
                        if dv is not None and (best is None or dv < best[0]):
                            best = (dv, dd)
                    if best is not None:
                        d = best[1]
            other = self.hands[1 - h]
            x = self._lane(h, step, other.gap(t), gap)
            if double:
                x = (1 if h == LEFT_HAND else 2) if self.rng.random() > self.sp.wide else (0 if h == LEFT_HAND else 3)
            y = self._row(step, parity, x)
            if ang == "horiz" and y == 0 and x in (0, 3) and self.rng.random() < 0.5:
                y = 1
            # repair 2: position fixes
            if is_vision_block(x, y):
                x = 0 if h == LEFT_HAND else 3
            if gap < 0.4 and abs(x - st.x) + abs(y - st.y) >= 4:
                y = st.y if abs(st.y - y) > 1 else y
                x = st.x if abs(st.x - x) > 1 else x
                if is_vision_block(x, y):
                    y = 0
            # avoid sharing a cell with / crossing the other hand at close timing
            if other.gap(t) < 0.3 or double:
                if (x, y) == (other.x, other.y) and other.last_time > -1:
                    x = 0 if h == LEFT_HAND else 3
                cross = (h == LEFT_HAND and x > other.x) or (h == RIGHT_HAND and x < other.x)
                if cross and other.gap(t) < 0.25:
                    x = 1 if h == LEFT_HAND else 2
                    if (x, y) == (other.x, other.y):
                        x = 0 if h == LEFT_HAND else 3
            # downward note on bottom row pointing down is fine; an upward note in the top row pointing
            # up after a long upward travel is also fine – no further constraint here.
            note = Note(b=round(ev.beat, 6), x=int(x), y=int(y), c=h, d=int(d), tag=pat.name)
            placed.append(note)
        if double:
            a, b = placed
            if a.y != b.y:
                b.y = a.y
            if a.x >= b.x:
                a.x, b.x = 1, 2
            if is_vision_block(a.x, a.y) or is_vision_block(b.x, b.y):
                a.y = b.y = 0
        for note in placed:
            st = self.hands[note.c]
            par = parity_of(note.d, note.c) or st.next_parity
            st.next_parity = flip(par)
            st.last_dir = note.d
            st.last_time = t
            st.last_beat = ev.beat
            st.x, st.y = note.x, note.y
            self.notes.append(note)
        if not double:
            self.last_single = placed[0].c
        return True
