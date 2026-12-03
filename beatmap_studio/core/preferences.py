"""User preferences, stored as JSON in the platform config directory."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..mapping.config import MappingSettings


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "BeatMapStudio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_projects_dir() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.is_dir() else Path.home()) / "BeatMap Studio" / "Projects"


@dataclass
class Preferences:
    mapper_name: str = ""
    projects_dir: str = ""
    export_dir: str = ""  # CustomWIPLevels or custom
    chromapper_exe: str = ""
    ffmpeg_path: str = ""
    ffprobe_path: str = ""
    info_version: str = "2.0.0"
    auto_convert_audio: bool = True
    detect_bpm: bool = True
    detect_offset: bool = True
    detect_variable_bpm: bool = True
    local_processing: bool = True  # informational: all processing is local
    min_confidence: float = 0.5  # Quick Generate stops below this
    autosave_seconds: int = 60
    recent_projects: list[str] = field(default_factory=list)
    mapping: dict = field(default_factory=lambda: MappingSettings().to_dict())
    difficulties: list[str] = field(default_factory=lambda: ["Expert"])
    window_geometry: str = ""

    def mapping_settings(self) -> MappingSettings:
        return MappingSettings.from_dict(self.mapping)

    def add_recent(self, path: str) -> None:
        path = str(path)
        self.recent_projects = [path] + [p for p in self.recent_projects if p != path]
        self.recent_projects = self.recent_projects[:12]

    def to_dict(self) -> dict:
        return asdict(self)


def _path() -> Path:
    return config_dir() / "preferences.json"


def load_preferences() -> Preferences:
    p = _path()
    prefs = Preferences()
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            for k, v in d.items():
                if hasattr(prefs, k):
                    setattr(prefs, k, v)
            # merge new mapping defaults
            prefs.mapping = {**MappingSettings().to_dict(), **(prefs.mapping or {})}
        except Exception:
            pass
    if not prefs.projects_dir:
        prefs.projects_dir = str(default_projects_dir())
    return prefs


def save_preferences(prefs: Preferences) -> None:
    p = _path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(prefs.to_dict(), indent=2), encoding="utf-8")
    os.replace(tmp, p)
