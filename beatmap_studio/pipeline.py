"""High-level workflow used by both the desktop UI and the CLI.

Import Audio -> Analyse -> Configure -> Generate -> Validate -> Export.
Progress is reported per real processing stage; nothing is simulated.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from .audio import analysis as an
from .audio import convert, importer, structure
from .core.errors import CancelledError, LowConfidenceError
from .core.models import DIFFICULTY_RANK
from .core.project import Project, file_hash, new_project
from .export.exporter import ExportResult, export_map
from .mapping.config import MappingSettings
from .mapping.generator import ALL_PARTS, generate_difficulty, generate_set
from .mapping.stats import MapStats, compute_stats
from .validation.validator import autofix, status_text, summarize, validate

STAGES = [
    "Importing audio",
    "Converting audio",
    "Analysing BPM",
    "Detecting beat grid",
    "Analysing musical structure",
    "Generating note patterns",
    "Generating walls",
    "Generating arcs and chains",
    "Generating lighting",
    "Validating beatmap",
    "Preparing export",
]

StageFn = Callable[[int, str, float, str], None]  # (stage index, stage name, fraction 0..1, detail)


class Reporter:
    def __init__(self, cb: StageFn | None, cancel: threading.Event | None):
        self.cb, self.cancel = cb, cancel

    def __call__(self, stage: int, frac: float = 0.0, detail: str = "") -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise CancelledError("Operation cancelled")
        if self.cb:
            self.cb(stage, STAGES[stage], frac, detail)


# ------------------------------------------------------------------ steps
def import_audio(project: Project, audio_path: str | Path, rep: Reporter | None = None, mapper: str = "") -> Project:
    rep = rep or Reporter(None, None)
    rep(0, 0.0, "Reading metadata")
    info = importer.probe(audio_path)
    project.original_audio = str(Path(audio_path).resolve())
    project.audio_info = info.to_dict()
    m = project.meta
    m["song_name"] = m.get("song_name") or info.title
    m["artist"] = m.get("artist") or info.artist
    m["album"] = m.get("album") or info.album
    if mapper and not m.get("mapper"):
        m["mapper"] = mapper
    rep(0, 0.3, "Extracting artwork")
    if not project.cover_path:
        art = importer.extract_artwork(audio_path, project.folder)
        if art:
            m["cover"] = art.name
    rep(1, 0.0, "Decoding working copy")
    convert.decode_to_wav(audio_path, project.working_audio)
    project.audio_hash = file_hash(project.working_audio)
    data, sr = convert.load_wav(project.working_audio)
    project.quality = convert.quality_report(data, sr).to_dict()
    dur = data.shape[0] / sr
    m["preview_start"] = round(min(max(0.0, dur * 0.35), max(0.0, dur - 12)), 2)
    m["preview_duration"] = 10.0
    project.log("import_audio", file=Path(audio_path).name)
    rep(1, 1.0, "Working copy ready")
    return project


def analyse(project: Project, rep: Reporter | None = None, detect_variable: bool = True, force: bool = False, bpm_hint: float | None = None):
    rep = rep or Reporter(None, None)
    if not force and bpm_hint is None and project.analysis is None:
        project.load_analysis_cache()
    if project.analysis is not None and not force and bpm_hint is None:
        rep(3, 1.0, "Using cached analysis")
    else:
        def prog(msg, f):
            stage = 2 if f < 0.42 else 3 if f < 0.6 else 4
            rep(stage, f, msg)

        project.analysis = an.analyze(str(project.working_audio), progress=prog, cancel=rep.cancel,
                                      detect_variable=detect_variable, bpm_hint=bpm_hint)
        project.save_analysis_cache() if project.path else None
    res = project.analysis
    trim = int(project.audio_options.get("trim_leading_beats", 0))
    project.timing = res.timing_model(trim_leading_beats=trim)
    project.timing_approved = False
    rep(4, 0.5, "Detecting sections")
    project.sections = structure.detect_sections(res, project.timing)
    project.log("analyse", bpm=res.bpm, confidence=res.confidence)
    rep(4, 1.0, "Structure ready")
    return res


def rebuild_after_timing_change(project: Project) -> None:
    """Re-derive sections after the user edits BPM / offset (keeps labels if possible)."""
    if project.analysis is None or project.timing is None:
        return
    old = project.sections
    project.sections = structure.detect_sections(project.analysis, project.timing)
    if old and len(old) == len(project.sections):
        for a, b in zip(old, project.sections):
            b.label, b.locked = a.label, a.locked


def prepare_audio(project: Project, rep: Reporter | None = None) -> dict:
    rep = rep or Reporter(None, None)
    rep(10, 0.1, "Encoding song.ogg")
    shift = project.timing.audio_shift if project.timing else 0.0
    summary = convert.export_ogg(
        project.original_audio if Path(project.original_audio).is_file() else project.working_audio,
        project.song_ogg,
        audio_shift=shift,
        normalize=bool(project.audio_options.get("normalize", False)),
        quality=int(project.audio_options.get("quality", 7)),
    )
    if not summary.original_duration:
        summary.original_duration = float(project.audio_info.get("duration", 0.0))
    project.conversion = summary.to_dict()
    rep(10, 0.6, "song.ogg ready")
    return project.conversion


def generate(
    project: Project,
    settings: MappingSettings,
    difficulties: list[str] | None = None,
    rep: Reporter | None = None,
    region: tuple[float, float] | None = None,
    parts=ALL_PARTS,
    preference: dict | None = None,
) -> dict:
    rep = rep or Reporter(None, None)
    res, tm = project.analysis, project.timing
    if res is None or tm is None:
        raise RuntimeError("Analyse the audio before generating.")
    difficulties = difficulties or [settings.difficulty]
    parts = set(parts)

    def stage_for(msg: str) -> int:
        m = msg.lower()
        if "wall" in m:
            return 6
        if "arc" in m or "chain" in m:
            return 7
        if "light" in m:
            return 8
        return 5

    if region is None and parts == set(ALL_PARTS) and not any(sec.locked for sec in project.sections):
        outs = generate_set(res, tm, project.sections, settings, difficulties, preference=preference,
                            progress=lambda msg, f: rep(stage_for(msg), f, msg), cancel=rep.cancel)
        for d, g in outs.items():
            project.difficulties[d] = g.dmap
    else:
        for d in difficulties:
            s = MappingSettings.from_dict({**settings.to_dict(), "difficulty": d})
            existing = project.difficulties.get(d)
            g = generate_difficulty(res, tm, project.sections, s, existing=existing, region=region, parts=parts,
                                    preference=preference, progress=lambda msg, f: rep(stage_for(msg), f, msg), cancel=rep.cancel)
            project.difficulties[d] = g.dmap
    project.settings = settings.to_dict()
    project.log("generate", seed=settings.seed, difficulties=difficulties, region=region, parts=sorted(parts))
    return project.difficulties


def export_duration(project: Project) -> float:
    if project.conversion.get("export_duration"):
        return float(project.conversion["export_duration"])
    dur = float(project.audio_info.get("duration", 0.0) or (project.analysis.duration if project.analysis else 0.0))
    return dur + (project.timing.audio_shift if project.timing else 0.0)


def validate_project(project: Project, rep: Reporter | None = None, fix: bool = False) -> dict:
    rep = rep or Reporter(None, None)
    out = {}
    dur = export_duration(project)
    for i, (d, dm) in enumerate(sorted(project.difficulties.items(), key=lambda kv: -DIFFICULTY_RANK[kv[0]])):
        rep(9, i / max(1, len(project.difficulties)), f"Validating {d}")
        settings = MappingSettings.from_dict(dm.settings) if dm.settings else MappingSettings(difficulty=d)
        locked = [(s.start, s.end) for s in project.sections if s.locked]
        if fix:
            autofix(dm, project.timing, settings, dur, editable=lambda b: not any(a <= b < e for a, e in locked))
        issues = validate(dm, project.timing, dur, project.analysis, settings)
        out[d] = issues
        project.validation[d] = [x.to_dict() for x in issues]
    rep(9, 1.0, "Validation complete")
    return out


def export(project: Project, out_dir: str | Path, overwrite: bool = False, make_zip: bool = False,
           info_version: str | None = None, rep: Reporter | None = None) -> ExportResult:
    rep = rep or Reporter(None, None)
    if not project.song_ogg.is_file() or project.conversion.get("sync_offset") != (project.timing.audio_shift if project.timing else 0.0):
        prepare_audio(project, rep)
    rep(10, 0.7, "Writing map files")
    meta = dict(project.meta)
    meta["preview_start_map"] = float(meta.get("preview_start", 0.0)) + (project.timing.audio_shift if project.timing else 0.0)
    res = export_map(
        out_dir, meta, project.timing, list(project.difficulties.values()), project.song_ogg, project.cover_path,
        export_duration(project), info_version=info_version or project.export.get("info_version", "2.0.0"),
        overwrite=overwrite, backup_dir=project.backups_dir, make_zip=make_zip, app_version=__version__,
        analysis=project.analysis, zip_dir=project.folder / "exports",
    )
    project.export.update({"out_dir": str(out_dir), "last_folder": res.folder, "zip": make_zip})
    project.log("export", folder=res.folder)
    rep(10, 1.0, "Export complete")
    return res


# -------------------------------------------------------------- quick mode
@dataclass
class QuickResult:
    project: Project
    stats: dict[str, MapStats] = field(default_factory=dict)
    validation: dict[str, str] = field(default_factory=dict)
    summary: dict = field(default_factory=dict)


def quick_generate(
    audio_path: str | Path,
    projects_dir: str | Path,
    settings: MappingSettings | None = None,
    difficulties: list[str] | None = None,
    mapper: str = "",
    min_confidence: float = 0.5,
    progress: StageFn | None = None,
    cancel: threading.Event | None = None,
    project: Project | None = None,
    ignore_confidence: bool = False,
) -> QuickResult:
    """One-click: import -> convert -> analyse -> generate -> validate/repair -> prepare export."""
    rep = Reporter(progress, cancel)
    settings = settings or MappingSettings()
    difficulties = difficulties or [settings.difficulty]
    if project is None:
        from .export.exporter import safe_folder_name

        stem = Path(audio_path).stem
        base = Path(projects_dir) / safe_folder_name(stem)
        folder = base
        k = 2
        while folder.exists() and any(folder.iterdir()):
            folder = Path(f"{base} ({k})")
            k += 1
        project = new_project(folder, stem)
        import_audio(project, audio_path, rep, mapper=mapper)
    if project.analysis is None or project.timing is None:
        analyse(project, rep)
    res = project.analysis
    if res.confidence < min_confidence and not ignore_confidence:
        project.save()
        err = LowConfidenceError(
            f"Timing confidence is {res.confidence:.2f} ({res.confidence_label}). "
            "Please review the beat grid on the Beat Analysis page before generating."
        )
        err.project_path = project.path
        raise err
    generate(project, settings, difficulties, rep)
    validate_project(project, rep, fix=True)
    prepare_audio(project, rep)
    project.timing_approved = project.timing_approved or ignore_confidence or res.confidence >= min_confidence
    project.save()
    out = QuickResult(project=project)
    for d, dm in project.difficulties.items():
        out.stats[d] = compute_stats(dm, project.timing, project.sections)
        from .validation.validator import Issue

        out.validation[d] = status_text([Issue.from_dict(x) for x in project.validation.get(d, [])])
    main = project.difficulties.get(settings.difficulty) or next(iter(project.difficulties.values()))
    st = out.stats[main.difficulty]
    out.summary = {
        "Song title": project.meta.get("song_name"), "Artist": project.meta.get("artist"),
        "BPM": f"{project.timing.bpm:g}" + (" (variable)" if project.timing.is_variable else ""),
        "Duration": f"{int(res.duration // 60)}:{int(res.duration % 60):02d}",
        "Difficulty": main.difficulty, "Total notes": st.notes, "Average NPS": st.avg_nps, "Peak NPS": st.peak_nps,
        "Walls": st.walls, "Arcs": st.arcs, "Chains": st.chains, "Lighting events": st.lights,
        "Validation": out.validation[main.difficulty],
    }
    rep(10, 1.0, "Ready to export")
    return out


# --------------------------------------------------------- existing maps
def import_existing_map(folder: str | Path, projects_dir: str | Path, rep: Reporter | None = None, mapper: str = "") -> Project:
    """Create a project from an existing map folder (Info.dat + difficulties + audio).

    The map's own BPM / tempo changes are kept (Info ``_songTimeOffset`` is folded into the audio shift);
    the audio is analysed only to provide musical features for later regeneration/validation.
    """
    from .export.exporter import safe_folder_name
    from .export.map_reader import load_map_folder
    from .core.timing import TimingModel

    rep = rep or Reporter(None, None)
    lm = load_map_folder(folder)
    if lm.audio_file is None:
        raise RuntimeError("The map folder has no readable audio file referenced by Info.dat.")
    name = lm.meta.get("song_name") or Path(folder).name
    base = Path(projects_dir) / safe_folder_name(name)
    dest, k = base, 2
    while dest.exists() and any(dest.iterdir()):
        dest, k = Path(f"{base} ({k})"), k + 1
    project = new_project(dest, name)
    project.meta.update({k2: v for k2, v in lm.meta.items() if k2 in ("song_name", "song_sub_name", "artist", "mapper", "environment")})
    if lm.cover_file:
        import shutil

        shutil.copy2(lm.cover_file, project.folder / lm.cover_file.name)
        project.meta["cover"] = lm.cover_file.name
    import_audio(project, lm.audio_file, rep, mapper=mapper)
    analyse(project, rep)
    # keep the map's timing: song.ogg plays from map time 0 (minus a legacy _songTimeOffset, if any)
    sto = float(lm.meta.get("song_time_offset", 0) or 0)
    project.timing = TimingModel(bpm_changes=list(lm.timing.bpm_changes), audio_shift=-sto,
                                 beats_per_bar=project.timing.beats_per_bar if project.timing else 4)
    project.timing_approved = True
    rebuild_after_timing_change(project)
    for dm in lm.difficulties:
        if dm.characteristic == "Standard":
            project.difficulties[dm.difficulty] = dm
    project.meta["preview_start"] = max(0.0, float(lm.meta.get("preview_start_map", 0) or 0) + sto)
    project.log("import_map", folder=str(folder))
    validate_project(project, rep)
    project.save()
    return project
