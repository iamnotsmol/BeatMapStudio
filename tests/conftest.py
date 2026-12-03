"""Shared fixtures. All audio is synthesised with known ground truth (tests/fixtures/make_fixtures.py)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from beatmap_studio.audio import analysis, ffmpeg_tools, structure, synth  # noqa: E402

HAS_FFMPEG = ffmpeg_tools.find_tool("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg not available")


@pytest.fixture(scope="session")
def fixture_dir(tmp_path_factory) -> Path:
    # non-ASCII + spaces on purpose
    d = tmp_path_factory.mktemp("fixtures") / "Fíxture Földer 音"
    d.mkdir()
    return d


@pytest.fixture(scope="session")
def song_wav(fixture_dir):
    a, sr, truth, layout = synth.song(bpm=128.0, first_beat=0.62)
    p = fixture_dir / "structured sóng.wav"
    synth.write(str(p), a, sr)
    return p, truth, layout


@pytest.fixture(scope="session")
def song_analysis(song_wav):
    p, truth, layout = song_wav
    res = analysis.analyze(str(p))
    tm = res.timing_model()
    secs = structure.detect_sections(res, tm)
    return res, tm, secs


@pytest.fixture(scope="session")
def song_mp3(song_wav, fixture_dir):
    """MP3 with ID3 tags, made with FFmpeg from the synthetic song."""
    if not HAS_FFMPEG:
        pytest.skip("FFmpeg not available")
    src = song_wav[0]
    dst = fixture_dir / "tagged sóng.mp3"
    ffmpeg_tools.run([ffmpeg_tools.require("ffmpeg"), "-y", "-v", "error", "-i", str(src), "-metadata", "title=Test Sóng",
                      "-metadata", "artist=Synth Ärtist", "-metadata", "album=Fixtures", "-b:a", "192k", str(dst)])
    return dst
