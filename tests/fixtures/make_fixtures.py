"""Generate the synthetic test audio set (original, royalty-free, made by code).

    python tests/fixtures/make_fixtures.py [output_dir]

Each file has exactly known beat times (written alongside as JSON) so BPM,
offset and tempo-map accuracy can be measured objectively.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from beatmap_studio.audio import synth  # noqa: E402

CASES = {
    "rock_120": dict(bpm=120, first_beat=0.37, style="rock", duration=40),
    "click_95": dict(bpm=95, first_beat=0.81, style="click", duration=40),
    "four_on_floor_128": dict(bpm=128, first_beat=0.10, style="four", duration=40),
    "dnb_174": dict(bpm=174, first_beat=0.25, style="rock", duration=40),
    "slow_72": dict(bpm=72, first_beat=1.2, style="rock", duration=45),
    "halftime_140": dict(bpm=140, first_beat=0.3, style="halftime", duration=40),
    "syncopated_110": dict(bpm=110, first_beat=0.5, style="syncopated", duration=40),
    "sparse_100": dict(bpm=100, first_beat=0.5, style="sparse", duration=40),
    "fractional_123_45": dict(bpm=123.45, first_beat=0.66, style="rock", duration=60),
    "tempo_change_120_150": dict(bpm=None, segments=[(0.5, 120), (20.5, 150)], style="rock", duration=45),
    "gradual_drift_100_106": dict(bpm=None, segments=[(0.4, 100)], ramp=(10, 40, 1.06), style="rock", duration=45),
}


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, kw in CASES.items():
        a, sr, truth = synth.drum_track(**kw)
        synth.write(str(out / f"{name}.wav"), a, sr)
        (out / f"{name}.json").write_text(json.dumps({"params": kw, "beat_times": truth.beat_times,
                                                       "bpm_segments": truth.bpm_segments, "downbeat_times": truth.downbeat_times}))
        print("wrote", name)
    a, sr, truth, layout = synth.song()
    synth.write(str(out / "structured_song_128.wav"), a, sr)
    (out / "structured_song_128.json").write_text(json.dumps({"beat_times": truth.beat_times, "layout_bars": layout}))
    print("wrote structured_song_128")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "audio")
