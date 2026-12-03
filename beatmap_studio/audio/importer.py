"""Audio import: format checks, metadata and embedded artwork extraction."""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..core.errors import AudioError
from . import ffmpeg_tools

SUPPORTED_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".oga", ".aac", ".egg"}


@dataclass
class AudioInfo:
    path: str
    format: str = ""
    codec: str = ""
    duration: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    bitrate: int = 0  # bits per second
    title: str = ""
    artist: str = ""
    album: str = ""
    has_artwork: bool = False
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "AudioInfo":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def is_supported(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def _first(tags, *keys) -> str:
    if not tags:
        return ""
    for k in keys:
        for cand in (k, k.lower(), k.upper()):
            if cand in tags:
                v = tags[cand]
                if isinstance(v, (list, tuple)):
                    v = v[0] if v else ""
                v = getattr(v, "text", v)
                if isinstance(v, (list, tuple)):
                    v = v[0] if v else ""
                return str(v).strip()
    return ""


def probe(path: str | Path) -> AudioInfo:
    """Read technical metadata and tags. Raises AudioError for unreadable files."""
    p = Path(path)
    if not p.is_file():
        raise AudioError(f"File not found: {p}")
    if not is_supported(p):
        raise AudioError(f"Unsupported audio format '{p.suffix}'. Supported: MP3, WAV, M4A, FLAC, OGG, AAC.")
    info = AudioInfo(path=str(p), format=p.suffix.lower().lstrip("."))

    data = ffmpeg_tools.ffprobe_json(p)
    if data:
        fmt = data.get("format", {})
        info.duration = float(fmt.get("duration") or 0.0)
        info.bitrate = int(float(fmt.get("bit_rate") or 0))
        info.format = fmt.get("format_name", info.format)
        tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
        for s in data.get("streams", []):
            if s.get("codec_type") == "audio" and not info.codec:
                info.codec = s.get("codec_name", "")
                info.sample_rate = int(s.get("sample_rate") or 0)
                info.channels = int(s.get("channels") or 0)
                tags.update({k.lower(): v for k, v in (s.get("tags") or {}).items()})
            elif s.get("codec_type") == "video":
                info.has_artwork = True
        info.title = tags.get("title", "")
        info.artist = tags.get("artist", "") or tags.get("album_artist", "")
        info.album = tags.get("album", "")

    # mutagen gives tags/artwork even without ffprobe
    try:
        import mutagen

        mf = mutagen.File(str(p))
        if mf is not None:
            if mf.info is not None:
                info.duration = info.duration or float(getattr(mf.info, "length", 0.0) or 0.0)
                info.sample_rate = info.sample_rate or int(getattr(mf.info, "sample_rate", 0) or 0)
                info.channels = info.channels or int(getattr(mf.info, "channels", 0) or 0)
                info.bitrate = info.bitrate or int(getattr(mf.info, "bitrate", 0) or 0)
            tags = mf.tags
            info.title = info.title or _first(tags, "TIT2", "title", "\xa9nam")
            info.artist = info.artist or _first(tags, "TPE1", "artist", "\xa9ART", "TPE2")
            info.album = info.album or _first(tags, "TALB", "album", "\xa9alb")
            info.has_artwork = info.has_artwork or _extract_art_bytes(mf) is not None
    except Exception:
        pass

    if info.duration <= 0:
        # last resort: decode header with soundfile
        try:
            import soundfile as sf

            si = sf.info(str(p))
            info.duration, info.sample_rate, info.channels = si.duration, si.samplerate, si.channels
        except Exception as exc:  # pragma: no cover - depends on file
            if not ffmpeg_tools.find_tool("ffmpeg"):
                raise AudioError(f"Could not read audio file: {exc}") from exc
    if not info.title:
        info.title = p.stem
    return info


def _extract_art_bytes(mf) -> tuple[bytes, str] | None:
    try:
        tags = mf.tags
        if tags is None:
            pics = getattr(mf, "pictures", None)
            if pics:
                return pics[0].data, pics[0].mime
            return None
        # ID3
        if hasattr(tags, "getall"):
            apic = tags.getall("APIC")
            if apic:
                return apic[0].data, apic[0].mime
        # MP4
        if "covr" in tags:
            cov = tags["covr"][0]
            mime = "image/png" if getattr(cov, "imageformat", 13) == 14 else "image/jpeg"
            return bytes(cov), mime
        # FLAC
        pics = getattr(mf, "pictures", None)
        if pics:
            return pics[0].data, pics[0].mime
        # Ogg Vorbis / Opus
        if "metadata_block_picture" in tags:
            from mutagen.flac import Picture

            pic = Picture(base64.b64decode(tags["metadata_block_picture"][0]))
            return pic.data, pic.mime
    except Exception:
        return None
    return None


def extract_artwork(path: str | Path, out_dir: str | Path) -> Path | None:
    """Save embedded artwork as cover.png/cover.jpg in ``out_dir``. Returns path or None."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        import mutagen

        mf = mutagen.File(str(path))
        art = _extract_art_bytes(mf) if mf is not None else None
    except Exception:
        art = None
    if art:
        data, mime = art
        ext = ".png" if "png" in (mime or "") else ".jpg"
        dst = out_dir / f"cover{ext}"
        dst.write_bytes(data)
        return dst
    ff = ffmpeg_tools.find_tool("ffmpeg")
    if ff:
        dst = out_dir / "cover.png"
        proc = ffmpeg_tools.run([ff, "-y", "-v", "error", "-i", str(path), "-an", "-frames:v", "1", str(dst)], check=False)
        if proc.returncode == 0 and dst.is_file() and dst.stat().st_size > 0:
            return dst
    return None
