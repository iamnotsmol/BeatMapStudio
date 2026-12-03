"""Authoritative timing model for BeatMap Studio.

Every component (playback, metronome, note generation, walls, lighting,
validation and export) converts between seconds and beats through
:class:`TimingModel`. There is exactly one source of truth.

Time domains
------------
* **source time** – seconds in the user's original audio file.
* **map time**    – seconds in the exported ``song.ogg``.
* **beat**        – musical beat position as written to the beatmap
  (``b`` fields in a v3 beatmap). Beat 0 is at map time 0.

Relationship::

    map_time = source_time + audio_shift

``audio_shift`` is positive when silence is prepended to the exported audio
(the usual case: it moves the first grid beat so that beat 0 lands exactly at
the start of ``song.ogg``) and negative when leading audio is trimmed.
Because the shift is baked into ``song.ogg``, the Info.dat song time offset is
always written as 0 – the offset is never applied twice.

Tempo map
---------
``bpm_changes`` is a list of ``(beat, bpm)`` with the first entry at beat 0.
This matches the v3 ``bpmEvents`` semantics: after an event at beat ``B``
with tempo ``m``, beat ``b`` occurs at ``t(B) + (b - B) * 60 / m``.

Subdivision notation
--------------------
``1/N`` means one beat divided into N equal parts (ChroMapper's "precision"
convention). With a 4/4 song, 1 beat = 1 quarter note, so 1/2 = eighth notes,
1/4 = sixteenth notes, 1/3 = eighth-note triplets, 1/6 = sixteenth triplets,
1/12 = 32nd-note triplets.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

import numpy as np

SUBDIVISIONS: dict[str, int] = {
    "1/1": 1,
    "1/2": 2,
    "1/3": 3,
    "1/4": 4,
    "1/6": 6,
    "1/8": 8,
    "1/12": 12,
    "1/16": 16,
}


@dataclass
class TimingModel:
    """Tempo map plus audio alignment."""

    bpm_changes: list[tuple[float, float]] = field(default_factory=lambda: [(0.0, 120.0)])
    audio_shift: float = 0.0  # seconds added to source time to get map time
    beats_per_bar: int = 4
    downbeat_beat: float = 0.0  # a beat index known to be a bar start (phase of bars)

    def __post_init__(self) -> None:
        self.normalise()

    # ------------------------------------------------------------------ setup
    def normalise(self) -> None:
        changes = sorted((float(b), float(m)) for b, m in self.bpm_changes)
        if not changes:
            changes = [(0.0, 120.0)]
        for _, m in changes:
            if not (m > 0 and math.isfinite(m)):
                raise ValueError(f"Invalid BPM value: {m}")
        if changes[0][0] != 0.0:
            # The tempo before the first change extends back to beat 0.
            changes.insert(0, (0.0, changes[0][1]))
        dedup: list[tuple[float, float]] = []
        for b, m in changes:
            if dedup and abs(dedup[-1][0] - b) < 1e-9:
                dedup[-1] = (b, m)
            elif dedup and abs(dedup[-1][1] - m) < 1e-9:
                continue  # redundant change
            else:
                dedup.append((b, m))
        self.bpm_changes = dedup
        self._beats = [b for b, _ in dedup]
        self._times = [0.0]
        for i in range(1, len(dedup)):
            pb, pm = dedup[i - 1]
            self._times.append(self._times[-1] + (dedup[i][0] - pb) * 60.0 / pm)

    @property
    def bpm(self) -> float:
        """Primary (Info.dat) BPM – the tempo at beat 0."""
        return self.bpm_changes[0][1]

    @property
    def is_variable(self) -> bool:
        return len(self.bpm_changes) > 1

    # --------------------------------------------------------- conversions
    def bpm_at_beat(self, beat: float) -> float:
        i = max(0, bisect.bisect_right(self._beats, beat) - 1)
        return self.bpm_changes[i][1]

    def bpm_at_time(self, t: float) -> float:
        i = max(0, bisect.bisect_right(self._times, t) - 1)
        return self.bpm_changes[i][1]

    def beat_to_time(self, beat):
        """Beat -> map time (seconds). Accepts scalars or arrays."""
        b = np.asarray(beat, dtype=float)
        idx = np.clip(np.searchsorted(self._beats, b, side="right") - 1, 0, None)
        bb = np.asarray(self._beats)[idx]
        tt = np.asarray(self._times)[idx]
        mm = np.asarray([m for _, m in self.bpm_changes])[idx]
        out = tt + (b - bb) * 60.0 / mm
        return float(out) if out.ndim == 0 else out

    def time_to_beat(self, t):
        """Map time (seconds) -> beat. Accepts scalars or arrays."""
        tv = np.asarray(t, dtype=float)
        idx = np.clip(np.searchsorted(self._times, tv, side="right") - 1, 0, None)
        bb = np.asarray(self._beats)[idx]
        tt = np.asarray(self._times)[idx]
        mm = np.asarray([m for _, m in self.bpm_changes])[idx]
        out = bb + (tv - tt) * mm / 60.0
        return float(out) if out.ndim == 0 else out

    def source_to_map_time(self, t):
        return np.asarray(t, dtype=float) + self.audio_shift if not np.isscalar(t) else t + self.audio_shift

    def map_to_source_time(self, t):
        return np.asarray(t, dtype=float) - self.audio_shift if not np.isscalar(t) else t - self.audio_shift

    def source_time_to_beat(self, t):
        return self.time_to_beat(self.source_to_map_time(t))

    def beat_to_source_time(self, b):
        return self.map_to_source_time(self.beat_to_time(b))

    def seconds_per_beat(self, beat: float) -> float:
        return 60.0 / self.bpm_at_beat(beat)

    def beats_between(self, t0: float, t1: float) -> float:
        return self.time_to_beat(t1) - self.time_to_beat(t0)

    # ----------------------------------------------------------- grid helpers
    def grid(self, start_beat: float, end_beat: float, subdivision: int = 1) -> np.ndarray:
        step = 1.0 / subdivision
        first = math.ceil(start_beat / step - 1e-9) * step
        n = max(0, int(math.floor((end_beat - first) / step + 1e-9)) + 1)
        return first + np.arange(n) * step

    def is_downbeat(self, beat: float, tol: float = 1e-3) -> bool:
        rel = (beat - self.downbeat_beat) / self.beats_per_bar
        return abs(rel - round(rel)) * self.beats_per_bar < tol

    def bar_of(self, beat: float) -> int:
        return int(math.floor((beat - self.downbeat_beat) / self.beats_per_bar + 1e-9))

    # ---------------------------------------------------------- serialisation
    def to_dict(self) -> dict:
        return {
            "bpm_changes": [list(x) for x in self.bpm_changes],
            "audio_shift": self.audio_shift,
            "beats_per_bar": self.beats_per_bar,
            "downbeat_beat": self.downbeat_beat,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TimingModel":
        return cls(
            bpm_changes=[tuple(x) for x in d.get("bpm_changes", [(0.0, 120.0)])],
            audio_shift=float(d.get("audio_shift", 0.0)),
            beats_per_bar=int(d.get("beats_per_bar", 4)),
            downbeat_beat=float(d.get("downbeat_beat", 0.0)),
        )

    # ------------------------------------------------------------- factories
    @classmethod
    def from_source_grid(
        cls,
        first_beat_source_time: float,
        segments: Sequence[tuple[float, float]] | None = None,
        bpm: float | None = None,
        beats_per_bar: int = 4,
        downbeat_source_time: float | None = None,
        trim_leading_beats: int = 0,
    ) -> "TimingModel":
        """Build a model from a beat grid measured in *source* time.

        ``first_beat_source_time`` is the source time of a reliable grid beat
        (it may be the first beat or any later beat). ``segments`` optionally
        gives tempo changes as ``(source_time, bpm)`` pairs where the first
        entry's time equals ``first_beat_source_time``.

        The grid is extended backwards in whole beats so that beat 0 lies at or
        before the start of the source audio; the audio is then shifted
        (silence prepended) so beat 0 is exactly map time 0. Optionally
        ``trim_leading_beats`` whole beats of leading audio are removed instead.
        """
        if segments is None:
            if bpm is None:
                raise ValueError("bpm or segments required")
            segments = [(first_beat_source_time, bpm)]
        segments = sorted(segments)
        bpm0 = segments[0][1]
        period = 60.0 / bpm0
        t0 = segments[0][0]
        n_back = math.ceil(t0 / period - 1e-9)  # beats from beat 0 to t0
        beat0_source = t0 - n_back * period  # in (-period, 0]
        beat0_source += trim_leading_beats * period
        shift = -beat0_source
        # Convert segment starts to beat positions.
        changes: list[tuple[float, float]] = [(0.0, bpm0)]
        cur_beat = float(n_back - trim_leading_beats)
        cur_time = t0
        cur_bpm = bpm0
        for st, m in segments[1:]:
            beat = cur_beat + (st - cur_time) * cur_bpm / 60.0
            changes.append((round(beat, 6), m))
            cur_beat, cur_time, cur_bpm = beat, st, m
        tm = cls(bpm_changes=changes, audio_shift=shift, beats_per_bar=beats_per_bar)
        if downbeat_source_time is not None:
            db = tm.source_time_to_beat(downbeat_source_time)
            tm.downbeat_beat = float(round(db) % beats_per_bar)
        return tm


def quantize_beat(beat: float, subdivisions: Iterable[int] = (4, 3)) -> tuple[float, int, float]:
    """Snap ``beat`` to the nearest position among the given subdivisions.

    Returns ``(snapped_beat, subdivision, error_in_beats)``. Coarser
    subdivisions win ties so straight rhythms are preferred over triplets.
    """
    best = None
    for n in sorted(subdivisions):
        snapped = round(beat * n) / n
        err = abs(snapped - beat)
        if best is None or err < best[2] - 1e-6:
            best = (snapped, n, err)
    assert best is not None
    return best
