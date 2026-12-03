"""ChroMapper / Beat Saber installation helpers.

Facts verified from ChroMapper's source (Assets/__Scripts/Settings/Settings.cs):
* settings file: ``<Unity persistentDataPath>/ChroMapperSettings.json``
* key ``BeatSaberInstallation`` holds the Beat Saber folder
* WIP maps live in ``<BeatSaberInstallation>/Beat Saber_Data/CustomWIPLevels``

Not confirmed: the exact persistentDataPath company folder name, and any
command-line option to open a specific song. We therefore search
``AppData/LocalLow/*/ChroMapper`` and only *launch* ChroMapper (the user then
selects the song in its song list).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def _home() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home())


def chromapper_settings_candidates() -> list[Path]:
    home = _home()
    roots = []
    if sys.platform == "win32":
        roots.append(home / "AppData" / "LocalLow")
    elif sys.platform == "darwin":
        roots.append(home / "Library" / "Application Support")
    else:
        roots.append(home / ".config" / "unity3d")
    out = []
    for r in roots:
        if r.is_dir():
            out += list(r.glob("*/ChroMapper/ChroMapperSettings.json"))
    return out


def read_chromapper_settings() -> dict:
    for p in chromapper_settings_candidates():
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
    return {}


def steam_library_dirs() -> list[Path]:
    cands = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
            if base:
                cands.append(Path(base) / "Steam")
    else:
        cands += [Path.home() / ".steam" / "steam", Path.home() / ".local" / "share" / "Steam"]
    libs = []
    for steam in cands:
        vdf = steam / "steamapps" / "libraryfolders.vdf"
        if steam.is_dir():
            libs.append(steam)
        if vdf.is_file():
            try:
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
                    libs.append(Path(m.group(1).replace("\\\\", "\\")))
            except OSError:
                pass
    return libs


def detect_beat_saber_dirs() -> list[Path]:
    found: list[Path] = []
    s = read_chromapper_settings()
    bs = s.get("BeatSaberInstallation")
    if bs and Path(bs).is_dir():
        found.append(Path(bs))
    for lib in steam_library_dirs():
        p = lib / "steamapps" / "common" / "Beat Saber"
        if p.is_dir():
            found.append(p)
    if sys.platform == "win32":
        for base in ("C:/Program Files/Oculus/Software/Software", "C:/Program Files/Meta Horizon/Software/Software"):
            p = Path(base) / "hyperbolic-magnetism-beat-saber"
            if p.is_dir():
                found.append(p)
    uniq = []
    for f in found:
        if f not in uniq:
            uniq.append(f)
    return uniq


def detect_wip_dirs() -> list[Path]:
    return [d / "Beat Saber_Data" / "CustomWIPLevels" for d in detect_beat_saber_dirs()]


def detect_chromapper_exe() -> Path | None:
    cands = []
    if sys.platform == "win32":
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                cands += [Path(base) / "ChroMapper" / "ChroMapper.exe", Path(base) / "Programs" / "ChroMapper" / "ChroMapper.exe"]
        cands.append(_home() / "Desktop" / "ChroMapper" / "ChroMapper.exe")
    for c in cands:
        if c.is_file():
            return c
    return None


def launch_chromapper(exe: str | Path) -> None:
    exe = Path(exe)
    if not exe.is_file():
        raise FileNotFoundError(f"ChroMapper executable not found: {exe}")
    kwargs = {"cwd": str(exe.parent)}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
    subprocess.Popen([str(exe)], **kwargs)


def open_folder(path: str | Path) -> None:
    path = str(path)
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


OPEN_INSTRUCTIONS = (
    "ChroMapper does not (as far as we could verify) accept a song path on the command line.\n"
    "1. Make sure the map was exported to your CustomWIPLevels folder (or copy the folder there).\n"
    "2. Start ChroMapper and pick the song from the song list (it is listed under its song name).\n"
    "3. Select the difficulty and click 'Edit Map'."
)
