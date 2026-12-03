"""Musical structure estimation (sections, repetition clusters, labels).

Boundaries come from a checkerboard novelty curve on a self-similarity
matrix plus energy jumps, snapped to bar lines and biased to 4-bar phrases.
Sections are clustered by feature similarity so repeated material (e.g. each
chorus) shares a cluster id. Labels are *estimates* from energy, repetition
and position; the user can rename/adjust them.
"""
from __future__ import annotations

import numpy as np

from ..core.models import Section
from ..core.timing import TimingModel
from .analysis import AnalysisResult

LABELS = ["Intro", "Verse", "Pre-chorus", "Chorus", "Bridge", "Instrumental", "Build-up", "Drop", "Breakdown", "Outro"]

SECTION_COLOURS = {
    "Intro": "#5b6b7f", "Verse": "#3a7bd5", "Pre-chorus": "#7a5cd6", "Chorus": "#d6455c",
    "Bridge": "#2aa198", "Instrumental": "#b58900", "Build-up": "#e07b39", "Drop": "#ff2e63",
    "Breakdown": "#268bd2", "Outro": "#586e75", "Section": "#6c757d",
}


def _at(arr: list[float], hop: float, t: float) -> float:
    if not arr:
        return 0.0
    i = int(t / hop)
    return float(arr[min(max(i, 0), len(arr) - 1)])


def _mean(arr, hop, t0, t1):
    if not arr:
        return 0.0
    i0, i1 = max(0, int(t0 / hop)), max(int(t0 / hop) + 1, int(t1 / hop))
    seg = arr[i0:i1]
    return float(np.mean(seg)) if len(seg) else 0.0


def detect_sections(res: AnalysisResult, tm: TimingModel, min_bars: int = 4) -> list[Section]:
    bpb = tm.beats_per_bar
    start_beat = tm.time_to_beat(tm.source_to_map_time(res.first_sound_time))
    end_beat = tm.time_to_beat(tm.source_to_map_time(res.last_sound_time))
    first_bar = tm.downbeat_beat + np.floor((start_beat - tm.downbeat_beat) / bpb) * bpb
    first_bar = max(0.0, first_bar)
    bars = np.arange(first_bar, end_beat + bpb, bpb)
    if bars.size < 3:
        return [Section(start=float(max(0, start_beat)), end=float(end_beat), label="Verse", energy=0.5, cluster=0)]
    bar_src = np.array([tm.beat_to_source_time(b) for b in bars])

    # Per-bar features
    nov = res.novelty
    energy_bars = np.array([_mean(res.energy, res.curve_hop, bar_src[i], bar_src[i + 1]) for i in range(len(bars) - 1)])
    nov_bars = np.array([max(_at(nov, 0.5, t + d) for d in (-0.5, 0.0, 0.5)) if nov else 0.0 for t in bar_src[:-1]])
    nb = len(energy_bars)
    # energy jump score at each bar boundary
    jump = np.zeros(nb)
    for i in range(1, nb):
        a = energy_bars[max(0, i - 2) : i].mean()
        b = energy_bars[i : i + 2].mean()
        jump[i] = abs(b - a) / (max(a, b) + 1e-6)
    score = nov_bars / (nov_bars.max() + 1e-9) + 0.8 * jump
    # phrase bias: boundaries at multiples of 4 bars from the first strong bar
    phrase = np.array([1.0 if i % 4 == 0 else 0.55 for i in range(nb)])
    score = score * phrase
    thr = score.mean() + 0.5 * score.std()
    cand = [i for i in range(1, nb) if score[i] >= thr and score[i] >= score[max(0, i - 1)] and score[i] >= score[min(nb - 1, i + 1)]]
    cand.sort(key=lambda i: -score[i])
    chosen: list[int] = []
    for i in cand:
        if all(abs(i - j) >= min_bars for j in chosen) and i >= min_bars // 2 and nb - i >= min_bars // 2:
            chosen.append(i)
    # force very long sections to split at phrase boundaries (max 16 bars)
    chosen = sorted(chosen)
    bounds = [0] + chosen + [nb]
    final = [0]
    for a, b in zip(bounds[:-1], bounds[1:]):
        L = b - a
        if L > 16:
            k = int(np.ceil(L / 16))
            for j in range(1, k):
                final.append(a + int(round(j * L / k / 4)) * 4 if L >= 8 else a + j * L // k)
        final.append(b)
    final = sorted(set(x for x in final if 0 <= x <= nb))

    # Section-level descriptors
    feats = np.asarray(res.feat2hz) if res.feat2hz else None
    secs = []
    for a, b in zip(final[:-1], final[1:]):
        if b <= a:
            continue
        t0, t1 = bar_src[a], bar_src[min(b, len(bar_src) - 1)]
        d = {
            "a": a, "b": b, "t0": t0, "t1": t1,
            "energy": _mean(res.energy, res.curve_hop, t0, t1),
            "low": _mean(res.low_energy, res.curve_hop, t0, t1),
            "high": _mean(res.high_energy, res.curve_hop, t0, t1),
            "harm": _mean(res.harmonic_ratio, res.curve_hop, t0, t1),
            "vocal": _mean(res.vocal_energy, res.curve_hop, t0, t1),
            "slope": float(np.polyfit(np.arange(b - a), energy_bars[a:b], 1)[0]) if b - a >= 2 else 0.0,
        }
        if feats is not None and feats.size:
            i0, i1 = int(t0 * 2), max(int(t0 * 2) + 1, int(t1 * 2))
            v = feats[i0:i1].mean(axis=0) if i1 <= len(feats) else feats[-2:].mean(axis=0)
            d["vec"] = v / (np.linalg.norm(v) + 1e-9)
        secs.append(d)

    # Cluster by cosine similarity of feature vectors (+ energy)
    cluster = [-1] * len(secs)
    nxt = 0
    for i, s in enumerate(secs):
        if cluster[i] >= 0:
            continue
        cluster[i] = nxt
        for j in range(i + 1, len(secs)):
            if cluster[j] >= 0:
                continue
            sim = float(np.dot(s.get("vec", np.zeros(1)), secs[j].get("vec", np.zeros(1)))) if "vec" in s else 0.0
            e_sim = 1 - abs(s["energy"] - secs[j]["energy"]) / (max(s["energy"], secs[j]["energy"]) + 1e-6)
            if sim > 0.88 and e_sim > 0.75:
                cluster[j] = nxt
        nxt += 1

    energies = np.array([s["energy"] for s in secs])
    rank = energies.argsort().argsort() / max(1, len(secs) - 1)
    emax = energies.max() + 1e-9
    rel = 0.5 * (energies / emax) + 0.5 * rank
    edm_like = np.mean([s["harm"] for s in secs]) < 0.55 and np.mean([s["low"] for s in secs]) > 0.35
    counts = {c: cluster.count(c) for c in set(cluster)}
    labels = ["Verse"] * len(secs)
    # chorus/drop: highest-energy repeated cluster (or highest energy overall)
    rep = [c for c in counts if counts[c] >= 2]
    if rep:
        ch = max(rep, key=lambda c: np.mean([rel[i] for i in range(len(secs)) if cluster[i] == c]))
    else:
        ch = cluster[int(np.argmax(rel))]
    ch_mean = np.mean([rel[i] for i in range(len(secs)) if cluster[i] == ch])
    for i in range(len(secs)):
        if cluster[i] == ch and rel[i] >= 0.45:
            labels[i] = "Drop" if edm_like else "Chorus"
        elif rel[i] >= max(0.85, ch_mean) and cluster[i] != ch:
            labels[i] = "Drop" if edm_like else "Chorus"
    peak_label = "Drop" if edm_like else "Chorus"
    for i in range(len(secs)):
        if labels[i] != "Verse":
            continue
        nxt_peak = i + 1 < len(secs) and labels[i + 1] == peak_label
        short = secs[i]["b"] - secs[i]["a"] <= 8
        if nxt_peak and short and (secs[i]["slope"] > 0 or rel[i] < rel[i + 1]):
            labels[i] = "Build-up" if edm_like else "Pre-chorus"
        elif rel[i] < 0.3 and 0 < i < len(secs) - 1 and any(l == peak_label for l in labels[:i]):
            labels[i] = "Breakdown" if edm_like else "Bridge"
        elif secs[i]["vocal"] < 0.25 and secs[i]["harm"] > 0.5 and 0 < i < len(secs) - 1:
            labels[i] = "Instrumental"
    if rel[0] < 0.6 and labels[0] not in (peak_label,):
        labels[0] = "Intro"
    if len(secs) > 2 and rel[-1] <= np.median(rel) and labels[-1] != peak_label:
        labels[-1] = "Outro"

    out = []
    for i, s in enumerate(secs):
        sb = float(bars[s["a"]])
        eb = float(bars[min(s["b"], len(bars) - 1)])
        if i == 0:
            sb = float(max(0.0, min(sb, start_beat)))
        out.append(Section(start=round(sb, 4), end=round(eb, 4), label=labels[i], energy=round(float(np.clip(rel[i], 0, 1)), 3), cluster=int(cluster[i])))
    if out:
        out[-1].end = round(float(max(out[-1].end, end_beat)), 4)
    return out


def section_at(sections: list[Section], beat: float) -> Section | None:
    for s in sections:
        if s.start <= beat < s.end:
            return s
    return sections[-1] if sections and beat >= sections[-1].end else (sections[0] if sections else None)
