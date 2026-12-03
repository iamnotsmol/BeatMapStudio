"""Locating and running FFmpeg / FFprobe.

Resolution order: explicit path from preferences -> ``bin/`` folder next to
the application -> system PATH -> the binary shipped by ``imageio-ffmpeg``
(if installed). FFprobe is optional; metadata falls back to mutagen.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from ..core.errors import DependencyError

_overrides: dict[str, str] = {}

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW


def set_override(tool: str, path: str | None) -> None:
    if path:
        _overrides[tool] = path
    else:
        _overrides.pop(tool, None)
    find_tool.cache_clear()


def _app_bin_dirs() -> list[Path]:
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).parent / "bin")
        dirs.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "bin")
    dirs.append(Path(__file__).resolve().parents[2] / "bin")
    return dirs


@lru_cache(maxsize=None)
def find_tool(tool: str) -> str | None:
    exe = tool + (".exe" if sys.platform == "win32" else "")
    p = _overrides.get(tool)
    if p and Path(p).is_file():
        return p
    for d in _app_bin_dirs():
        if (d / exe).is_file():
            return str(d / exe)
    w = shutil.which(tool)
    if w:
        return w
    if tool == "ffmpeg":
        try:
            import imageio_ffmpeg  # type: ignore

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return None
    return None


def require(tool: str) -> str:
    path = find_tool(tool)
    if not path:
        raise DependencyError(
            f"{tool} was not found. Install FFmpeg and add it to PATH, place {tool} in the "
            f"application's 'bin' folder, or set its location in Settings."
        )
    return path


def run(args: list[str], timeout: float | None = 600, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[-2000:]
        raise RuntimeError(f"{Path(args[0]).name} failed (exit {proc.returncode}):\n{err}")
    return proc


def ffprobe_json(path: str | os.PathLike) -> dict | None:
    probe = find_tool("ffprobe")
    if not probe:
        return None
    proc = run(
        [probe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None
