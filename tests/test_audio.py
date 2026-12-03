from pathlib import Path

import numpy as np
import pytest

from beatmap_studio.audio import convert, ffmpeg_tools, importer, synth
from beatmap_studio.core.errors import AudioError, DependencyError
from conftest import needs_ffmpeg


@needs_ffmpeg
def test_metadata_and_decode(song_mp3, tmp_path):
    info = importer.probe(song_mp3)
    assert info.title == "Test Sóng" and info.artist == "Synth Ärtist"
    assert 100 < info.duration < 200
    wav = convert.decode_to_wav(song_mp3, tmp_path / "wörking copy.wav")
    data, sr = convert.load_wav(wav)
    assert sr > 0 and data.shape[0] / sr == pytest.approx(info.duration, abs=0.1)


def test_quality_report_detects_clipping_and_silence():
    sr = 22050
    x = np.zeros((sr * 3, 2), dtype=np.float32)
    x[sr:2 * sr] = 0.5 * np.sin(np.linspace(0, 2000, sr))[:, None]
    x[sr + 100:sr + 400] = 1.0
    q = convert.quality_report(x, sr)
    assert q.clipping_detected
    assert q.leading_silence == pytest.approx(1.0, abs=0.05)
    assert q.trailing_silence == pytest.approx(1.0, abs=0.05)


@needs_ffmpeg
@pytest.mark.parametrize("shift", [0.3173, -0.25, 0.0])
def test_export_ogg_applies_shift_exactly_once(song_wav, tmp_path, shift):
    src = song_wav[0]
    out = tmp_path / f"sóng {shift}.ogg"
    s = convert.export_ogg(src, out, audio_shift=shift)
    assert out.is_file() and s.sync_offset == shift
    orig, sr0 = convert.load_wav(src)
    dec = convert.decode_to_wav(out, tmp_path / "dec.wav")
    y, sr = convert.load_wav(dec)
    assert sr == sr0
    # cross-correlate onset envelopes to measure the shift that was actually applied
    hop = 32

    def env(x):
        m = np.abs(x.mean(axis=1))[: sr * 25]
        return m[: len(m) // hop * hop].reshape(-1, hop).max(axis=1)

    ea, eb = env(orig), env(y)
    max_lag = int(0.5 * sr / hop)
    seg = slice(max_lag, min(len(ea), len(eb)) - max_lag)
    scores = {L: float(np.dot(ea[seg], eb[seg.start + L:seg.stop + L])) for L in range(-max_lag, max_lag)}
    best = max(scores, key=scores.get)
    assert best * hop / sr == pytest.approx(shift, abs=0.003)


def test_invalid_audio_raises(tmp_path):
    bad = tmp_path / "not audio.mp3"
    bad.write_bytes(b"this is not an mp3 file" * 50)
    with pytest.raises((AudioError, DependencyError)):
        convert.decode_to_wav(bad, tmp_path / "x.wav")


def test_missing_ffmpeg_reports_dependency_error(monkeypatch):
    monkeypatch.setattr(ffmpeg_tools, "find_tool", lambda name: None)
    with pytest.raises(DependencyError):
        ffmpeg_tools.require("ffmpeg")


def test_unsupported_extension():
    assert not importer.is_supported("song.txt")
    for e in ("mp3", "wav", "m4a", "flac", "ogg", "aac"):
        assert importer.is_supported(f"x.{e.upper()}")
