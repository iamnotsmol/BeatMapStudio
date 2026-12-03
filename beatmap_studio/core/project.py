"""Project model and persistence (versioned JSON, autosave, analysis cache).

Layout of a project folder::

    <Project>/
        <name>.bmsproj        project file (JSON, versioned)
        <name>.bmsproj.autosave
        cache/working.wav     decoded working copy of the original audio
        cache/analysis.json   cached analysis (keyed by audio hash + engine version)
        build/song.ogg        prepared export audio
        cover.png|jpg         cover artwork
        backups/              backups of overwritten exports
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .errors import BeatMapStudioError
from .models import DifficultyMap, Section
from .timing import TimingModel

PROJECT_VERSION = 1
ANALYSIS_ENGINE_VERSION = 3
EXT = ".bmsproj"


def default_meta() -> dict:
    return {
        "song_name": "", "song_sub_name": "", "artist": "", "album": "", "mapper": "",
        "preview_start": 30.0, "preview_duration": 10.0, "environment": "DefaultEnvironment", "cover": "",
    }


@dataclass
class Project:
    path: str = ""
    name: str = "Untitled"
    original_audio: str = ""
    audio_info: dict = field(default_factory=dict)
    quality: dict = field(default_factory=dict)
    conversion: dict = field(default_factory=dict)
    meta: dict = field(default_factory=default_meta)
    audio_options: dict = field(default_factory=lambda: {"normalize": False, "trim_leading_beats": 0, "quality": 7})
    audio_hash: str = ""
    timing: TimingModel | None = None
    timing_approved: bool = False
    sections: list[Section] = field(default_factory=list)
    settings: dict = field(default_factory=dict)
    difficulties: dict[str, DifficultyMap] = field(default_factory=dict)
    validation: dict[str, list[dict]] = field(default_factory=dict)
    export: dict = field(default_factory=lambda: {"out_dir": "", "info_version": "2.0.0", "zip": False, "last_folder": ""})
    history: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    modified: float = field(default_factory=time.time)
    analysis: object = None  # AnalysisResult (stored separately in cache)

    # ----------------------------------------------------------- paths
    @property
    def folder(self) -> Path:
        return Path(self.path).parent

    @property
    def cache_dir(self) -> Path:
        return self.folder / "cache"

    @property
    def build_dir(self) -> Path:
        return self.folder / "build"

    @property
    def working_audio(self) -> Path:
        return self.cache_dir / "working.wav"

    @property
    def song_ogg(self) -> Path:
        return self.build_dir / "song.ogg"

    @property
    def backups_dir(self) -> Path:
        return self.folder / "backups"

    @property
    def cover_path(self) -> Path | None:
        c = self.meta.get("cover")
        if not c:
            return None
        p = Path(c)
        if not p.is_absolute():
            p = self.folder / p
        return p if p.is_file() else None

    def log(self, action: str, **kw) -> None:
        self.history.append({"time": time.time(), "action": action, **kw})
        self.history = self.history[-200:]

    # ----------------------------------------------------- serialisation
    def to_dict(self) -> dict:
        return {
            "format": "BeatMapStudioProject",
            "version": PROJECT_VERSION,
            "name": self.name,
            "original_audio": self.original_audio,
            "audio_info": self.audio_info,
            "quality": self.quality,
            "conversion": self.conversion,
            "meta": self.meta,
            "audio_options": self.audio_options,
            "audio_hash": self.audio_hash,
            "timing": self.timing.to_dict() if self.timing else None,
            "timing_approved": self.timing_approved,
            "sections": [s.to_dict() for s in self.sections],
            "settings": self.settings,
            "difficulties": {k: v.to_dict() for k, v in self.difficulties.items()},
            "validation": self.validation,
            "export": self.export,
            "history": self.history,
            "created": self.created,
            "modified": self.modified,
        }

    @classmethod
    def from_dict(cls, d: dict, path: str) -> "Project":
        if d.get("format") != "BeatMapStudioProject":
            raise BeatMapStudioError("Not a BeatMap Studio project file.")
        ver = int(d.get("version", 0))
        if ver > PROJECT_VERSION:
            raise BeatMapStudioError(f"Project was saved by a newer version (format {ver}). Please update BeatMap Studio.")
        d = migrate(d)
        p = cls(path=path)
        for k in ("name", "original_audio", "audio_info", "quality", "conversion", "audio_options", "audio_hash",
                  "timing_approved", "settings", "validation", "history", "created", "modified"):
            if k in d:
                setattr(p, k, d[k])
        p.meta = {**default_meta(), **d.get("meta", {})}
        p.export = {**p.export, **d.get("export", {})}
        p.timing = TimingModel.from_dict(d["timing"]) if d.get("timing") else None
        p.sections = [Section.from_dict(s) for s in d.get("sections", [])]
        p.difficulties = {k: DifficultyMap.from_dict(v) for k, v in d.get("difficulties", {}).items()}
        return p

    # ------------------------------------------------------------- IO
    def save(self, path: str | None = None) -> None:
        if path:
            self.path = path
        if not self.path:
            raise BeatMapStudioError("Project has no file path.")
        self.modified = time.time()
        _atomic_write(Path(self.path), json.dumps(self.to_dict(), ensure_ascii=False, indent=1))
        if self.analysis is not None:
            self.save_analysis_cache()
        auto = Path(self.path + ".autosave")
        if auto.exists():
            auto.unlink()

    def autosave(self) -> None:
        if self.path:
            _atomic_write(Path(self.path + ".autosave"), json.dumps(self.to_dict(), ensure_ascii=False))

    def save_analysis_cache(self) -> None:
        if self.analysis is None:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        payload = {"engine": ANALYSIS_ENGINE_VERSION, "audio_hash": self.audio_hash, "analysis": self.analysis.to_dict()}
        _atomic_write(self.cache_dir / "analysis.json", json.dumps(payload))

    def load_analysis_cache(self):
        from ..audio.analysis import AnalysisResult

        p = self.cache_dir / "analysis.json"
        if not p.is_file():
            return None
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if payload.get("engine") != ANALYSIS_ENGINE_VERSION or payload.get("audio_hash") != self.audio_hash:
            return None
        self.analysis = AnalysisResult.from_dict(payload["analysis"])
        return self.analysis


def migrate(d: dict) -> dict:
    """Upgrade older project dictionaries to the current format."""
    ver = int(d.get("version", 0))
    if ver < 1:
        d.setdefault("export", {})
        d["version"] = 1
    return d


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def file_hash(path: str | Path, limit: int | None = None) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def new_project(folder: str | Path, name: str) -> Project:
    from ..export.exporter import safe_folder_name

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    fname = safe_folder_name(name)
    p = Project(path=str(folder / f"{fname}{EXT}"), name=name)
    p.cache_dir.mkdir(exist_ok=True)
    p.build_dir.mkdir(exist_ok=True)
    return p


def load_project(path: str | Path, prefer_autosave: bool = False) -> Project:
    path = Path(path)
    src = path
    auto = Path(str(path) + ".autosave")
    if prefer_autosave and auto.is_file():
        src = auto
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BeatMapStudioError(f"Project file not found: {path}")
    except json.JSONDecodeError as exc:
        raise BeatMapStudioError(f"Project file is corrupted: {exc}")
    p = Project.from_dict(d, str(path))
    p.load_analysis_cache()
    return p


def has_newer_autosave(path: str | Path) -> bool:
    path = Path(path)
    auto = Path(str(path) + ".autosave")
    return auto.is_file() and (not path.is_file() or auto.stat().st_mtime > path.stat().st_mtime)


def duplicate_project(p: Project, new_folder: str | Path, new_name: str) -> Project:
    new_folder = Path(new_folder)
    if new_folder.exists() and any(new_folder.iterdir()):
        raise BeatMapStudioError(f"Destination is not empty: {new_folder}")
    shutil.copytree(p.folder, new_folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.autosave", "backups"))
    old_file = new_folder / Path(p.path).name
    q = load_project(old_file)
    from ..export.exporter import safe_folder_name

    q.name = new_name
    new_path = new_folder / f"{safe_folder_name(new_name)}{EXT}"
    if old_file != new_path:
        old_file.unlink()
    q.path = str(new_path)
    if q.meta.get("cover"):
        q.meta["cover"] = Path(q.meta["cover"]).name if not Path(q.meta["cover"]).is_absolute() else q.meta["cover"]
    q.save()
    return q
