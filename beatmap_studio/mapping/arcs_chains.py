"""Arc (slider) and chain (burst slider) generation.

Arcs connect two consecutive notes of the same hand (head -> tail), used on
sustained / melodic passages with enough time between the notes. Chains
emphasise drum fills / rapid accents; the chain head is an existing colour
note (per the v3 schema the chain attaches to a note at the same time and
position), the links extend along the cut direction.
"""
from __future__ import annotations

import numpy as np

from ..core.models import DIRECTION_VECTORS, DOT, Arc, Chain, Note
from ..core.timing import TimingModel
from .rhythm import RhythmEvent

ARC_SHARE = {"Off": 0.0, "Low": 0.06, "Medium": 0.14, "High": 0.28}
CHAIN_SHARE = {"Off": 0.0, "Low": 0.025, "Medium": 0.06, "High": 0.12}


def generate_arcs(
    notes: list[Note], events: list[RhythmEvent], tm: TimingModel, level: str, rng: np.random.Generator,
    mult: float = 1.0, start_beat: float = 0.0, end_beat: float = 1e9, avoid: set | None = None,
) -> list[Arc]:
    share = ARC_SHARE.get(level, 0.0) * mult
    if share <= 0:
        return []
    avoid = avoid or set()
    melodic = {round(e.beat, 4): e.melodic for e in events}
    by_hand = {0: [], 1: []}
    for n in sorted(notes, key=lambda n: n.b):
        if n.c in by_hand:
            by_hand[n.c].append(n)
    beats_with_notes = {}
    for n in notes:
        beats_with_notes.setdefault(round(n.b, 4), []).append(n)
    cands = []
    for c, lst in by_hand.items():
        for a, b in zip(lst[:-1], lst[1:]):
            if not (start_beat <= a.b < end_beat):
                continue
            gap_b = b.b - a.b
            gap_s = float(tm.beat_to_time(b.b) - tm.beat_to_time(a.b))
            if not (1.0 <= gap_b <= 4.0 and gap_s >= 0.55):
                continue
            if (round(a.b, 4), c) in avoid or (round(b.b, 4), c) in avoid:
                continue
            if a.d == DOT and b.d == DOT:
                continue
            # skip if a double/other note at head makes the arc hard to read
            score = 0.4 + melodic.get(round(a.b, 4), 0.0) + 0.15 * min(gap_b, 3)
            score += 0.1 * rng.random()
            cands.append((score, a, b))
    cands.sort(key=lambda x: -x[0])
    k = int(round(share * len(notes) / 2))
    arcs, used = [], set()
    for score, a, b in cands:
        if len(arcs) >= k:
            break
        if id(a) in used or id(b) in used:
            continue
        arcs.append(Arc(c=a.c, b=a.b, x=a.x, y=a.y, d=a.d, mu=1.0, tb=b.b, tx=b.x, ty=b.y, tc=b.d, tmu=1.0, m=0))
        used.add(id(a))
        used.add(id(b))
    arcs.sort(key=lambda a: a.b)
    return arcs


def chain_tail(n: Note, cells: int = 2) -> tuple[int, int] | None:
    if n.d == DOT:
        return None
    vx, vy = DIRECTION_VECTORS[n.d]
    sx = int(round(vx / max(abs(vx), abs(vy))))
    sy = int(round(vy / max(abs(vx), abs(vy))))
    for k in (cells, 1):
        tx, ty = n.x + sx * k, n.y + sy * k
        if 0 <= tx <= 3 and 0 <= ty <= 2 and (tx, ty) != (n.x, n.y):
            return tx, ty
    return None


def generate_chains(
    notes: list[Note], events: list[RhythmEvent], tm: TimingModel, level: str, difficulty: str,
    rng: np.random.Generator, arcs: list[Arc], start_beat: float = 0.0, end_beat: float = 1e9,
) -> list[Chain]:
    share = CHAIN_SHARE.get(level, 0.0)
    if share <= 0 or difficulty in ("Easy", "Normal"):
        return []
    fill = {round(e.beat, 4): e.fill for e in events}
    arc_notes = {(round(a.b, 4), a.c) for a in arcs} | {(round(a.tb, 4), a.c) for a in arcs}
    srt = sorted(notes, key=lambda n: n.b)
    next_same = {}
    for c in (0, 1):
        lst = [n for n in srt if n.c == c]
        for a, b in zip(lst[:-1], lst[1:]):
            next_same[id(a)] = b
    occupied = {}
    for n in srt:
        occupied.setdefault(round(n.b, 4), set()).add((n.x, n.y))
    cands = []
    for n in srt:
        if not (start_beat <= n.b < end_beat) or n.d == DOT:
            continue
        if (round(n.b, 4), n.c) in arc_notes:
            continue
        simult = [m for m in srt if abs(m.b - n.b) < 1e-6 and m is not n]
        if simult:
            continue  # keep chains on single notes for readability
        nxt = next_same.get(id(n))
        link_beats = 0.25 if difficulty in ("Expert", "ExpertPlus") else 0.5
        if nxt is not None:
            gap_s = float(tm.beat_to_time(nxt.b) - tm.beat_to_time(n.b + link_beats))
            if gap_s < 0.3:
                continue
        tail = chain_tail(n)
        if tail is None:
            continue
        own_side = (0, 1) if n.c == 0 else (2, 3)
        if tail[0] not in own_side and n.x in own_side:
            continue  # chain would swing into the other hand's lanes
        sc = 0.3 * fill.get(round(n.b, 4), 0) + 0.2 * rng.random()
        if sc <= 0.2:
            continue
        cands.append((sc, n, tail, link_beats))
    cands.sort(key=lambda x: -x[0])
    k = max(0, int(round(share * len(notes))))
    chains = []
    last_b = -1e9
    for sc, n, (tx, ty), lb in cands:
        if len(chains) >= k:
            break
        if abs(n.b - last_b) < 2:
            continue
        chains.append(Chain(c=n.c, b=n.b, x=n.x, y=n.y, d=n.d, tb=round(n.b + lb, 6), tx=tx, ty=ty, sc=4, s=1.0))
        last_b = n.b
    chains.sort(key=lambda c: c.b)
    return chains
