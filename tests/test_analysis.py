"""BPM / offset / tempo-map accuracy on synthetic audio with known beat times."""
import numpy as np
import pytest

from beatmap_studio.audio import analysis, synth


def _beat_errors(tm, truth):
    bt = np.array(truth.beat_times)
    pb = tm.source_time_to_beat(bt)
    spb = 60.0 / np.array([tm.bpm_at_beat(b) for b in pb])
    return np.abs(pb - np.round(pb)) * spb


@pytest.mark.parametrize("bpm,first,style", [(120, 0.37, "rock"), (95, 0.81, "click"), (174, 0.25, "rock"),
                                             (123.45, 0.66, "rock"), (100, 0.5, "sparse")])
def test_constant_tempo(tmp_path, bpm, first, style):
    a, sr, truth = synth.drum_track(bpm=bpm, first_beat=first, style=style, duration=40)
    p = tmp_path / "t.wav"
    synth.write(str(p), a, sr)
    r = analysis.analyze(str(p))
    assert r.bpm == pytest.approx(bpm, abs=0.05)
    assert not r.is_variable
    err = _beat_errors(r.timing_model(), truth)
    assert err.max() < 0.005  # < 5 ms everywhere
    assert r.confidence > 0.6


def test_offset_with_leading_silence(tmp_path):
    a, sr, truth = synth.drum_track(bpm=128, first_beat=0.2, duration=30)
    a = synth.with_leading_silence(a, sr, 2.0)
    p = tmp_path / "s.wav"
    synth.write(str(p), a, sr)
    r = analysis.analyze(str(p))
    assert r.first_sound_time == pytest.approx(2.2, abs=0.02)
    tm = r.timing_model()
    b = tm.source_time_to_beat(2.2)
    assert abs(b - round(b)) * 60 / 128 < 0.004


def test_tempo_change(tmp_path):
    a, sr, truth = synth.drum_track(bpm=None, segments=[(0.5, 120), (20.5, 150)], duration=45)
    p = tmp_path / "c.wav"
    synth.write(str(p), a, sr)
    r = analysis.analyze(str(p))
    assert r.is_variable
    tm = r.timing_model()
    assert {round(b) for _, b in tm.bpm_changes} >= {120, 150}
    assert _beat_errors(tm, truth).max() < 0.01


def test_structured_song(song_analysis):
    res, tm, secs = song_analysis
    assert res.bpm == pytest.approx(128.0, abs=0.01)
    assert res.confidence > 0.9
    assert len(secs) >= 5
    assert all(s.end > s.start for s in secs)
    assert all(abs(a.end - b.start) < 1e-6 for a, b in zip(secs, secs[1:]))


def test_analysis_result_roundtrip(song_analysis):
    res = song_analysis[0]
    r2 = analysis.AnalysisResult.from_dict(res.to_dict())
    assert r2.bpm == res.bpm and len(r2.onsets) == len(res.onsets)
    assert r2.timing_model().to_dict() == res.timing_model().to_dict()
