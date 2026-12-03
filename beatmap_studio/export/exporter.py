"""Write a ChroMapper-compatible map folder (and optional ZIP)."""
from __future__ import annotations

import json
import re
import shutil
import struct
import time
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from ..core.errors import BeatMapStudioError, ExportBlockedError
from ..core.models import DifficultyMap
from ..core.timing import TimingModel
from ..validation.validator import CRITICAL, Issue, validate
from .map_reader import load_map_folder
from .schema_v3 import BEATMAP_VERSION, beatmap_v3, info_v2

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_folder_name(name: str) -> str:
    n = _INVALID.sub("", name).strip().rstrip(". ")
    n = re.sub(r"\s+", " ", n)[:120].rstrip(". ")
    if n.split(".")[0].upper() in _RESERVED:  # Windows device names (CON, NUL, COM1 …)
        n = f"_{n}"
    return n or "Untitled"


def map_folder_name(meta: dict) -> str:
    song = (meta.get("song_name") or "Untitled").strip()
    artist = (meta.get("artist") or "").strip()
    return safe_folder_name(f"{song} - {artist}" if artist else song)


@dataclass
class ExportResult:
    folder: str
    files: list[str] = field(default_factory=list)
    zip_path: str = ""
    backup: str = ""
    verification: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(v.startswith("ERROR") for v in self.verification)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def write_png(path: Path, rgb: np.ndarray) -> None:
    """Minimal PNG writer (no external imaging dependency)."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].astype(np.uint8).tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def default_cover(path: Path, seed_text: str = "") -> Path:
    """Generate an original abstract red/blue cover (512x512)."""
    n = 512
    yy, xx = np.mgrid[0:n, 0:n] / n
    h = (zlib.crc32(seed_text.encode()) % 1000) / 1000.0
    red = np.array([215, 40, 70])
    blue = np.array([40, 120, 235])
    t = np.clip((xx + yy * (0.6 + 0.4 * h)) / 1.6, 0, 1)[..., None]
    img = (1 - t) * red + t * blue
    stripes = (np.sin((xx - yy) * 40 + h * 6) > 0.85)[..., None]
    img = img * (0.35 + 0.65 * (0.7 + 0.3 * np.cos(yy * 3)))[..., None]
    img = np.where(stripes, img * 0.55 + 100, img)
    vign = 1 - 0.55 * ((xx - 0.5) ** 2 + (yy - 0.5) ** 2)[..., None]
    write_png(path, np.clip(img * vign + 12, 0, 255))
    return path


def verify_folder(folder: Path, expected: list[DifficultyMap]) -> list[str]:
    """Re-read the exported files and check them against what we intended to write."""
    notes: list[str] = []
    try:
        lm = load_map_folder(folder)
    except BeatMapStudioError as exc:
        return [f"ERROR: {exc}"]
    info = lm.info
    for key in ("_version", "_songName", "_beatsPerMinute", "_songFilename", "_coverImageFilename", "_difficultyBeatmapSets"):
        if key not in info:
            notes.append(f"ERROR: Info.dat missing required field {key}")
    if not (folder / info.get("_songFilename", "song.ogg")).is_file():
        notes.append("ERROR: audio file referenced by Info.dat is missing")
    if not (folder / info.get("_coverImageFilename", "cover.png")).is_file():
        notes.append("ERROR: cover image referenced by Info.dat is missing")
    by_name = {d.filename: d for d in expected}
    for fname, ver in lm.beatmap_versions.items():
        if ver != BEATMAP_VERSION:
            notes.append(f"ERROR: {fname} has schema {ver}, expected {BEATMAP_VERSION}")
    for dm in lm.difficulties:
        exp = by_name.get(dm.filename)
        if exp is None:
            notes.append(f"ERROR: unexpected difficulty {dm.filename}")
            continue
        for kind in ("notes", "walls", "arcs", "chains", "lights"):
            a, b = len(getattr(dm, kind)), len(getattr(exp, kind))
            if a != b:
                notes.append(f"ERROR: {dm.filename}: {kind} count {a} != expected {b}")
    missing = set(by_name) - {d.filename for d in lm.difficulties}
    for m in missing:
        notes.append(f"ERROR: {m} listed but not readable")
    if not notes:
        notes.append(f"OK: Info.dat v{lm.info_version} + {len(lm.difficulties)} difficulty file(s) v{BEATMAP_VERSION} re-read successfully")
    return notes


def export_map(
    out_parent: str | Path,
    meta: dict,
    tm: TimingModel,
    difficulties: list[DifficultyMap],
    song_ogg: str | Path,
    cover: str | Path | None,
    audio_duration: float,
    info_version: str = "2.0.0",
    overwrite: bool = False,
    backup_dir: str | Path | None = None,
    make_zip: bool = False,
    folder_name: str | None = None,
    app_version: str = "",
    allow_warnings: bool = True,
    analysis=None,
    zip_dir: str | Path | None = None,
) -> ExportResult:
    """Validate and write the map. Raises ExportBlockedError on critical issues."""
    if not difficulties:
        raise BeatMapStudioError("Nothing to export – generate at least one difficulty first.")
    all_issues: list[Issue] = []
    for dm in difficulties:
        all_issues += validate(dm, tm, audio_duration, analysis)
    crit = [i for i in all_issues if i.severity == CRITICAL]
    if crit:
        raise ExportBlockedError(f"Export blocked: {len(crit)} critical error(s). First: {crit[0].message} (beat {crit[0].beat:.2f})")
    song_ogg = Path(song_ogg)
    if not song_ogg.is_file():
        raise BeatMapStudioError("Prepared song.ogg is missing – run audio conversion first.")
    name = folder_name or map_folder_name(meta)
    out_parent = Path(out_parent)
    out_parent.mkdir(parents=True, exist_ok=True)
    folder = out_parent / name
    res = ExportResult(folder=str(folder), issues=all_issues)
    if folder.exists() and any(folder.iterdir()):
        if not overwrite:
            raise FileExistsError(f"A map already exists at {folder}. Confirm overwrite to replace it (a backup will be created).")
        bdir = Path(backup_dir) if backup_dir else out_parent.parent / "BeatMapStudio Backups"
        bdir.mkdir(parents=True, exist_ok=True)
        dest = bdir / f"{name} {time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copytree(folder, dest)
        res.backup = str(dest)
        for p in folder.iterdir():
            if p.is_file() and (p.suffix.lower() in (".dat", ".ogg", ".egg", ".png", ".jpg", ".jpeg") or p.name == "BPMInfo.dat"):
                p.unlink()
    folder.mkdir(parents=True, exist_ok=True)

    shutil.copyfile(song_ogg, folder / "song.ogg")
    res.files.append("song.ogg")
    if cover and Path(cover).is_file():
        ext = Path(cover).suffix.lower()
        cover_name = "cover.jpg" if ext in (".jpg", ".jpeg") else "cover.png"
        if ext not in (".jpg", ".jpeg", ".png"):
            cover_name = "cover.png"
            default_cover(folder / cover_name, meta.get("song_name", ""))
        else:
            shutil.copyfile(cover, folder / cover_name)
    else:
        cover_name = "cover.png"
        default_cover(folder / cover_name, meta.get("song_name", ""))
    res.files.append(cover_name)

    for dm in difficulties:
        data = beatmap_v3(dm, tm)
        (folder / dm.filename).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        res.files.append(dm.filename)
    info = info_v2(meta, tm, difficulties, version=info_version, cover_filename=cover_name, app_version=app_version)
    (folder / "Info.dat").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    res.files.insert(0, "Info.dat")

    res.verification = verify_folder(folder, difficulties)
    if make_zip:
        zdir = Path(zip_dir) if zip_dir else out_parent
        zdir.mkdir(parents=True, exist_ok=True)
        zp = zdir / f"{name}.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in res.files:
                z.write(folder / f, arcname=f)
        res.zip_path = str(zp)
    return res
