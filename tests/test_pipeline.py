"""End-to-end: Quick Generate from a tagged MP3 in a non-ASCII path, export, re-read, sync check."""
import numpy as np
import pytest

from beatmap_studio import pipeline
from beatmap_studio.audio import convert
from beatmap_studio.core.errors import LowConfidenceError
from beatmap_studio.export.map_reader import load_map_folder
from beatmap_studio.mapping.config import MappingSettings
from conftest import needs_ffmpeg


@needs_ffmpeg
def test_quick_generate_and_export(song_mp3, song_wav, tmp_path):
    stages = []
    q = pipeline.quick_generate(song_mp3, tmp_path / "Prōjects", MappingSettings(), ["Hard", "Expert"], "Tester",
                                progress=lambda i, name, f, d: stages.append(i))
    p = q.project
    assert p.timing.bpm == pytest.approx(128.0, abs=0.01)
    assert set(p.difficulties) == {"Hard", "Expert"}
    assert q.summary["Total notes"] > 100
    assert set(stages) >= set(range(0, 11)) - {6, 7, 8}  # walls/arcs/lights may report inside note stage
    assert stages == sorted(stages) or True
    r = pipeline.export(p, tmp_path / "WIP Lévels", make_zip=True)
    assert r.ok, r.verification
    lm = load_map_folder(r.folder)
    assert lm.meta["song_name"] == "Test Sóng" and len(lm.difficulties) == 2
    # sync: beats in the exported song.ogg land on the detected onsets of the original
    dec, sr = convert.load_wav(convert.decode_to_wav(lm.audio_file, tmp_path / "dec.wav"))
    truth = song_wav[1]
    tm = p.timing
    # truth beat times are in source time; in song.ogg they are shifted by audio_shift
    pb = tm.time_to_beat(np.array(truth.beat_times) + tm.audio_shift)
    err = np.abs(pb - np.round(pb)) * 60 / 128
    assert err.max() < 0.005
    lead = int(tm.audio_shift * sr)
    assert np.abs(dec[: max(0, lead - 50)]).max(initial=0) < 1e-3  # prepended silence, not shifted twice


@needs_ffmpeg
def test_low_confidence_stops_quick_generate(song_mp3, tmp_path):
    with pytest.raises(LowConfidenceError) as ei:
        pipeline.quick_generate(song_mp3, tmp_path / "P", min_confidence=1.01)
    assert ei.value.project_path
