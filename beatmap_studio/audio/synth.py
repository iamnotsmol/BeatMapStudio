"""Synthetic, original test audio with exactly known timing.

Used by the automated test-suite and the "Generate test tracks" developer
command. All signals are generated procedurally – no copyrighted material.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class SynthTruth:
    beat_times: list[float]
    bpm_segments: list[tuple[float, float]]  # (time, bpm)
    downbeat_times: list[float] = field(default_factory=list)


def _kick(sr: int, amp: float = 0.9) -> np.ndarray:
    n = int(0.18 * sr)
    t = np.arange(n) / sr
    freq = 50 + 100 * np.exp(-t * 40)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    return amp * np.sin(phase) * np.exp(-t * 18)


def _snare(sr: int, rng: np.random.Generator, amp: float = 0.5) -> np.ndarray:
    n = int(0.15 * sr)
    t = np.arange(n) / sr
    noise = rng.standard_normal(n)
    tone = np.sin(2 * np.pi * 190 * t)
    return amp * (0.7 * noise + 0.4 * tone) * np.exp(-t * 25)


def _hat(sr: int, rng: np.random.Generator, amp: float = 0.18) -> np.ndarray:
    n = int(0.05 * sr)
    t = np.arange(n) / sr
    noise = rng.standard_normal(n)
    noise = np.diff(noise, prepend=0)  # crude high-pass
    return amp * noise * np.exp(-t * 80)


def _click(sr: int, amp: float = 0.8) -> np.ndarray:
    n = int(0.02 * sr)
    t = np.arange(n) / sr
    return amp * np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 300)


def _place(buf: np.ndarray, sample: np.ndarray, t: float, sr: int) -> None:
    i = int(round(t * sr))
    if i >= buf.size or i < 0:
        return
    j = min(buf.size, i + sample.size)
    buf[i:j] += sample[: j - i]


def beat_times_for(segments: list[tuple[float, float]], duration: float, ramp: tuple[float, float, float] | None = None) -> list[float]:
    """Beat times for piecewise-constant tempo segments ``(start_time, bpm)``.

    ``ramp=(t0, t1, factor)`` optionally applies a gradual tempo drift between t0 and t1.
    """
    times = []
    seg = sorted(segments)
    t = seg[0][0]
    while t < duration:
        times.append(t)
        bpm = seg[0][1]
        for st, m in seg:
            if t + 1e-9 >= st:
                bpm = m
        if ramp is not None:
            t0, t1, f = ramp
            if t > t0:
                frac = min(1.0, (t - t0) / (t1 - t0))
                bpm = bpm * (1 + (f - 1) * frac)
        nxt = t + 60.0 / bpm
        # snap to next segment start if we pass it
        for st, m in seg:
            if t < st < nxt - 1e-9 and st not in times:
                nxt = st
                break
        t = nxt
    return times


def drum_track(
    bpm: float | None = 120.0,
    duration: float = 30.0,
    first_beat: float = 0.5,
    sr: int = 44100,
    segments: list[tuple[float, float]] | None = None,
    ramp: tuple[float, float, float] | None = None,
    style: str = "rock",
    seed: int = 1,
    pad_melody: bool = True,
    swing_hats: bool = True,
) -> tuple[np.ndarray, int, SynthTruth]:
    """Generate a stereo drum (+ simple synth melody) loop with known beats.

    styles: ``rock`` (kick 1&3, snare 2&4, 8th hats), ``four`` (four-on-floor),
    ``click`` (metronome clicks), ``halftime`` (kick on 1, snare on 3, 16th hats),
    ``sparse`` (weak percussion, mostly melodic), ``syncopated``.
    """
    rng = np.random.default_rng(seed)
    if segments is None:
        segments = [(first_beat, bpm or 120.0)]
    beats = beat_times_for(segments, duration, ramp)
    buf = np.zeros(int(duration * sr) + sr, dtype=np.float64)
    kick, snare, hat, click = _kick(sr), _snare(sr, rng), _hat(sr, rng), _click(sr)
    downbeats = []
    for i, t in enumerate(beats):
        nxt = beats[i + 1] if i + 1 < len(beats) else t + (beats[i] - beats[i - 1] if i else 0.5)
        half = t + (nxt - t) / 2
        pos = i % 4
        if pos == 0:
            downbeats.append(t)
        if style == "click":
            _place(buf, click * (1.0 if pos == 0 else 0.6), t, sr)
            continue
        if style == "four":
            _place(buf, kick, t, sr)
            if pos in (1, 3):
                _place(buf, snare, t, sr)
            _place(buf, hat, half, sr)
        elif style == "halftime":
            if pos == 0:
                _place(buf, kick, t, sr)
            if pos == 2:
                _place(buf, snare, t, sr)
            for q in range(4):
                _place(buf, hat * (0.8 if q % 2 else 1.0), t + (nxt - t) * q / 4, sr)
        elif style == "sparse":
            _place(buf, kick * (0.3 if pos == 0 else 0.15), t, sr)
        elif style == "syncopated":
            if pos == 0:
                _place(buf, kick, t, sr)
            if pos == 1:
                _place(buf, kick, half, sr)  # off-beat kick
            if pos == 2:
                _place(buf, snare, t, sr)
            if pos == 3:
                _place(buf, snare * 0.6, half, sr)
            _place(buf, hat, t, sr)
        else:  # rock
            if pos in (0, 2):
                _place(buf, kick, t, sr)
            if pos in (1, 3):
                _place(buf, snare, t, sr)
            _place(buf, hat, t, sr)
            if swing_hats:
                _place(buf, hat * 0.7, half, sr)
    if pad_melody:
        # simple chord pad + melody changing every bar (gives harmonic content / structure)
        chords = [220.0, 174.6, 261.6, 196.0]
        for b, t in enumerate(downbeats):
            end = downbeats[b + 1] if b + 1 < len(downbeats) else duration
            n = int((end - t) * sr)
            tt = np.arange(n) / sr
            f = chords[b % 4]
            env = np.minimum(1.0, tt * 20) * np.exp(-tt * 0.8)
            tone = 0.06 * env * (np.sin(2 * np.pi * f * tt) + 0.5 * np.sin(2 * np.pi * f * 1.5 * tt))
            _place(buf, tone, t, sr)
    buf = buf[: int(duration * sr)]
    peak = np.abs(buf).max()
    if peak > 0.95:
        buf *= 0.95 / peak
    stereo = np.stack([buf, buf * 0.98], axis=1).astype(np.float32)
    return stereo, sr, SynthTruth(beat_times=beats, bpm_segments=list(segments), downbeat_times=downbeats)


def with_leading_silence(audio: np.ndarray, sr: int, seconds: float) -> np.ndarray:
    pad = np.zeros((int(round(seconds * sr)), audio.shape[1]), dtype=audio.dtype)
    return np.concatenate([pad, audio], axis=0)


def write(path: str, audio: np.ndarray, sr: int) -> None:
    import soundfile as sf

    sf.write(path, audio, sr)


def song(bpm: float = 128.0, first_beat: float = 0.62, sr: int = 44100, seed: int = 3) -> tuple[np.ndarray, int, SynthTruth, list[tuple[str, int]]]:
    """A structured original test song: intro, verse, chorus, breakdown, chorus, outro.

    Returns (audio, sr, truth, layout) where layout is a list of (label, bars).
    """
    layout = [("Intro", 8), ("Verse", 16), ("Chorus", 16), ("Breakdown", 8), ("Verse", 8), ("Chorus", 16), ("Outro", 8)]
    style = {"Intro": ("sparse", 0.6), "Verse": ("rock", 0.7), "Chorus": ("four", 1.0), "Breakdown": ("sparse", 0.5), "Outro": ("sparse", 0.5)}
    period = 60.0 / bpm
    parts = []
    lead = np.zeros((int(round(first_beat * sr)), 2), dtype=np.float32)
    parts.append(lead)
    beats: list[float] = []
    downbeats: list[float] = []
    t = first_beat
    for i, (label, bars) in enumerate(layout):
        st, gain = style[label]
        dur = bars * 4 * period
        a, _, tr = drum_track(bpm=bpm, duration=dur + 0.3, first_beat=0.0, sr=sr, style=st, seed=seed + i, pad_melody=True)
        n = int(round(dur * sr))
        seg = a[:n] * gain
        if label == "Chorus":
            # brighter lead line for the chorus (harmonic content that repeats)
            tt = np.arange(n) / sr
            mel = np.array([440, 494, 523, 587, 523, 494, 440, 392])
            f = mel[(tt / (2 * period)).astype(int) % len(mel)]
            seg = seg + (0.08 * np.sin(2 * np.pi * np.cumsum(f) / sr))[:, None].astype(np.float32)
        parts.append(seg.astype(np.float32))
        beats += [t + k * period for k in range(bars * 4)]
        downbeats += [t + k * 4 * period for k in range(bars)]
        t += bars * 4 * period
    parts.append(np.zeros((sr, 2), dtype=np.float32))
    audio = np.concatenate(parts, axis=0)
    peak = np.abs(audio).max()
    if peak > 0.95:
        audio *= 0.95 / peak
    return audio, sr, SynthTruth(beat_times=beats, bpm_segments=[(first_beat, bpm)], downbeat_times=downbeats), layout
