import numpy as np
import pytest

from beatmap_studio.core.timing import TimingModel, quantize_beat


def test_constant_tempo_roundtrip():
    tm = TimingModel(bpm_changes=[(0.0, 120.0)], audio_shift=0.25)
    assert tm.beat_to_time(4) == pytest.approx(2.0)
    assert tm.time_to_beat(3.0) == pytest.approx(6.0)
    # source <-> map time
    assert tm.source_to_map_time(1.0) == pytest.approx(1.25)
    assert tm.source_time_to_beat(1.75) == pytest.approx(4.0)
    b = np.linspace(0, 100, 37)
    assert np.allclose(tm.time_to_beat(tm.beat_to_time(b)), b)


def test_variable_tempo():
    tm = TimingModel(bpm_changes=[(0.0, 120.0), (8.0, 150.0)])
    assert tm.is_variable
    assert tm.beat_to_time(8) == pytest.approx(4.0)
    assert tm.beat_to_time(13) == pytest.approx(4.0 + 5 * 0.4)
    assert tm.bpm_at_beat(7.9) == 120 and tm.bpm_at_beat(8.1) == 150
    b = np.linspace(0, 40, 101)
    assert np.allclose(tm.time_to_beat(tm.beat_to_time(b)), b)


def test_serialisation():
    tm = TimingModel(bpm_changes=[(0.0, 100.0), (16.0, 140.0)], audio_shift=-0.1)
    assert TimingModel.from_dict(tm.to_dict()).to_dict() == tm.to_dict()


def test_from_source_grid_beat_zero_not_after_audio_start():
    tm = TimingModel.from_source_grid(first_beat_source_time=0.62, bpm=128.0)
    # beat 0 is at map time 0; the first detected beat maps onto an integer beat
    b = tm.source_time_to_beat(0.62)
    assert abs(b - round(b)) < 1e-6
    assert tm.audio_shift >= 0  # silence is prepended, never negative here


def test_grid_and_quantize():
    tm = TimingModel(bpm_changes=[(0.0, 120.0)])
    g = tm.grid(0, 2, 4)
    assert np.allclose(np.diff(g), 0.25)
    assert quantize_beat(1.26, (4,))[0] == pytest.approx(1.25)
    b, sub, err = quantize_beat(1.33, (4, 3))
    assert b == pytest.approx(4 / 3) and sub == 3
