"""Render audio previews with metronome or onset clicks mixed in.

The preview is rendered in *map time* (i.e. with the same shift applied as the
exported song.ogg), so what you hear is exactly what the beatmap will use.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.timing import TimingModel


def _click(sr: int, freq: float, ms: float = 25.0, amp: float = 0.6) -> np.ndarray:
    n = int(sr * ms / 1000)
    t = np.arange(n) / sr
    return (amp * np.sin(2 * np.pi * freq * t) * np.exp(-t * 180)).astype(np.float32)


def render_preview(
    working_wav: str | Path,
    out_wav: str | Path,
    tm: TimingModel,
    mode: str = "metronome",  # metronome | onsets | none
    onset_times_source: list[float] | None = None,
    subdivision: int = 1,
    click_gain: float = 0.8,
    music_gain: float = 0.8,
    start: float = 0.0,
    duration: float | None = None,
) -> Path:
    import soundfile as sf

    data, sr = sf.read(str(working_wav), dtype="float32", always_2d=True)
    shift = tm.audio_shift
    if shift > 0:
        data = np.concatenate([np.zeros((int(round(shift * sr)), data.shape[1]), np.float32), data])
    elif shift < 0:
        data = data[int(round(-shift * sr)) :]
    total = data.shape[0] / sr
    s0 = max(0.0, start)
    s1 = total if duration is None else min(total, s0 + duration)
    seg = data[int(s0 * sr) : int(s1 * sr)] * music_gain
    clicks = np.zeros(seg.shape[0], dtype=np.float32)
    hi, lo, sub = _click(sr, 1760), _click(sr, 1100), _click(sr, 900, amp=0.35)

    def place(t, c):
        i = int(round((t - s0) * sr))
        if 0 <= i < clicks.size:
            j = min(clicks.size, i + c.size)
            clicks[i:j] += c[: j - i]

    if mode == "metronome":
        b0, b1 = tm.time_to_beat(s0), tm.time_to_beat(s1)
        for b in tm.grid(max(0.0, b0), b1, subdivision):
            t = float(tm.beat_to_time(b))
            if abs(b - round(b)) > 1e-6:
                place(t, sub)
            else:
                place(t, hi if tm.is_downbeat(b) else lo)
    elif mode == "onsets" and onset_times_source:
        for ts in onset_times_source:
            place(ts + shift, lo)
    mix = seg + click_gain * clicks[:, None]
    peak = np.abs(mix).max() if mix.size else 1.0
    if peak > 0.99:
        mix /= peak / 0.99
    Path(out_wav).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), mix, sr, subtype="PCM_16")
    return Path(out_wav)
