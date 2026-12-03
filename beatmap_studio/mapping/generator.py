"""Beatmap generation orchestration.

Supports full generation, regeneration of a beat region, selective parts
(notes / walls / arcs+chains / lighting), locked sections (never modified),
reproducible seeds and multiple difficulties derived from one another so
lower difficulties keep recognisable rhythm and choreography.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Iterable

import numpy as np

from ..audio.analysis import AnalysisResult
from ..core.errors import CancelledError
from ..core.models import DIFFICULTY_RANK, DifficultyMap, Note, Section
from ..core.timing import TimingModel
from .arcs_chains import generate_arcs, generate_chains
from .choreo import Choreographer
from .config import DIFFICULTY_PARAMS, MappingSettings, auto_njs, style_params
from .lighting import generate_lighting
from .rhythm import RhythmEvent, select_rhythm
from .walls import generate_walls

ALL_PARTS = frozenset({"notes", "walls", "arcs", "lights"})

ProgressFn = Callable[[str, float], None]


@dataclass
class GenerationOutput:
    dmap: DifficultyMap
    events: list[RhythmEvent]
    pattern_log: list[tuple[float, str]]
    skipped: int = 0


def _locked_ranges(sections: list[Section]) -> list[tuple[float, float]]:
    return [(s.start, s.end) for s in sections if s.locked]


def generate_difficulty(
    res: AnalysisResult,
    tm: TimingModel,
    sections: list[Section],
    settings: MappingSettings,
    existing: DifficultyMap | None = None,
    region: tuple[float, float] | None = None,
    parts: Iterable[str] = ALL_PARTS,
    reference_events: list[RhythmEvent] | None = None,
    preference: dict | None = None,
    progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
) -> GenerationOutput:
    parts = set(parts)

    def step(msg, f):
        if cancel is not None and cancel.is_set():
            raise CancelledError("Generation cancelled")
        if progress:
            progress(msg, f)

    dp = DIFFICULTY_PARAMS[settings.difficulty]
    sp = style_params(settings)
    if existing is None:
        region = None
        parts = set(ALL_PARTS)
    r0, r1 = region if region else (0.0, 1e9)
    locked = _locked_ranges(sections)

    def in_target(b: float) -> bool:
        return r0 <= b < r1 and not any(l0 <= b < l1 for l0, l1 in locked)

    seed = int(settings.seed)
    rng = np.random.default_rng([seed, int(r0 * 1000) % (2**31), DIFFICULTY_RANK[settings.difficulty]])

    dm = existing.copy() if existing is not None else DifficultyMap(difficulty=settings.difficulty, characteristic=settings.characteristic)
    njs, off = auto_njs(settings.difficulty, tm.bpm)
    dm.njs = float(settings.njs) if settings.njs else njs
    dm.njs_offset = float(settings.njs_offset) if settings.njs_offset is not None else off
    dm.seed = seed
    dm.settings = settings.to_dict()

    step("Selecting rhythm", 0.05)
    events = select_rhythm(res, tm, sections, dp, sp, settings, rng, start_beat=r0, end_beat=r1, reference=reference_events)
    events = [e for e in events if in_target(e.beat)]
    pattern_log: list[tuple[float, str]] = []
    skipped = 0

    if "notes" in parts:
        step("Generating note patterns", 0.25)
        keep = [n for n in dm.notes if not in_target(n.b)]
        keep.sort(key=lambda n: n.b)
        ch = Choreographer(tm, dp, sp, settings, sections, rng, preference)
        # split events into runs separated by kept (locked / out-of-region) notes
        new_notes: list[Note] = []
        ki = 0
        run: list[RhythmEvent] = []

        def flush():
            nonlocal run, skipped
            if run:
                r = ch.run(run)
                ch.notes = []
                new_notes.extend(r.notes)
                pattern_log.extend(r.pattern_log)
                skipped += r.skipped
                run = []

        for e in events:
            boundary = []
            while ki < len(keep) and keep[ki].b < e.beat:
                boundary.append(keep[ki])
                ki += 1
            if boundary:
                flush()
                ch.init_from_notes(boundary)
            run.append(e)
        flush()
        dm.notes = keep + new_notes
        dm.sort()
        # remove arcs/chains whose notes changed
        note_keys = {(round(n.b, 5), n.c, n.x, n.y) for n in dm.notes}
        dm.arcs = [a for a in dm.arcs if (round(a.b, 5), a.c, a.x, a.y) in note_keys and (round(a.tb, 5), a.c, a.tx, a.ty) in note_keys]
        dm.chains = [c for c in dm.chains if (round(c.b, 5), c.c, c.x, c.y) in note_keys]
        # transition repair across region boundaries / whole map
        from ..validation.validator import repair_flow

        repair_flow(dm, tm, settings, editable=in_target)
        parts.add("arcs")

    if "arcs" in parts:
        step("Generating arcs and chains", 0.55)
        dm.arcs = [a for a in dm.arcs if not in_target(a.b)]
        dm.chains = [c for c in dm.chains if not in_target(c.b)]
        avoid = {(round(c.b, 4), c.c) for c in dm.chains}
        new_arcs = generate_arcs(dm.notes, events, tm, settings.arcs, rng, mult=sp.arc_mult, start_beat=r0, end_beat=r1, avoid=avoid)
        new_arcs = [a for a in new_arcs if in_target(a.b) and in_target(a.tb - 1e-6)]
        dm.arcs += new_arcs
        new_chains = generate_chains(dm.notes, events, tm, settings.chains, settings.difficulty, rng, dm.arcs, start_beat=r0, end_beat=r1)
        dm.chains += [c for c in new_chains if in_target(c.b)]

    if "walls" in parts:
        step("Generating walls", 0.7)
        kept = [w for w in dm.walls if not in_target(w.b)]
        new = generate_walls(dm.notes, sections, tm, settings, sp, rng, start_beat=r0, end_beat=r1, existing=kept)
        dm.walls = kept + [w for w in new if w not in kept and in_target(w.b)]

    if "lights" in parts:
        step("Generating lighting", 0.85)
        kept_l = [e for e in dm.lights if not in_target(e.b)]
        kept_b = [e for e in dm.boosts if not in_target(e.b)]
        lights, boosts = generate_lighting(res, tm, sections, settings.lighting, settings.reduced_flashing, rng, start_beat=r0, end_beat=r1 if region else None,
                                         custom=settings.custom.get("lighting") if settings.custom else None)
        dm.lights = kept_l + [e for e in lights if in_target(e.b) or (region is None and not any(l0 <= e.b < l1 for l0, l1 in locked))]
        dm.boosts = kept_b + [e for e in boosts if in_target(e.b)]

    dm.sort()
    step("Generation complete", 1.0)
    return GenerationOutput(dmap=dm, events=events, pattern_log=pattern_log, skipped=skipped)


def generate_set(
    res: AnalysisResult,
    tm: TimingModel,
    sections: list[Section],
    base: MappingSettings,
    difficulties: list[str],
    preference: dict | None = None,
    progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, GenerationOutput]:
    """Generate several difficulties; lower ones derive their rhythm from higher ones."""
    order = sorted(difficulties, key=lambda d: -DIFFICULTY_RANK[d])
    out: dict[str, GenerationOutput] = {}
    ref = None
    for i, d in enumerate(order):
        s = MappingSettings.from_dict({**base.to_dict(), "difficulty": d, "njs": base.njs if d == base.difficulty else None,
                                        "njs_offset": base.njs_offset if d == base.difficulty else None})

        def prog(msg, f, i=i, d=d):
            if progress:
                progress(f"{d}: {msg}", (i + f) / len(order))

        g = generate_difficulty(res, tm, sections, s, reference_events=ref, preference=preference, progress=prog, cancel=cancel)
        out[d] = g
        ref = g.events
    return out
