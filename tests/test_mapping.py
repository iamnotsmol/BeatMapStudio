"""Generation, parity/flow, walls, arcs/chains, lighting, regeneration and locks."""
from collections import Counter

import numpy as np
import pytest

from beatmap_studio.core.models import DIFFICULTIES, Note
from beatmap_studio.mapping import flow
from beatmap_studio.mapping.config import MappingSettings
from beatmap_studio.mapping.generator import generate_difficulty, generate_set
from beatmap_studio.mapping.lighting import VALID_TYPES, flashes_per_second_peak
from beatmap_studio.mapping.stats import compute_stats
from beatmap_studio.validation.validator import CRITICAL, autofix, validate


def _gen_s(song_analysis, **kw):
    res, tm, secs = song_analysis
    s = MappingSettings(**kw)
    return generate_difficulty(res, tm, secs, s), s


def _gen(song_analysis, **kw):
    return _gen_s(song_analysis, **kw)[0]


@pytest.mark.parametrize("diff", DIFFICULTIES)
def test_each_difficulty_valid(song_analysis, diff):
    res, tm, secs = song_analysis
    g, s = _gen_s(song_analysis, difficulty=diff)
    dm = g.dmap
    assert len(dm.notes) > 50
    issues = validate(dm, tm, res.duration + tm.audio_shift, res, s)
    assert not [i for i in issues if i.severity == CRITICAL]
    # all notes within the 4x3 grid, valid colours / directions, sorted
    for n in dm.notes:
        assert 0 <= n.x <= 3 and 0 <= n.y <= 2 and n.c in (0, 1) and 0 <= n.d <= 8
    assert [n.b for n in dm.notes] == sorted(n.b for n in dm.notes)


def test_difficulty_and_density_are_independent_and_monotonic(song_analysis):
    res, tm, secs = song_analysis
    counts = [len(_gen(song_analysis, difficulty=d).dmap.notes) for d in ("Easy", "Normal", "Hard", "Expert", "ExpertPlus")]
    assert counts == sorted(counts)
    dens = [len(_gen(song_analysis, difficulty="Expert", density=k).dmap.notes) for k in (1, 3, 5)]
    assert dens[0] < dens[1] < dens[2]


def test_notes_follow_detected_rhythm(song_analysis):
    res, tm, secs = song_analysis
    dm = _gen(song_analysis, difficulty="Expert").dmap
    # every note sits on the musical grid (1/1 .. 1/8 or triplets)
    for n in dm.notes:
        assert min(abs(n.b * k - round(n.b * k)) for k in (1, 2, 3, 4, 6, 8)) < 1e-4
    # notes are mostly on detected onsets (within 30 ms)
    onset_t = np.array([o.t for o in res.onsets]) + tm.audio_shift
    hits = [np.min(np.abs(onset_t - tm.beat_to_time(n.b))) < 0.03 for n in dm.notes]
    assert np.mean(hits) > 0.8


def test_seed_determinism_and_variation(song_analysis):
    a = _gen(song_analysis, seed=7).dmap
    b = _gen(song_analysis, seed=7).dmap
    c = _gen(song_analysis, seed=8).dmap
    key = lambda dm: [(n.b, n.x, n.y, n.c, n.d) for n in dm.notes]  # noqa: E731
    assert key(a) == key(b)
    assert key(a) != key(c)


def test_parity_and_hand_balance(song_analysis):
    res, tm, secs = song_analysis
    dm = _gen(song_analysis, difficulty="Expert").dmap
    st = compute_stats(dm, tm, secs)
    assert 0.4 < st.left / st.notes < 0.6
    for hand in (0, 1):
        hn = [n for n in dm.notes if n.c == hand and n.d != 8]
        breaks = 0
        for a, b in zip(hn, hn[1:]):
            gap = tm.beat_to_time(b.b) - tm.beat_to_time(a.b)
            pa, pb = flow.parity_of(a.d, hand), flow.parity_of(b.d, hand)
            if gap < 0.6 and pa and pb and pa == pb and abs(b.b - a.b) > 1e-6:
                breaks += 1
        assert breaks <= 2


def test_parity_helpers():
    from beatmap_studio.core.models import DOWN, UP

    assert flow.parity_of(DOWN, 0) == flow.FOREHAND
    assert flow.parity_of(UP, 1) == flow.BACKHAND
    assert flow.angle_change(DOWN, UP) == 0  # perfect reversal
    assert flow.is_vision_block(1, 1) and not flow.is_vision_block(0, 0)


def test_autofix_repairs_parity_break(song_analysis):
    res, tm, secs = song_analysis
    g, s = _gen_s(song_analysis, difficulty="Expert")
    dm = g.dmap
    # break parity deliberately: copy the direction of the previous same-hand note
    rh = [n for n in dm.notes if n.c == 1 and n.d != 8]
    for a, b in zip(rh[10:40:2], rh[11:41:2]):
        b.d = a.d
    dur = res.duration + tm.audio_shift
    before = sum(1 for i in validate(dm, tm, dur, res, s) if i.code == "parity")
    autofix(dm, tm, s, dur)
    after = sum(1 for i in validate(dm, tm, dur, res, s) if i.code == "parity")
    assert before > 0 and after < before


def test_walls(song_analysis):
    res, tm, secs = song_analysis
    for level, lo in (("Off", 0), ("Moderate", 1)):
        dm = _gen(song_analysis, walls=level).dmap
        assert (len(dm.walls) == 0) if level == "Off" else (len(dm.walls) >= lo)
    dm = _gen(song_analysis, walls="High").dmap
    for w in dm.walls:
        assert w.d > 0 and w.w >= 1 and 0 <= w.x <= 3 and w.x + w.w <= 4
        # never block both centre lanes at full height
        if w.y == 0:
            assert not ({1, 2} <= set(range(w.x, w.x + w.w)))
        # no wall overlaps a note in its lanes (full-height walls)
        for n in dm.notes:
            if w.b <= n.b <= w.b + w.d and w.x <= n.x < w.x + w.w and w.y == 0:
                pytest.fail(f"wall overlaps note at beat {n.b}")


def test_arcs_and_chains_attach_to_notes(song_analysis):
    dm = _gen(song_analysis, arcs="High", chains="High", difficulty="ExpertPlus").dmap
    heads = {(round(n.b, 4), n.c, n.x, n.y) for n in dm.notes}
    assert dm.arcs, "arcs expected at High intensity"
    for a in dm.arcs:
        assert (round(a.b, 4), a.c, a.x, a.y) in heads
        assert (round(a.tb, 4), a.c, a.tx, a.ty) in heads  # v3: tc = tail cut direction
        assert a.tb > a.b
    for c in dm.chains:
        assert (round(c.b, 4), c.c, c.x, c.y) in heads and c.sc >= 2 and c.s > 0 and c.tb > c.b
    none = _gen(song_analysis, arcs="Off", chains="Off").dmap
    assert not none.arcs and not none.chains


def test_lighting_valid_and_reduced_flashing(song_analysis):
    res, tm, secs = song_analysis
    dm = _gen(song_analysis, lighting="High Energy", reduced_flashing=True).dmap
    assert dm.lights
    for e in dm.lights:
        assert e.et in VALID_TYPES and 0 <= e.i <= 12
    assert flashes_per_second_peak(dm.lights, tm) <= 3.0 + 1e-6
    off = _gen(song_analysis, lighting="Off").dmap
    assert not off.lights


def test_section_regeneration_and_locks(song_analysis):
    res, tm, secs = song_analysis
    secs = [type(s).from_dict(s.to_dict()) for s in secs]
    s = MappingSettings(difficulty="Expert", seed=1)
    base = generate_difficulty(res, tm, secs, s).dmap
    locked, target = secs[2], secs[3]
    locked.locked = True
    key = lambda dm, a, b: [(n.b, n.x, n.y, n.c, n.d) for n in dm.notes if a <= n.b < b]  # noqa: E731
    s2 = MappingSettings(difficulty="Expert", seed=99)
    out = generate_difficulty(res, tm, secs, s2, existing=base.copy(), region=(target.start, target.end)).dmap
    assert key(out, locked.start, locked.end) == key(base, locked.start, locked.end)
    assert key(out, 0, target.start) == key(base, 0, target.start)  # outside region untouched
    assert key(out, target.start, target.end) != key(base, target.start, target.end)
    # whole-map variation keeps the locked section
    out2 = generate_difficulty(res, tm, secs, s2, existing=base.copy()).dmap
    assert key(out2, locked.start, locked.end) == key(base, locked.start, locked.end)


def test_selective_parts(song_analysis):
    res, tm, secs = song_analysis
    s = MappingSettings(seed=1)
    base = generate_difficulty(res, tm, secs, s).dmap
    s2 = MappingSettings(seed=5)
    out = generate_difficulty(res, tm, secs, s2, existing=base.copy(), parts={"lights"}).dmap
    assert [(n.b, n.x, n.d) for n in out.notes] == [(n.b, n.x, n.d) for n in base.notes]
    assert out.walls == base.walls


def test_generate_set_lower_difficulties_derived(song_analysis):
    res, tm, secs = song_analysis
    outs = generate_set(res, tm, secs, MappingSettings(), ["Hard", "Expert"])
    hard = {round(n.b, 3) for n in outs["Hard"].dmap.notes}
    exp = {round(n.b, 3) for n in outs["Expert"].dmap.notes}
    assert len(hard & exp) / len(hard) > 0.6


@pytest.mark.parametrize("style", ["Dance / Flow", "Balanced", "Technical", "Speed / Challenge", "Fitness / Full-body"])
def test_styles_generate(song_analysis, style):
    res, tm, secs = song_analysis
    g, s = _gen_s(song_analysis, style=style)
    assert len(g.dmap.notes) > 100
    assert Counter(p for _, p in g.pattern_log)


def test_custom_style_and_lighting_parameters(song_analysis):
    base = _gen(song_analysis, style="Custom").dmap
    cust = _gen(song_analysis, style="Custom", lighting="Custom",
                custom={"nps_mult": 1.5, "diag_mult": 0.2, "lighting": {"flash": False, "accent": 0.2, "spin": False}}).dmap
    diag = lambda dm: sum(n.d in (4, 5, 6, 7) for n in dm.notes) / len(dm.notes)  # noqa: E731
    assert len(cust.notes) > len(base.notes)
    assert diag(cust) < diag(base)
    assert len(cust.lights) < len(base.lights)
