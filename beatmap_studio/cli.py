"""Command-line interface (optional; the desktop app is the main interface).

Examples::

    beatmapstudio-cli quick "My Song.mp3" --export "C:/.../CustomWIPLevels"
    beatmapstudio-cli analyze song.flac
    beatmapstudio-cli validate "path/to/map folder"
    beatmapstudio-cli make-test-audio out_dir
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .core.errors import BeatMapStudioError, LowConfidenceError
from .core.preferences import load_preferences
from .mapping.config import STYLES, MappingSettings


def _progress(stage, name, frac, detail):
    print(f"[{stage + 1:2d}/11] {name:28s} {frac * 100:5.1f}%  {detail}", file=sys.stderr)


def cmd_quick(a) -> int:
    from .pipeline import export, quick_generate

    prefs = load_preferences()
    s = prefs.mapping_settings()
    for k in ("difficulty", "style", "density", "walls", "arcs", "chains", "lighting", "seed"):
        v = getattr(a, k, None)
        if v is not None:
            setattr(s, k, v)
    diffs = a.difficulties.split(",") if a.difficulties else [s.difficulty]
    try:
        r = quick_generate(a.audio, a.projects or prefs.projects_dir, s, diffs, mapper=a.mapper or prefs.mapper_name,
                           min_confidence=prefs.min_confidence, progress=_progress, ignore_confidence=a.force)
    except LowConfidenceError as exc:
        print(f"STOPPED: {exc}\nRe-run with --force to generate anyway.", file=sys.stderr)
        return 3
    for k, v in r.summary.items():
        print(f"{k:16s} {v}")
    print(f"Project: {r.project.path}")
    out = a.export or prefs.export_dir
    if out:
        er = export(r.project, out, overwrite=a.overwrite, make_zip=a.zip)
        r.project.save()
        print(f"Exported to: {er.folder}")
        for v in er.verification:
            print("  " + v)
        if er.zip_path:
            print(f"ZIP: {er.zip_path}")
    return 0


def cmd_analyze(a) -> int:
    import tempfile

    from .audio import analysis, convert

    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "w.wav"
        convert.decode_to_wav(a.audio, wav)
        r = analysis.analyze(str(wav), progress=lambda m, f: print(f"{f * 100:5.1f}% {m}", file=sys.stderr))
    tm = r.timing_model()
    print(json.dumps({
        "bpm": r.bpm, "confidence": r.confidence, "confidence_label": r.confidence_label,
        "first_beat_time": round(r.first_beat_time, 4), "audio_shift": round(tm.audio_shift, 4),
        "variable": r.is_variable, "tempo_segments": r.tempo_segments, "drift_ms": round(r.drift_ms, 1),
        "candidates": [c.to_dict() for c in r.candidates], "warnings": r.warnings,
    }, indent=2))
    return 0


def cmd_validate(a) -> int:
    from .export.map_reader import load_map_folder
    from .validation.validator import validate

    lm = load_map_folder(a.folder)
    worst = 0
    for dm in lm.difficulties:
        issues = validate(dm, lm.timing)
        print(f"== {dm.filename}: {len(dm.notes)} notes, {len(issues)} issue(s)")
        for i in issues[:200]:
            print(f"  [{i.severity:10s}] beat {i.beat:8.3f}  {i.obj}: {i.message}")
            worst = max(worst, 2 if i.severity == "critical" else 1 if i.severity == "warning" else 0)
    return 2 if worst == 2 else 0


def cmd_make_test_audio(a) -> int:
    from .audio import synth

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = {
        "constant_120_rock": dict(bpm=120, first_beat=0.37, style="rock"),
        "slow_72": dict(bpm=72, first_beat=1.2, style="rock"),
        "fast_174": dict(bpm=174, first_beat=0.25, style="rock"),
        "click_95_offset": dict(bpm=95, first_beat=0.81, style="click"),
        "syncopated_110": dict(bpm=110, first_beat=0.5, style="syncopated"),
        "weak_percussion_100": dict(bpm=100, first_beat=0.5, style="sparse"),
        "halftime_140": dict(bpm=140, first_beat=0.3, style="halftime"),
        "tempo_change_120_150": dict(bpm=None, segments=[(0.5, 120), (20.5, 150)], style="rock", duration=45),
        "gradual_drift_100": dict(bpm=None, segments=[(0.4, 100)], ramp=(10, 40, 1.06), style="rock", duration=45),
    }
    for name, kw in cases.items():
        kw.setdefault("duration", 40)
        audio, sr, truth = synth.drum_track(**kw)
        synth.write(str(out / f"{name}.wav"), audio, sr)
        (out / f"{name}.truth.json").write_text(json.dumps({"beats": truth.beat_times, "segments": truth.bpm_segments}))
        print(out / f"{name}.wav")
    audio, sr, truth, layout = synth.song()
    synth.write(str(out / "structured_song_128.wav"), audio, sr)
    print(out / "structured_song_128.wav")
    lead = synth.with_leading_silence(*synth.drum_track(bpm=128, first_beat=0.0, duration=40, style="four")[:2], seconds=3.21)
    synth.write(str(out / "leading_silence_128.wav"), lead, 44100)
    print(out / "leading_silence_128.wav")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="beatmapstudio-cli", description=f"BeatMap Studio {__version__} command line")
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("quick", help="Quick Generate a map from an audio file")
    q.add_argument("audio")
    q.add_argument("--export", help="output parent folder (e.g. CustomWIPLevels)")
    q.add_argument("--projects", help="projects folder")
    q.add_argument("--difficulty", choices=["Easy", "Normal", "Hard", "Expert", "ExpertPlus"])
    q.add_argument("--difficulties", help="comma separated list, e.g. Hard,Expert")
    q.add_argument("--style", choices=STYLES)
    q.add_argument("--density", type=int, choices=[1, 2, 3, 4, 5])
    q.add_argument("--walls", choices=["Off", "Minimal", "Moderate", "High"])
    q.add_argument("--arcs", choices=["Off", "Low", "Medium", "High"])
    q.add_argument("--chains", choices=["Off", "Low", "Medium", "High"])
    q.add_argument("--lighting")
    q.add_argument("--seed", type=int)
    q.add_argument("--mapper")
    q.add_argument("--zip", action="store_true")
    q.add_argument("--overwrite", action="store_true")
    q.add_argument("--force", action="store_true", help="generate even if timing confidence is low")
    q.set_defaults(func=cmd_quick)
    an = sub.add_parser("analyze", help="Analyse tempo and offset of an audio file")
    an.add_argument("audio")
    an.set_defaults(func=cmd_analyze)
    v = sub.add_parser("validate", help="Validate an existing map folder")
    v.add_argument("folder")
    v.set_defaults(func=cmd_validate)
    t = sub.add_parser("make-test-audio", help="Write synthetic test tracks with known timing")
    t.add_argument("out")
    t.set_defaults(func=cmd_make_test_audio)
    a = p.parse_args(argv)
    try:
        return a.func(a)
    except BeatMapStudioError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
