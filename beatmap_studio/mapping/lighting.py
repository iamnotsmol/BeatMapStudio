"""Environment-aware lighting for the DefaultEnvironment (vanilla, no mods).

Only basic event types supported by the default environment are used
(BSMG wiki, Basic Lighting / Lightshow schema):
  0 back lasers, 1 ring lights, 2 left lasers, 3 right lasers, 4 center lights,
  8 ring spin (trigger), 9 ring zoom (trigger), 12/13 left/right laser speed (value)
Light values: 0 off; secondary (blue) 1 on, 2 flash, 3 fade, 4 transition;
primary (red) 5 on, 6 flash, 7 fade, 8 transition.
Colour boost uses ``colorBoostBeatmapEvents``.

Reduced-flashing mode (default) keeps flash/fade events to at most three per
second across the whole environment and at least 0.5 s apart per light group,
preferring static "on" and slow transitions. Concert / High Energy presets can
exceed that and show a photosensitivity warning in the UI.
"""
from __future__ import annotations

import numpy as np

from ..audio.analysis import AnalysisResult
from ..core.models import BoostEvent, LightEvent, Section
from ..core.timing import TimingModel

BACK, RING, LEFT, RIGHT, CENTER = 0, 1, 2, 3, 4
RING_SPIN, RING_ZOOM, LEFT_SPEED, RIGHT_SPEED = 8, 9, 12, 13
LIGHT_TYPES = (BACK, RING, LEFT, RIGHT, CENTER)
VALID_TYPES = {0, 1, 2, 3, 4, 8, 9, 12, 13}

OFF = 0
ACTION = {"on": 1, "flash": 2, "fade": 3, "trans": 4}
BLUE, RED = 0, 4

PHOTOSENSITIVE_PRESETS = {"Concert", "High Energy"}

PRESETS = {
    #            accent density, use flashes, speed range, spins, boost
    "Minimal": dict(accent=0.25, flash=False, speed=(0, 1), spin=False, boost=False, ambient=0.6),
    "Ambient": dict(accent=0.4, flash=False, speed=(1, 2), spin=False, boost=False, ambient=1.0),
    "Dance": dict(accent=0.8, flash=True, speed=(1, 4), spin=True, boost=False, ambient=0.8),
    "Concert": dict(accent=1.0, flash=True, speed=(2, 6), spin=True, boost=True, ambient=0.7),
    "High Energy": dict(accent=1.3, flash=True, speed=(3, 8), spin=True, boost=True, ambient=0.6),
    "Custom": dict(accent=0.8, flash=True, speed=(1, 4), spin=True, boost=False, ambient=0.8),
}


def value(color: int, action: str) -> int:
    return ACTION[action] + color


def generate_lighting(
    res: AnalysisResult,
    tm: TimingModel,
    sections: list[Section],
    preset: str,
    reduced_flashing: bool,
    rng: np.random.Generator,
    start_beat: float = 0.0,
    end_beat: float | None = None,
    custom: dict | None = None,
) -> tuple[list[LightEvent], list[BoostEvent]]:
    if preset == "Off" or not sections:
        return [], []
    cfg = dict(PRESETS.get(preset, PRESETS["Dance"]))
    if preset == "Custom" and custom:
        for k in ("accent", "flash", "spin", "boost", "ambient"):
            if k in custom:
                cfg[k] = type(cfg[k])(custom[k])
        if "speed_max" in custom:
            cfg["speed"] = (min(cfg["speed"][0], int(custom["speed_max"])), int(custom["speed_max"]))
    ev: list[LightEvent] = []
    boosts: list[BoostEvent] = []
    end_beat = sections[-1].end if end_beat is None else end_beat
    onset_beats = []
    if res.onsets:
        ob = tm.source_time_to_beat(np.array([o.t for o in res.onsets]))
        for o, b in zip(res.onsets, np.atleast_1d(ob)):
            onset_beats.append((round(float(b) * 4) / 4, o))

    flash_ok = cfg["flash"]
    themes = {}  # cluster -> (primary colour, secondary colour)
    for si, sec in enumerate(sections):
        s0, s1 = max(sec.start, start_beat), min(sec.end, end_beat)
        if s1 - s0 < 1:
            continue
        if sec.cluster not in themes:
            a = RED if (len(themes) % 2 == 0) == (sec.label in ("Chorus", "Drop")) else BLUE
            themes[sec.cluster] = (a, BLUE if a == RED else RED)
        main, alt = themes[sec.cluster]
        e = sec.energy
        label = sec.label
        bpb = tm.beats_per_bar
        # --- section start: base atmosphere
        amb = cfg["ambient"]
        if label in ("Breakdown", "Intro", "Bridge", "Outro") or e < 0.3:
            ev += [LightEvent(s0, BACK, value(alt, "trans"), 0.5 * amb), LightEvent(s0, CENTER, value(main, "trans"), 0.6 * amb),
                   LightEvent(s0, RING, OFF, 0.0), LightEvent(s0, LEFT, OFF, 0.0), LightEvent(s0, RIGHT, OFF, 0.0)]
        else:
            ev += [LightEvent(s0, BACK, value(main, "on"), 0.8 * amb), LightEvent(s0, CENTER, value(alt, "on"), 0.8 * amb),
                   LightEvent(s0, RING, value(main, "on"), 0.6 * amb)]
        lo, hi = cfg["speed"]
        spd = int(round(lo + (hi - lo) * e))
        ev += [LightEvent(s0, LEFT_SPEED, spd, 1.0), LightEvent(s0, RIGHT_SPEED, spd, 1.0)]
        if label in ("Drop",) or (label == "Chorus" and e > 0.7):
            if cfg["spin"]:
                ev.append(LightEvent(s0, RING_ZOOM, 0, 1.0))
            if cfg["boost"]:
                boosts += [BoostEvent(s0, True), BoostEvent(s1, False)]
        # --- per-bar colour movement
        bar = np.ceil((s0 - tm.downbeat_beat) / bpb) * bpb + tm.downbeat_beat
        k = 0
        while bar < s1:
            col = main if k % 2 == 0 else alt
            if label in ("Breakdown", "Intro", "Outro", "Bridge") or e < 0.3:
                if k % 2 == 0:
                    ev.append(LightEvent(bar, BACK, value(col, "trans"), 0.6 * amb))
            else:
                ev.append(LightEvent(bar, CENTER, value(col, "on"), 0.9))
                if cfg["spin"] and k % 2 == 0 and e > 0.5:
                    ev.append(LightEvent(bar, RING_SPIN, 0, 1.0))
            # build-up: increasing pulse rate
            if label in ("Build-up", "Pre-chorus"):
                frac = (bar - s0) / max(1.0, s1 - s0)
                per_bar = 1 if frac < 0.34 else 2 if frac < 0.67 else 4
                for j in range(per_bar):
                    b = bar + j * bpb / per_bar
                    if b < s1:
                        ev.append(LightEvent(b, BACK, value(col, "flash" if flash_ok else "on"), 0.6 + 0.4 * frac))
            bar += bpb
            k += 1
        # --- accents on strong onsets (lasers alternate L/R, rings on snares)
        accents = [(b, o) for b, o in onset_beats if s0 <= b < s1 and o.strength > 0.45]
        accents.sort(key=lambda x: x[0])
        keep = cfg["accent"] * (0.4 + 0.8 * e)
        side = LEFT
        last_b = -1.0
        for b, o in accents:
            if rng.random() > keep or b - last_b < 0.5:
                continue
            col = main if o.kind in ("kick", "other") else alt
            if o.kind == "snare" and e > 0.4:
                ev.append(LightEvent(b, RING, value(col, "flash" if flash_ok else "on"), 1.0))
            else:
                ev.append(LightEvent(b, side, value(col, "flash" if flash_ok and e > 0.5 else "fade" if flash_ok else "on"), 1.0))
                side = RIGHT if side == LEFT else LEFT
            last_b = b
        # --- quiet laser cleanup at end of busy sections
        if e >= 0.3 and label not in ("Breakdown",):
            ev += [LightEvent(max(s0, s1 - 0.01), LEFT, value(main, "trans"), 0.3),
                   LightEvent(max(s0, s1 - 0.01), RIGHT, value(main, "trans"), 0.3)]
    # --- outro fade-out
    last = sections[-1]
    if last.end <= end_beat + 1e-6:
        fb = last.end
        for t in LIGHT_TYPES:
            ev.append(LightEvent(fb, t, value(BLUE, "trans"), 0.0))
        ev.append(LightEvent(fb + 1, BACK, OFF, 0.0))

    ev = [e for e in ev if start_beat <= e.b <= max(end_beat, last.end + 1)]
    ev.sort(key=lambda e: (e.b, e.et))
    if reduced_flashing:
        ev = limit_flashes(ev, tm)
    return dedupe(ev), boosts


def is_flash(e: LightEvent) -> bool:
    return e.et in LIGHT_TYPES and e.i in (2, 3, 6, 7, 10, 11)


def limit_flashes(ev: list[LightEvent], tm: TimingModel, max_per_sec: int = 3, group_gap: float = 0.5) -> list[LightEvent]:
    """Downgrade flashes to static 'on' to respect reduced-flashing limits."""
    out = []
    recent: list[float] = []
    last_group: dict[int, float] = {}
    for e in ev:
        if is_flash(e):
            t = float(tm.beat_to_time(e.b))
            recent = [x for x in recent if t - x < 1.0]
            if len(recent) >= max_per_sec or t - last_group.get(e.et, -9) < group_gap:
                colour = RED if e.i >= 5 else BLUE
                e = LightEvent(e.b, e.et, value(colour, "on"), e.f)
            else:
                recent.append(t)
                last_group[e.et] = t
        out.append(e)
    return out


def flashes_per_second_peak(ev: list[LightEvent], tm: TimingModel) -> float:
    ts = sorted(float(tm.beat_to_time(e.b)) for e in ev if is_flash(e))
    best, j = 0, 0
    for i, t in enumerate(ts):
        while t - ts[j] >= 1.0:
            j += 1
        best = max(best, i - j + 1)
    return float(best)


def dedupe(ev: list[LightEvent]) -> list[LightEvent]:
    seen = {}
    for e in ev:
        seen[(round(e.b, 5), e.et)] = e  # last one wins
    return sorted(seen.values(), key=lambda e: (e.b, e.et))
