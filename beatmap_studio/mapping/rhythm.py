"""Rhythm selection: which musical moments become swings.

The engine follows the dominant rhythm instead of mapping every detectable
sound:

* onsets are quantised to the difficulty's allowed subdivisions; onsets that
  do not fit the grid (> 30 ms off) are ignored;
* each grid slot gets a salience from the onset type (kick > snare > other >
  melodic > hi-hat), its strength and metric position (downbeat > beat >
  half-beat > quarter/triplet);
* every section gets an event budget from difficulty x density x section
  energy x section role; slots are chosen greedily by salience subject to
  minimum spacing;
* repeated sections (same structure cluster) reuse the rhythm of the first
  occurrence so choruses feel the same; the final chorus gets extra accents;
* a rolling 2-second window caps local density to avoid difficulty spikes.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..audio.analysis import AnalysisResult
from ..core.models import Section
from ..core.timing import TimingModel
from .config import DENSITY_FACTOR, SECTION_DENSITY, DifficultyParams, MappingSettings, StyleParams

KIND_WEIGHT = {"kick": 1.0, "snare": 0.95, "other": 0.7, "melodic": 0.6, "hihat": 0.35}


@dataclass
class RhythmEvent:
    beat: float
    time: float  # map time
    salience: float
    kind: str
    section: int
    double: bool = False
    fill: int = 0  # number of extra onsets shortly after (drum fill indicator)
    melodic: float = 0.0  # harmonic ratio around the event
    rel: float = 0.0  # beat offset from the start of its section


def metric_weight(beat: float, tm: TimingModel) -> float:
    frac = beat - np.floor(beat + 1e-9)
    if frac < 1e-6:
        return 1.15 if tm.is_downbeat(beat) else 1.0
    if abs(frac - 0.5) < 1e-6:
        return 0.8
    if abs(frac - 0.25) < 1e-6 or abs(frac - 0.75) < 1e-6:
        return 0.55
    if min(abs(frac - 1 / 3), abs(frac - 2 / 3)) < 1e-6:
        return 0.5
    return 0.35


def _slots(res: AnalysisResult, tm: TimingModel, subdivisions: tuple[int, ...]) -> dict[float, dict]:
    slots: dict[float, dict] = {}
    straight = [s for s in subdivisions if s in (1, 2, 4, 8)]
    trip = [s for s in subdivisions if s in (3, 6)]
    onset_beats = tm.source_time_to_beat(np.array([o.t for o in res.onsets])) if res.onsets else np.array([])
    for o, b in zip(res.onsets, np.atleast_1d(onset_beats)):
        if b < 0:
            continue
        spb = tm.seconds_per_beat(b)
        best = None
        for n in straight:
            q = round(b * n) / n
            err = abs(q - b)
            if best is None or err < best[1] - 1e-6:
                best = (q, err, n)
        for n in trip:
            q = round(b * n) / n
            err = abs(q - b)
            # triplets must fit clearly better than the straight grid
            if best is None or err < best[1] * 0.5:
                best = (q, err, n)
        if best is None:
            continue
        q, err, _ = best
        if err * spb > 0.03:
            continue
        q = round(q, 6)
        w = KIND_WEIGHT.get(o.kind, 0.6) * min(1.5, 0.35 + o.strength)
        s = slots.setdefault(q, {"sal": 0.0, "kinds": {}, "n": 0, "harm": 0.0})
        s["sal"] += w
        s["kinds"][o.kind] = s["kinds"].get(o.kind, 0.0) + w
        s["n"] += 1
        s["harm"] = max(s["harm"], o.harmonic)
    return slots


def select_rhythm(
    res: AnalysisResult,
    tm: TimingModel,
    sections: list[Section],
    dp: DifficultyParams,
    sp: StyleParams,
    settings: MappingSettings,
    rng: np.random.Generator,
    start_beat: float = 0.0,
    end_beat: float | None = None,
    reference: list[RhythmEvent] | None = None,
) -> list[RhythmEvent]:
    """Choose swing events between ``start_beat`` and ``end_beat``."""
    end_time_map = tm.source_to_map_time(res.last_sound_time)
    song_end_beat = tm.time_to_beat(end_time_map)
    end_beat = song_end_beat if end_beat is None else min(end_beat, song_end_beat)
    first_beat = max(start_beat, tm.time_to_beat(tm.source_to_map_time(res.first_sound_time)) - 0.01, 0.0)
    # leave reaction time at the very start of the song
    first_beat = max(first_beat, tm.time_to_beat(1.5))

    slots = _slots(res, tm, dp.subdivisions)
    # guarantee a pulse: every beat gets a small base salience from loudness
    for b in tm.grid(np.ceil(first_beat), end_beat, 1):
        b = round(float(b), 6)
        e = res.curve_at("energy", float(tm.beat_to_source_time(b)))
        s = slots.setdefault(b, {"sal": 0.0, "kinds": {"other": 0.0}, "n": 0, "harm": 0.0})
        s["sal"] += 0.25 * e
    keys = np.array(sorted(k for k in slots if first_beat <= k < end_beat))
    if keys.size == 0:
        return []
    times = np.asarray(tm.beat_to_time(keys))

    density = DENSITY_FACTOR.get(int(settings.density), 1.0)
    events: list[RhythmEvent] = []
    templates: dict[int, tuple[float, list[RhythmEvent]]] = {}
    chorus_like = [i for i, s in enumerate(sections) if s.label in ("Chorus", "Drop")]
    last_chorus = chorus_like[-1] if chorus_like else -1

    for si, sec in enumerate(sections):
        s0, s1 = max(sec.start, first_beat), min(sec.end, end_beat)
        if s1 - s0 < 0.5:
            continue
        mask = (keys >= s0) & (keys < s1)
        if not mask.any():
            continue
        t0, t1 = float(tm.beat_to_time(s0)), float(tm.beat_to_time(s1))
        dur = max(0.1, t1 - t0)
        role = SECTION_DENSITY.get(sec.label, 1.0)
        energy_f = 0.55 + 0.9 * sec.energy
        target_nps = dp.base_nps * density * sp.nps_mult * role * energy_f
        double_rate = dp.double_rate * sp.double_mult * (1.4 if sec.label in ("Chorus", "Drop") else 0.8)
        n_events = int(round(target_nps * dur / (1 + double_rate)))
        min_gap = dp.min_event_gap / max(0.6, min(1.4, sp.stream_tolerance))

        cand_b = keys[mask]
        cand_t = times[mask]
        sal = np.array([slots[k]["sal"] * metric_weight(k, tm) for k in cand_b])
        if sec.label == "Build-up":
            ramp = 0.6 + 0.8 * (cand_b - s0) / max(1e-6, s1 - s0)
            sal = sal * ramp
        # quiet passages: suppress near-silent slots (musical pause => rest)
        loud = np.array([res.curve_at("energy", float(tm.map_to_source_time(t))) for t in cand_t])
        sal = np.where(loud < 0.06, 0.0, sal)
        # small seeded jitter for variation between generations
        sal = sal * (1 + 0.08 * rng.standard_normal(sal.size))

        chosen_idx: list[int] = []
        tmpl = templates.get(sec.cluster)
        sec_len = s1 - s0
        if reference is not None:
            # derive from a higher difficulty: keep its strongest events
            ref = [e for e in reference if s0 <= e.beat < s1]
            ref.sort(key=lambda e: -e.salience)
            pos = {float(b): i for i, b in enumerate(cand_b)}
            for e in ref:
                i = pos.get(round(e.beat, 6))
                if i is None:
                    continue
                if all(abs(cand_t[i] - cand_t[j]) >= min_gap for j in chosen_idx):
                    chosen_idx.append(i)
                if len(chosen_idx) >= n_events:
                    break
        elif tmpl is not None and abs(tmpl[0] - sec_len) <= 4.01:
            pos = {round(float(b - s0), 4): i for i, b in enumerate(cand_b)}
            for e in tmpl[1]:
                i = pos.get(round(e.rel, 4))
                if i is None:
                    continue
                if sal[i] > 0 and all(abs(cand_t[i] - cand_t[j]) >= min_gap for j in chosen_idx):
                    chosen_idx.append(i)
        order = np.argsort(-sal)
        for i in order:
            if len(chosen_idx) >= n_events or sal[i] <= 0:
                break
            if i in chosen_idx:
                continue
            ti = cand_t[i]
            if all(abs(ti - cand_t[j]) >= min_gap for j in chosen_idx):
                chosen_idx.append(int(i))
        chosen_idx.sort()
        sec_events = []
        for i in chosen_idx:
            b = float(cand_b[i])
            sl = slots[round(b, 6)]
            kind = max(sl["kinds"], key=sl["kinds"].get) if sl["kinds"] else "other"
            ev = RhythmEvent(beat=b, time=float(cand_t[i]), salience=float(sal[i]), kind=kind, section=si,
                             melodic=sl["harm"], rel=round(b - s0, 4))
            ev.fill = int(sum(1 for k in keys if b < k < b + 0.5 and slots[k]["n"] > 0))
            sec_events.append(ev)
        # doubles on the strongest accents
        if sec_events:
            thr = np.quantile([e.salience for e in sec_events], max(0.0, 1 - double_rate * (1.5 if si == last_chorus else 1.0)))
            for e in sec_events:
                if e.salience >= thr and e.kind in ("kick", "snare", "other") and metric_weight(e.beat, tm) >= 1.0:
                    e.double = True
        # remember the first occurrence of each cluster as a rhythm template
        if sec.cluster not in templates and reference is None:
            templates[sec.cluster] = (sec_len, sec_events)
        events.extend(sec_events)

    events.sort(key=lambda e: e.beat)
    return _cap_density(events, dp, sp, density)


def _cap_density(events: list[RhythmEvent], dp: DifficultyParams, sp: StyleParams, density: float) -> list[RhythmEvent]:
    """Rolling 2 s window: remove weakest events where local density spikes."""
    cap = dp.base_nps * density * sp.nps_mult * 1.9  # notes/s peak allowance
    changed = True
    ev = list(events)
    while changed:
        changed = False
        t = np.array([e.time for e in ev])
        notes = np.array([2 if e.double else 1 for e in ev])
        j = 0
        for i in range(len(ev)):
            while t[i] - t[j] > 2.0:
                j += 1
            cnt = notes[j : i + 1].sum()
            if cnt / 2.0 > cap and i - j >= 2:
                window = ev[j : i + 1]
                weakest = min(window, key=lambda e: e.salience)
                ev.remove(weakest)
                changed = True
                break
    return ev
