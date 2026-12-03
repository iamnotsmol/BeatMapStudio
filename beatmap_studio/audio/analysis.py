"""Audio analysis: tempo, beat phase, variable tempo, musical features.

This replaces the ArrowVortex step with real signal analysis:

1. A fine-resolution spectral-flux onset function (2.9 ms hop) split into
   low / mid / high bands.
2. Onset events are detected and their attack times refined in the time
   domain (half-rise point of a 1 ms amplitude envelope) for millisecond
   accuracy.
3. Tempo candidates come from the autocorrelation of the onset function;
   each candidate is refined with a harmonic comb (circular coherence of
   onset times at 1x, 2x and 4x the beat rate), which gives sub-0.01 BPM
   resolution on full songs.
4. Octave (half/double time) is chosen from metrical evidence – whether the
   faster grid's off-beats actually contain onsets – combined with a mild
   preference for typical Beat Saber tempi; it is never chosen just because
   a faster grid "hits more onsets".
5. Beat phase uses the 2x harmonic (robust to off-beat hi-hats), then the
   on/off-beat ambiguity is resolved with low-frequency (kick/bass) energy.
6. Tempo stability is measured by local phase drift. If the song drifts or
   changes tempo, a beat tracker anchored on local tempo estimates is fitted
   with a continuous piecewise-linear tempo map (exactly representable as
   v3 ``bpmEvents``).

Confidence values are heuristic estimates, labelled as such in the UI.
"""
from __future__ import annotations

import math
import threading
from dataclasses import asdict, dataclass, field
from typing import Callable

import numpy as np

from ..core.errors import AudioError, CancelledError
from ..core.timing import TimingModel

SR = 22050
HOP = 64  # 2.9 ms
N_FFT = 512
FPS = SR / HOP

ProgressFn = Callable[[str, float], None]


# ---------------------------------------------------------------- dataclasses
@dataclass
class TempoCandidate:
    bpm: float
    score: float
    relation: str  # "primary", "half", "double", "3/2", "2/3", "alt"

    def to_dict(self):
        return asdict(self)


@dataclass
class OnsetEvent:
    t: float  # source time (s)
    strength: float
    low: float
    mid: float
    high: float
    harmonic: float  # 0..1 share of harmonic energy around the event
    kind: str = "other"  # kick / snare / hihat / melodic / other


@dataclass
class AnalysisResult:
    duration: float = 0.0
    bpm: float = 120.0
    candidates: list[TempoCandidate] = field(default_factory=list)
    confidence: float = 0.0  # 0..1 heuristic estimate
    first_beat_time: float = 0.0  # source seconds of a grid beat near the start
    downbeat_time: float = 0.0
    beats_per_bar: int = 4
    tempo_segments: list[tuple[float, float]] = field(default_factory=list)  # (source time, bpm)
    is_variable: bool = False
    stability: float = 1.0  # 0..1
    drift_ms: float = 0.0  # max phase drift of a constant grid vs. local beats
    first_sound_time: float = 0.0
    last_sound_time: float = 0.0
    onsets: list[OnsetEvent] = field(default_factory=list)
    # frame-level curves (hop = curve_hop seconds)
    curve_hop: float = 0.0
    energy: list[float] = field(default_factory=list)
    low_energy: list[float] = field(default_factory=list)
    mid_energy: list[float] = field(default_factory=list)
    high_energy: list[float] = field(default_factory=list)
    harmonic_ratio: list[float] = field(default_factory=list)
    vocal_energy: list[float] = field(default_factory=list)
    novelty: list[float] = field(default_factory=list)  # 2 Hz
    feat2hz: list[list[float]] = field(default_factory=list)  # 2 Hz frames x features (normalised)
    local_tempo_times: list[float] = field(default_factory=list)
    local_tempo_bpms: list[float] = field(default_factory=list)
    beat_times: list[float] = field(default_factory=list)  # tracked beats (source time)
    warnings: list[str] = field(default_factory=list)
    version: int = 1

    # ---- helpers
    def timing_model(self, trim_leading_beats: int = 0) -> TimingModel:
        segs = self.tempo_segments or [(self.first_beat_time, self.bpm)]
        return TimingModel.from_source_grid(
            first_beat_source_time=segs[0][0],
            segments=segs,
            beats_per_bar=self.beats_per_bar,
            downbeat_source_time=self.downbeat_time,
            trim_leading_beats=trim_leading_beats,
        )

    @property
    def confidence_label(self) -> str:
        c = self.confidence
        if c >= 0.75:
            return "High (estimate)"
        if c >= 0.5:
            return "Medium (estimate)"
        return "Low (estimate) – please review"

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "AnalysisResult":
        r = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k not in ("candidates", "onsets")})
        r.candidates = [TempoCandidate(**c) for c in d.get("candidates", [])]
        r.onsets = [OnsetEvent(**o) for o in d.get("onsets", [])]
        r.tempo_segments = [tuple(x) for x in d.get("tempo_segments", [])]
        return r

    def curve_at(self, name: str, t: float) -> float:
        arr = getattr(self, name)
        if not arr or self.curve_hop <= 0:
            return 0.0
        i = int(t / self.curve_hop)
        return float(arr[min(max(i, 0), len(arr) - 1)])

    def curve_mean(self, name: str, t0: float, t1: float) -> float:
        arr = getattr(self, name)
        if not arr or self.curve_hop <= 0:
            return 0.0
        i0 = max(0, int(t0 / self.curve_hop))
        i1 = min(len(arr), max(i0 + 1, int(t1 / self.curve_hop)))
        seg = arr[i0:i1]
        return float(np.mean(seg)) if len(seg) else 0.0


class _Ctx:
    def __init__(self, progress: ProgressFn | None, cancel: threading.Event | None):
        self.progress = progress
        self.cancel = cancel

    def step(self, msg: str, frac: float) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise CancelledError("Analysis cancelled")
        if self.progress:
            self.progress(msg, frac)


# ------------------------------------------------------------- signal basics
def load_mono(path: str, sr: int = SR) -> np.ndarray:
    import soundfile as sf

    try:
        data, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
    except Exception as exc:
        raise AudioError(f"Could not read working audio: {exc}") from exc
    y = data.mean(axis=1)
    if file_sr != sr:
        import librosa

        y = librosa.resample(y, orig_sr=file_sr, target_sr=sr, res_type="soxr_hq")
    return y.astype(np.float32)


def _onset_bands(y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Fine spectral flux, total and per band (low <200 Hz, mid, high >5 kHz)."""
    import librosa

    S = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP, center=True)) ** 2
    mel = librosa.feature.melspectrogram(S=S, sr=SR, n_mels=48, fmin=30, fmax=11000)
    logm = np.log1p(1000.0 * mel / (mel.max() + 1e-12))
    # vibrato suppression: compare with max over neighbouring bands of previous frame
    ref = np.maximum.reduce([np.roll(logm, 1, axis=0), logm, np.roll(logm, -1, axis=0)])
    lag = 2
    flux = np.maximum(0.0, logm[:, lag:] - ref[:, :-lag])
    flux = np.pad(flux, ((0, 0), (lag, 0)))
    freqs = librosa.mel_frequencies(n_mels=48, fmin=30, fmax=11000)
    low = flux[freqs < 200].sum(axis=0)
    mid = flux[(freqs >= 200) & (freqs < 5000)].sum(axis=0)
    high = flux[freqs >= 5000].sum(axis=0)
    total = flux.sum(axis=0)
    return total, low, mid, high


def _normalise(x: np.ndarray) -> np.ndarray:
    m = np.percentile(x, 99.5) if x.size else 1.0
    return x / (m + 1e-9)


def _detect_events(env: np.ndarray) -> np.ndarray:
    """Peak-pick onset frames from the fine onset function."""
    import librosa

    e = _normalise(env)
    pre = int(0.03 * FPS)
    wait = int(0.045 * FPS)
    peaks = librosa.util.peak_pick(
        e, pre_max=pre, post_max=pre, pre_avg=int(0.1 * FPS), post_avg=int(0.1 * FPS), delta=0.06, wait=wait
    )
    return np.asarray(peaks, dtype=int)


def _refine_attack_times(y: np.ndarray, coarse_t: np.ndarray) -> np.ndarray:
    """Refine onset times to the half-rise point of a 1 ms amplitude envelope."""
    win = max(1, int(0.001 * SR))
    a = np.abs(y)
    # 1 ms moving max approximated by max-pooling
    n = a.size // win
    pooled = a[: n * win].reshape(n, win).max(axis=1)
    out = coarse_t.copy()
    bin_s = win / SR  # duration of one pooled bin (~1 ms)
    for i, t in enumerate(coarse_t):
        c = int(t / bin_s)  # pooled index
        s0, s1 = c - int(0.035 / bin_s), c + int(0.030 / bin_s)
        if s0 < 0 or s1 >= n:
            continue
        seg = pooled[s0:s1]
        pk_i = int(np.argmax(seg))
        if pk_i < 5:
            continue
        pre = float(np.median(seg[: max(3, min(pk_i - 2, 12))]))
        peak = float(seg[pk_i])
        if peak <= pre * 1.5:
            continue
        thr = pre + 0.5 * (peak - pre)
        idx = np.where(seg[: pk_i + 1] >= thr)[0]
        if idx.size == 0:
            continue
        k = int(idx[0])
        # linear interpolation inside the 1 ms bin
        if k > 0 and seg[k] > seg[k - 1]:
            frac = (thr - seg[k - 1]) / (seg[k] - seg[k - 1])
        else:
            frac = 0.5
        out[i] = (s0 + k - 1 + frac + 0.5) * bin_s
    return out


def _comb(times: np.ndarray, w: np.ndarray, bpms: np.ndarray, harmonics=(1, 2, 4), hw=(1.0, 0.6, 0.3)) -> np.ndarray:
    """Harmonic circular-coherence score for each BPM in ``bpms``."""
    ws = w.sum() + 1e-12
    score = np.zeros(len(bpms))
    for h, k in zip(harmonics, hw):
        ph = 2j * np.pi * np.outer(bpms / 60.0 * h, times)
        score += k * np.abs(np.exp(ph) @ w) / ws
    return score / sum(hw)


def _phase(times: np.ndarray, w: np.ndarray, bpm: float, harmonic: int) -> tuple[float, float]:
    """Return (offset_seconds within one period of the harmonic grid, coherence)."""
    period = 60.0 / bpm / harmonic
    z = (w * np.exp(2j * np.pi * times / period)).sum() / (w.sum() + 1e-12)
    ang = np.angle(z) % (2 * np.pi)
    return ang / (2 * np.pi) * period, float(np.abs(z))


def _grid_strength(times: np.ndarray, w: np.ndarray, bpm: float, offset: float, frac: float, tol: float = 0.025) -> float:
    """Mean onset weight per grid slot at ``offset + (k + frac) * period``."""
    period = 60.0 / bpm
    rel = (times - offset) / period - frac
    d = np.abs(rel - np.round(rel)) * period
    hit = d < tol
    n_slots = max(1.0, (times.max() - times.min()) / period) if times.size else 1.0
    return float(w[hit].sum() / n_slots)


# ------------------------------------------------------------------- tempo
def _autocorr_candidates(env: np.ndarray, lo_bpm=50.0, hi_bpm=260.0, n=8) -> list[tuple[float, float]]:
    import librosa

    # downsample envelope to ~172 fps for autocorrelation speed
    f = 4
    e = env[: env.size // f * f].reshape(-1, f).mean(axis=1)
    fps = FPS / f
    e = e - e.mean()
    max_lag = int(fps * 60.0 / lo_bpm) + 2
    ac = librosa.autocorrelate(e, max_size=max_lag)
    ac = ac / (ac[0] + 1e-12)
    lags = np.arange(ac.size)
    valid = (lags >= fps * 60.0 / hi_bpm) & (lags <= fps * 60.0 / lo_bpm)
    peaks = [i for i in range(1, ac.size - 1) if valid[i] and ac[i] >= ac[i - 1] and ac[i] >= ac[i + 1] and ac[i] > 0]
    out = []
    for i in peaks:
        # parabolic interpolation
        a, b, c = ac[i - 1], ac[i], ac[i + 1]
        den = a - 2 * b + c
        off = 0.5 * (a - c) / den if den != 0 else 0.0
        lag = i + off
        out.append((60.0 * fps / lag, float(b)))
    out.sort(key=lambda x: -x[1])
    return out[:n]


def _refine_bpm(times, w, bpm, span=0.03) -> tuple[float, float]:
    grid = bpm * (1 + np.linspace(-span, span, 601))
    sc = _comb(times, w, grid)
    i = int(np.argmax(sc))
    b = grid[i]
    dur = max(10.0, float(times.max() - times.min())) if times.size else 60.0
    # fine search: peak width ~ bpm * period / duration
    width = max(0.002, 3.0 * b * (60.0 / b) / dur)
    grid2 = b + np.linspace(-width, width, 401)
    sc2 = _comb(times, w, grid2)
    j = int(np.argmax(sc2))
    return float(grid2[j]), float(sc2[j])


def _snap_bpm(times, w, bpm, duration) -> float:
    """Prefer a 'round' BPM if it differs by < 8 ms total drift over the song."""
    for step in (1.0, 0.5, 0.25, 0.1, 0.05, 0.01):
        cand = round(bpm / step) * step
        drift = abs(1 - bpm / cand) * duration
        if drift < 0.008:
            return float(cand)
    return round(bpm, 3)


def _prior(bpm: float) -> float:
    """Mild preference for typical Beat Saber tempi (log-normal around 128 BPM)."""
    return float(np.exp(-0.5 * (np.log2(bpm / 128.0) / 0.9) ** 2))


def _choose_octave(times, w, wlow, base_bpm, duration) -> tuple[float, list[TempoCandidate]]:
    """Choose between half/normal/double time using metrical evidence."""
    rel = {"half": 0.5, "primary": 1.0, "double": 2.0, "2/3": 2.0 / 3.0, "3/2": 1.5}
    info = {}
    for name, r in rel.items():
        b = base_bpm * r
        if not (40 <= b <= 320):
            continue
        rb, sc = _refine_bpm(times, w, b, span=0.01)
        off2, _ = _phase(times, w, rb, 2)
        # strength on the beat grid vs. on the in-between half-beats
        p = 60.0 / rb
        cands = [off2, off2 + p / 2]
        on = max(_grid_strength(times, w, rb, o, 0.0) for o in cands)
        best_o = max(cands, key=lambda o: _grid_strength(times, w, rb, o, 0.0))
        off = _grid_strength(times, w, rb, best_o, 0.5)
        info[name] = (rb, sc, on, off)

    def support(name):
        # How much of the faster grid's slots actually have onsets
        rb, sc, on, off = info[name]
        return off / (on + 1e-9)

    chosen = "primary"
    # Consider going to double time only if the current grid's half-beats are
    # strongly populated (comparable to the beats) AND tempo is slow.
    if "double" in info:
        b2 = info["double"][0]
        sp = support("primary")
        bp0 = info["primary"][0]
        if b2 <= 210 and ((sp > 0.75 and _prior(b2) > _prior(bp0)) or (bp0 < 75 and sp > 0.3)):
            chosen = "double"
    # Consider half time if the primary tempo is very fast and its off-beats are weak
    if chosen == "primary" and "half" in info:
        bp = info["primary"][0]
        sp = support("half")  # half grid's offbeats == primary's every other beat
        if bp > 205 or (bp > 170 and sp < 0.35):
            chosen = "half"
    cands = []
    for name, (rb, sc, on, off) in info.items():
        score = sc * _prior(rb)
        cands.append(TempoCandidate(bpm=round(rb, 3), score=round(float(score), 4), relation=name))
    primary_bpm = info[chosen][0]
    # Re-label relations relative to the chosen tempo
    out = []
    for c in cands:
        r = c.bpm / primary_bpm
        label = "primary"
        for nm, val in (("half", 0.5), ("double", 2.0), ("2/3", 2 / 3), ("3/2", 1.5), ("1/4", 0.25), ("x4", 4.0)):
            if abs(r - val) < 0.02:
                label = nm
        if abs(r - 1) < 0.01:
            label = "primary"
        out.append(TempoCandidate(c.bpm, c.score, label))
    out.sort(key=lambda c: (c.relation != "primary", -c.score))
    return primary_bpm, out


# ----------------------------------------------------------- variable tempo
def _local_phase_drift(times, w, bpm, offset, duration, win=10.0, hop=5.0):
    """Local phase deviation (s) of onsets vs. a constant grid, per window."""
    period = 60.0 / bpm
    centers, devs, cohs = [], [], []
    t = 0.0
    while t + win * 0.5 < duration:
        m = (times >= t) & (times < t + win)
        if m.sum() >= 6:
            # use 2x harmonic phase (robust to off-beats), relative to global
            rel = times[m] - offset
            z = (w[m] * np.exp(2j * np.pi * rel / (period / 2))).sum() / (w[m].sum() + 1e-12)
            dev = np.angle(z) / (2 * np.pi) * (period / 2)
            centers.append(t + win / 2)
            devs.append(dev)
            cohs.append(abs(z))
        t += hop
    devs = np.array(devs)
    if devs.size:
        # unwrap in units of half-periods
        devs = np.unwrap(devs * 2 * np.pi / (period / 2)) * (period / 2) / (2 * np.pi)
    return np.array(centers), devs, np.array(cohs)


def _local_tempos(times, w, bpm, duration, win=12.0, hop=4.0):
    centers, bpms = [], []
    t = 0.0
    while t + win * 0.5 < duration:
        m = (times >= t) & (times < t + win)
        if m.sum() >= 8:
            grid = bpm * np.exp(np.linspace(np.log(0.62), np.log(1.6), 500))
            sc = _comb(times[m], w[m], grid)
            # fold to octave nearest to global
            b = grid[int(np.argmax(sc))]
            while b > bpm * 1.41:
                b /= 2
            while b < bpm / 1.41:
                b *= 2
            b, _ = _refine_bpm(times[m], w[m], b, span=0.02)
            centers.append(t + win / 2)
            bpms.append(b)
        t += hop
    return np.array(centers), np.array(bpms)


def _track_beats(env, bpm_regions, duration):
    """Beat tracking per tempo region with librosa's DP tracker."""
    import librosa

    beats = []
    for (t0, t1, b) in bpm_regions:
        i0, i1 = int(t0 * FPS), int(min(duration, t1) * FPS)
        if i1 - i0 < FPS * 4:
            continue
        seg = env[i0:i1]
        _, bt = librosa.beat.beat_track(onset_envelope=seg, sr=SR, hop_length=HOP, bpm=b, tightness=400, trim=False, units="time")
        bt = np.asarray(bt) + t0
        for x in bt:
            if not beats or x - beats[-1] > 0.6 * 60.0 / b:
                beats.append(float(x))
    return np.array(beats)


def _snap_beats_to_onsets(beats, times, w, tol=0.035):
    out = beats.copy()
    for i, b in enumerate(beats):
        m = np.abs(times - b) < tol
        if m.any():
            j = np.argmax(np.where(m, w, -1))
            out[i] = times[j]
    return out


def _piecewise_tempo(beat_times: np.ndarray, max_resid=0.012, min_beats=8) -> list[tuple[float, float]]:
    """Fit a continuous piecewise-linear beat-index->time model.

    Returns tempo segments ``(start_time, bpm)``. Segment boundaries are at
    integer beats so the result maps directly to bpmEvents.
    """
    n = beat_times.size
    if n < 4:
        return []
    idx = np.arange(n, dtype=float)
    knots = [0]
    start = 0
    while start < n - 1:
        end = min(n - 1, start + min_beats)
        best_end = end
        while end <= n - 1:
            x, y = idx[start : end + 1], beat_times[start : end + 1]
            A = np.vstack([x, np.ones_like(x)]).T
            coef, *_ = np.linalg.lstsq(A, y, rcond=None)
            res = np.abs(A @ coef - y).max()
            if res > max_resid:
                break
            best_end = end
            end += 1
        if best_end >= n - 1 or n - 1 - best_end < min_beats // 2:
            break
        knots.append(best_end)
        start = best_end
    knots.append(n - 1)
    knots = sorted(set(knots))
    # Continuous linear spline fit with hinge basis
    cols = [np.ones(n), idx]
    for k in knots[1:-1]:
        cols.append(np.maximum(0, idx - k))
    A = np.vstack(cols).T
    coef, *_ = np.linalg.lstsq(A, beat_times, rcond=None)
    fit = A @ coef

    def slope_at(i):
        s = coef[1]
        for j, k in enumerate(knots[1:-1]):
            if i >= k:
                s += coef[2 + j]
        return s

    segs = []
    for k in knots[:-1]:
        s = slope_at(k)
        if s <= 0:
            continue
        segs.append((float(fit[k]), 60.0 / s))
    # merge segments with nearly identical tempo
    merged = []
    for t, b in segs:
        if merged and abs(merged[-1][1] - b) / b < 0.002:
            continue
        merged.append((t, b))
    return merged


# -------------------------------------------------------------- features
def _frame_features(y: np.ndarray, ctx: _Ctx):
    import librosa

    hop = 512
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    ctx.step("Separating harmonic and percussive content", 0.62)
    H, P = librosa.decompose.hpss(S, margin=1.0)
    freqs = librosa.fft_frequencies(sr=SR, n_fft=2048)
    pw = S ** 2
    energy = np.sqrt(pw.mean(axis=0))
    low = np.sqrt(pw[freqs < 150].mean(axis=0))
    mid = np.sqrt(pw[(freqs >= 150) & (freqs < 4000)].mean(axis=0))
    high = np.sqrt(pw[freqs >= 4000].mean(axis=0))
    hsum, psum = (H ** 2).sum(axis=0), (P ** 2).sum(axis=0)
    harm_ratio = hsum / (hsum + psum + 1e-12)
    vocal_band = (freqs >= 300) & (freqs < 3400)
    vocal = np.sqrt((H[vocal_band] ** 2).mean(axis=0))

    def smooth_norm(x, k=9):
        if x.size > k:
            x = np.convolve(x, np.ones(k) / k, mode="same")
        return x / (np.percentile(x, 98) + 1e-9)

    chroma = librosa.feature.chroma_stft(S=pw, sr=SR, hop_length=hop)
    mfcc = librosa.feature.mfcc(S=librosa.power_to_db(librosa.feature.melspectrogram(S=pw, sr=SR, n_mels=64)), n_mfcc=13)
    return {
        "hop": hop / SR,
        "energy": smooth_norm(energy),
        "low": smooth_norm(low),
        "mid": smooth_norm(mid),
        "high": smooth_norm(high),
        "harm": np.convolve(harm_ratio, np.ones(9) / 9, mode="same"),
        "vocal": smooth_norm(vocal),
        "chroma": chroma,
        "mfcc": mfcc,
    }


def _classify(ev: OnsetEvent) -> str:
    tot = ev.low + ev.mid + ev.high + 1e-9
    lo, mi, hi = ev.low / tot, ev.mid / tot, ev.high / tot
    if ev.harmonic > 0.75 and lo < 0.35:
        return "melodic"
    if lo > 0.45:
        return "kick"
    if hi > 0.5 and ev.strength < 0.5:
        return "hihat"
    if mi > 0.4 and hi > 0.15:
        return "snare"
    if hi > 0.55:
        return "hihat"
    return "other"


# ------------------------------------------------------------------ main
def analyze(
    working_wav: str,
    progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    detect_variable: bool = True,
    bpm_hint: float | None = None,
) -> AnalysisResult:
    ctx = _Ctx(progress, cancel)
    ctx.step("Loading audio", 0.02)
    y = load_mono(working_wav)
    duration = y.size / SR
    if duration < 5.0:
        raise AudioError("Audio is shorter than 5 seconds – too short to analyse.")
    res = AnalysisResult(duration=duration)

    a = np.abs(y)
    thr = 10 ** (-50 / 20)
    loud = np.where(a > thr)[0]
    res.first_sound_time = float(loud[0] / SR) if loud.size else 0.0
    res.last_sound_time = float(loud[-1] / SR) if loud.size else duration

    ctx.step("Computing onset function", 0.08)
    total, low, mid, high = _onset_bands(y)

    ctx.step("Detecting onsets", 0.18)
    frames = _detect_events(total)
    if frames.size < 8:
        raise AudioError("Too few rhythmic events detected – the audio may be silent or non-rhythmic.")
    coarse_t = frames / FPS
    times = _refine_attack_times(y, coarse_t)
    tn = _normalise(total)
    w = tn[frames]
    wl = _normalise(low)[frames]
    wm = _normalise(mid)[frames]
    wh = _normalise(high)[frames]
    # weights for timing: emphasise strong events, compress extremes
    wt = np.clip(w, 0, 2.0) ** 1.5

    ctx.step("Estimating tempo candidates", 0.28)
    if bpm_hint:
        base = float(bpm_hint)
    else:
        acc = _autocorr_candidates(total)
        if not acc:
            # only slow (bar-level) periodicity: search lower and fold into range
            acc = [(b * 2 ** math.ceil(math.log2(70.0 / b)), v) for b, v in _autocorr_candidates(total, lo_bpm=15.0, hi_bpm=70.0)]
        if not acc:
            raise AudioError("No periodicity found – tempo could not be estimated.")
        # rank AC candidates by comb score with a mild prior
        scored = []
        for b, acv in acc:
            rb, sc = _refine_bpm(times, wt, b, span=0.02)
            scored.append((sc * (0.5 + acv) * _prior(rb), rb))
        scored.sort(reverse=True)
        base = scored[0][1]

    ctx.step("Resolving half-time / double-time", 0.36)
    if bpm_hint:
        bpm, cands = _refine_bpm(times, wt, base, span=0.01)[0], []
        cands = [TempoCandidate(round(bpm, 3), 1.0, "primary")]
        for nm, r in (("half", 0.5), ("double", 2.0)):
            cands.append(TempoCandidate(round(bpm * r, 3), 0.0, nm))
    else:
        bpm, cands = _choose_octave(times, wt, wl, base, duration)
    bpm, coh = _refine_bpm(times, wt, bpm, span=0.004)

    ctx.step("Detecting beat phase", 0.42)
    period = 60.0 / bpm
    off2, coh2 = _phase(times, wt, bpm, 2)
    options = [off2 % period, (off2 + period / 2) % period]
    lowscore = [_grid_strength(times, wl + 0.3 * wm, bpm, o, 0.0) for o in options]
    offset = options[int(np.argmax(lowscore))]
    # fine phase refinement using only events close to the grid
    rel = (times - offset) / period
    dev = (rel - np.round(rel)) * period
    near = np.abs(dev) < 0.03
    if near.sum() >= 4:
        offset += float(np.average(dev[near], weights=wt[near]))

    # first beat: first grid beat at/after the first sound with onset support
    first_sound = res.first_sound_time
    k0 = math.ceil((first_sound - offset) / period - 0.25)
    res.first_beat_time = float(offset + k0 * period)

    ctx.step("Measuring tempo stability", 0.48)
    centers, devs, cohs = _local_phase_drift(times, wt, bpm, offset, duration)
    drift = float(devs.max() - devs.min()) if devs.size else 0.0
    res.drift_ms = drift * 1000.0
    lt_c, lt_b = _local_tempos(times, wt, bpm, duration)
    res.local_tempo_times = lt_c.tolist()
    res.local_tempo_bpms = lt_b.tolist()

    segments = [(res.first_beat_time, bpm)]
    variable = False
    if detect_variable and (drift > 0.025 or (lt_b.size and np.mean(np.abs(lt_b - bpm) / bpm > 0.03) > 0.2)):
        ctx.step("Building variable tempo map", 0.52)
        # tempo regions from local estimates
        regions = []
        if lt_b.size:
            cur_s, cur_b, vals = 0.0, lt_b[0], [lt_b[0]]
            for c, b in zip(lt_c[1:], lt_b[1:]):
                if abs(b - np.median(vals)) / b > 0.04:
                    regions.append((cur_s, c - 2.0, float(np.median(vals))))
                    cur_s, vals = c - 2.0, [b]
                else:
                    vals.append(b)
            regions.append((cur_s, duration, float(np.median(vals))))
        else:
            regions = [(0.0, duration, bpm)]
        bt = _track_beats(total, regions, duration)
        bt = bt[bt >= res.first_sound_time - 0.05]
        if bt.size >= 16:
            bt = _snap_beats_to_onsets(bt, times, wt)
            segs = _piecewise_tempo(bt)
            # keep the variable map only if it explains the beats meaningfully better
            const_resid = _const_resid(bt, bpm, offset)
            if len(segs) > 1 and const_resid > 0.02:
                variable = True
                # Snap segment tempi to 0.001 and keep first segment's start as first beat
                segments = [(round(t, 4), round(b, 3)) for t, b in segs]
                res.beat_times = bt.tolist()
    res.is_variable = variable
    res.tempo_segments = segments if variable else [(res.first_beat_time, _snap_bpm(times, wt, bpm, duration))]
    res.bpm = res.tempo_segments[0][1] if not variable else float(np.median([b for _, b in segments]))
    if not variable:
        # recompute phase for the snapped bpm
        snapped = res.tempo_segments[0][1]
        if abs(snapped - bpm) > 1e-6:
            p2 = 60.0 / snapped
            rel = (times - res.first_beat_time) / p2
            dev = (rel - np.round(rel)) * p2
            near = np.abs(dev) < 0.03
            if near.sum() >= 4:
                fb = res.first_beat_time + float(np.average(dev[near], weights=wt[near]))
                res.tempo_segments = [(fb, snapped)]
                res.first_beat_time = fb
        res.bpm = snapped
    else:
        res.first_beat_time = segments[0][0]

    # Stability & confidence (heuristic)
    stability = float(np.clip(1.0 - drift / 0.06, 0, 1)) if not variable else 0.5
    res.stability = stability
    on = _grid_strength(times, wt, res.tempo_segments[0][1], res.first_beat_time, 0.0)
    total_w = wt.sum() / max(1.0, duration / period)
    grid_share = float(np.clip(on / (total_w + 1e-9), 0, 1))
    octave_margin = 1.0
    prim = [c for c in cands if c.relation == "primary"]
    others = [c for c in cands if c.relation in ("half", "double")]
    if prim and others:
        best_other = max(others, key=lambda c: c.score)
        octave_margin = float(np.clip((prim[0].score - best_other.score) / (prim[0].score + 1e-9) * 4, 0, 1))
        if best_other.score >= prim[0].score * 0.9:
            res.warnings.append(
                f"Half/double-time ambiguity: {prim[0].bpm:g} BPM or {best_other.bpm:g} BPM are both plausible. "
                "The beat grid is aligned either way; choose the one that matches how you want to map."
            )
    conf = 0.45 * min(1.0, coh * 1.6) + 0.25 * stability + 0.2 * grid_share + 0.1 * octave_margin
    if octave_margin == 0.0:
        conf = min(conf, 0.7)
    if variable:
        conf = min(conf, 0.6)
        res.warnings.append("Tempo varies through the song – a tempo map with BPM changes was created. Please verify.")
    if drift > 0.015 and not variable:
        res.warnings.append(f"Beat grid drifts up to {drift * 1000:.0f} ms against detected onsets.")
    res.confidence = round(float(np.clip(conf, 0, 1)), 3)
    res.candidates = cands

    ctx.step("Detecting downbeats", 0.56)
    feats = _frame_features(y, ctx)
    res.downbeat_time = _downbeat(res, times, wl, feats)

    ctx.step("Classifying musical events", 0.75)
    hop_s = feats["hop"]
    res.curve_hop = hop_s
    for name, key in (("energy", "energy"), ("low_energy", "low"), ("mid_energy", "mid"), ("high_energy", "high"),
                      ("harmonic_ratio", "harm"), ("vocal_energy", "vocal")):
        setattr(res, name, np.round(feats[key].astype(float), 4).tolist())
    events = []
    harm = feats["harm"]
    for t, s, l, m_, h in zip(times, w, wl, wm, wh):
        hi = min(len(harm) - 1, int(t / hop_s))
        ev = OnsetEvent(t=round(float(t), 5), strength=round(float(min(s, 3.0)), 4), low=round(float(l), 4),
                        mid=round(float(m_), 4), high=round(float(h), 4), harmonic=round(float(harm[hi]), 3))
        ev.kind = _classify(ev)
        events.append(ev)
    res.onsets = events

    ctx.step("Computing novelty for structure", 0.85)
    nov, X = _novelty(feats)
    res.novelty = nov.round(4).tolist()
    res.feat2hz = X.T.round(3).tolist()
    ctx.step("Analysis complete", 1.0)
    return res


def _const_resid(bt: np.ndarray, bpm: float, offset: float) -> float:
    period = 60.0 / bpm
    idx = np.round((bt - offset) / period)
    A = np.vstack([idx, np.ones_like(idx)]).T
    coef, *_ = np.linalg.lstsq(A, bt, rcond=None)
    return float(np.percentile(np.abs(A @ coef - bt), 90))


def _downbeat(res: AnalysisResult, times, wl, feats) -> float:
    """Pick the bar phase (0..3) with the strongest low-end onsets + harmony changes."""
    bpm = res.tempo_segments[0][1]
    period = 60.0 / bpm
    fb = res.first_beat_time
    chroma = feats["chroma"]
    hop = feats["hop"]
    scores = []
    for k in range(res.beats_per_bar):
        s = 0.0
        # kick evidence
        rel = (times - (fb + k * period)) / (period * res.beats_per_bar)
        near = np.abs(rel - np.round(rel)) * period * res.beats_per_bar < 0.04
        s += float(wl[near].sum())
        # harmonic change evidence
        nb = int((res.duration - fb) / (period * res.beats_per_bar))
        ch = 0.0
        for b in range(1, min(nb, 200)):
            t = fb + (k + b * res.beats_per_bar) * period
            i = int(t / hop)
            j = int((t - period) / hop)
            if 0 <= j and i + 2 < chroma.shape[1]:
                a1 = chroma[:, i : i + 2].mean(axis=1)
                a0 = chroma[:, max(0, j) : j + 2].mean(axis=1)
                ch += 1 - float(np.dot(a1, a0) / (np.linalg.norm(a1) * np.linalg.norm(a0) + 1e-9))
        s += ch * 2.0
        scores.append(s)
    k = int(np.argmax(scores))
    return float(fb + k * period)


def _novelty(feats) -> np.ndarray:
    """Checkerboard-kernel novelty on a self-similarity matrix of MFCC+chroma (2 Hz)."""
    hop = feats["hop"]
    step = max(1, int(0.5 / hop))
    X = np.vstack([feats["mfcc"][1:], feats["chroma"], feats["energy"][None, :] * 3])
    n = X.shape[1] // step
    if n < 8:
        return np.zeros(n), np.zeros((X.shape[0], n))
    X = X[:, : n * step].reshape(X.shape[0], n, step).mean(axis=2)
    X = (X - X.mean(axis=1, keepdims=True)) / (X.std(axis=1, keepdims=True) + 1e-9)
    Xn = X / (np.linalg.norm(X, axis=0, keepdims=True) + 1e-9)
    S = Xn.T @ Xn
    L = 16  # 8 s kernel half-width
    g = np.exp(-0.5 * (np.linspace(-2, 2, 2 * L)) ** 2)
    kern = np.outer(g, g) * np.outer(np.r_[-np.ones(L), np.ones(L)], np.r_[-np.ones(L), np.ones(L)])
    nov = np.zeros(n)
    Sp = np.pad(S, L, mode="constant")
    for i in range(n):
        nov[i] = (Sp[i : i + 2 * L, i : i + 2 * L] * kern).sum()
    nov = np.maximum(nov, 0)
    nov = nov / (nov.max() + 1e-9)
    return nov, Xn  # 2 Hz resolution
