"""Audio preparation: decoding to a working copy and exporting song.ogg.

Replaces the Audacity step. The original file is never modified.

Timing contract: :func:`export_ogg` applies exactly ``TimingModel.audio_shift``
seconds (positive -> prepend silence, negative -> trim). No other timing
change is made, so ``map_time = source_time + audio_shift`` holds exactly
(to the sample).
"""
from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from ..core.errors import AudioError
from . import ffmpeg_tools


@dataclass
class AudioQualityReport:
    peak: float = 0.0
    clipped_samples: int = 0
    clipping_ratio: float = 0.0
    clipping_detected: bool = False
    leading_silence: float = 0.0
    trailing_silence: float = 0.0
    integrated_rms_db: float = -99.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ConversionSummary:
    original_format: str = ""
    export_format: str = "OGG Vorbis"
    original_duration: float = 0.0
    export_duration: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    adjustments: list[str] = field(default_factory=list)
    sync_offset: float = 0.0  # seconds added to the start (negative = trimmed)
    stream_copied: bool = False
    output: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def decode_to_wav(src: str | Path, dst: str | Path) -> Path:
    """Decode any supported input to a float32 WAV working copy (native rate/channels)."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_tools.find_tool("ffmpeg")
    if ff:
        tmp = dst.with_suffix(".part.wav")
        proc = ffmpeg_tools.run(
            [ff, "-y", "-v", "error", "-i", str(src), "-vn", "-map", "0:a:0", "-c:a", "pcm_f32le", str(tmp)],
            check=False,
        )
        if proc.returncode != 0 or not tmp.is_file():
            tmp.unlink(missing_ok=True)
            raise AudioError("FFmpeg could not decode the audio file:\n" + proc.stderr.decode("utf-8", "replace")[-800:])
        tmp.replace(dst)
        return dst
    # Fallback without ffmpeg: soundfile (WAV/FLAC/OGG/MP3 with recent libsndfile)
    try:
        import soundfile as sf

        data, sr = sf.read(str(src), dtype="float32", always_2d=True)
        sf.write(str(dst), data, sr, subtype="FLOAT")
        return dst
    except Exception as exc:
        raise AudioError(
            f"Cannot decode '{src.name}' without FFmpeg ({exc}). Install FFmpeg for MP3/M4A/AAC support."
        ) from exc


def load_wav(path: str | Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data, sr


def quality_report(data: np.ndarray, sr: int, silence_db: float = -50.0) -> AudioQualityReport:
    mono = np.abs(data).max(axis=1) if data.ndim == 2 else np.abs(data)
    rep = AudioQualityReport()
    if mono.size == 0:
        return rep
    rep.peak = float(mono.max())
    clip = mono >= 0.999
    rep.clipped_samples = int(clip.sum())
    rep.clipping_ratio = rep.clipped_samples / mono.size
    # Count runs of >=3 consecutive clipped samples as real digital clipping
    runs = 0
    if rep.clipped_samples:
        c = clip.astype(np.int8)
        edges = np.diff(np.concatenate([[0], c, [0]]))
        starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
        long_runs = (ends - starts) >= 3
        runs = int(long_runs.sum())
        run_samples = int((ends - starts)[long_runs].sum())
    else:
        run_samples = 0
    # many short flat-tops, or a meaningful amount of flat-topped audio overall
    rep.clipping_detected = runs > 10 or run_samples >= 64
    thr = 10 ** (silence_db / 20.0)
    loud = np.where(mono > thr)[0]
    if loud.size:
        rep.leading_silence = loud[0] / sr
        rep.trailing_silence = (mono.size - 1 - loud[-1]) / sr
    else:
        rep.leading_silence = mono.size / sr
    rms = float(np.sqrt(np.mean(np.square(data, dtype=np.float64))))
    rep.integrated_rms_db = 20 * np.log10(max(rms, 1e-9))
    return rep


def _is_vorbis_ogg(path: Path) -> bool:
    if path.suffix.lower() not in (".ogg", ".egg", ".oga"):
        return False
    info = ffmpeg_tools.ffprobe_json(path)
    if info:
        return any(s.get("codec_name") == "vorbis" for s in info.get("streams", []))
    try:
        import mutagen.oggvorbis as ov

        ov.OggVorbis(str(path))
        return True
    except Exception:
        return False


def export_ogg(
    src: str | Path,
    dst: str | Path,
    audio_shift: float = 0.0,
    normalize: bool = False,
    quality: int = 7,
    sample_rate: int | None = None,
) -> ConversionSummary:
    """Write ``song.ogg`` with exactly ``audio_shift`` seconds of timing change."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    summary = ConversionSummary(original_format=src.suffix.lower().lstrip(".").upper(), sync_offset=audio_shift, output=str(dst))
    shift_is_zero = abs(audio_shift) < 0.5e-3
    if shift_is_zero and not normalize and _is_vorbis_ogg(src):
        shutil.copyfile(src, dst)
        summary.stream_copied = True
        summary.adjustments.append("Source is already OGG Vorbis – copied without re-encoding")
    else:
        ff = ffmpeg_tools.require("ffmpeg")
        # Determine sample rate for sample-accurate delay
        sr = sample_rate
        info = ffmpeg_tools.ffprobe_json(src)
        if info:
            for s in info.get("streams", []):
                if s.get("codec_type") == "audio":
                    sr = sr or int(s.get("sample_rate") or 0)
                    break
        if not sr:
            try:
                import soundfile as sf

                sr = sf.info(str(src)).samplerate
            except Exception:
                sr = 44100
        filters = []
        if audio_shift > 0:
            n = int(round(audio_shift * sr))
            filters.append(f"adelay=delays={n}S:all=1")
            summary.adjustments.append(f"Prepended {audio_shift * 1000:.1f} ms of silence ({n} samples) to align beat 0")
        elif audio_shift < 0:
            n = int(round(-audio_shift * sr))
            filters.append(f"atrim=start_sample={n},asetpts=PTS-STARTPTS")
            summary.adjustments.append(f"Trimmed {-audio_shift * 1000:.1f} ms of leading audio ({n} samples) to align beat 0")
        if normalize:
            filters.append("loudnorm=I=-14:TP=-1.0:LRA=11")
            summary.adjustments.append("Loudness normalised to -14 LUFS (true peak -1 dBTP)")
        # Vorbis supports up to 48 kHz comfortably; resample only if the source is unusual.
        out_sr = sr if sr in (22050, 32000, 44100, 48000) else 44100
        if normalize and out_sr != sr:
            pass
        if out_sr != sr:
            summary.adjustments.append(f"Resampled {sr} Hz -> {out_sr} Hz")
        args = [ff, "-y", "-v", "error", "-i", str(src), "-vn", "-map", "0:a:0"]
        if filters:
            args += ["-af", ",".join(filters)]
        args += ["-ar", str(out_sr), "-c:a", "libvorbis", "-q:a", str(quality), "-map_metadata", "-1", str(dst)]
        tmp = dst.with_name(dst.stem + ".part.ogg")
        args[-1] = str(tmp)
        proc = ffmpeg_tools.run(args, check=False)
        if proc.returncode != 0:
            # fall back to the native vorbis encoder if libvorbis is unavailable
            args = [a if a != "libvorbis" else "vorbis" for a in args]
            args.insert(args.index("-q:a"), "-strict")
            args.insert(args.index("-q:a"), "-2")
            proc = ffmpeg_tools.run(args, check=False)
            if proc.returncode != 0:
                tmp.unlink(missing_ok=True)
                raise AudioError("OGG conversion failed:\n" + proc.stderr.decode("utf-8", "replace")[-800:])
        tmp.replace(dst)
        summary.adjustments.append(f"Encoded OGG Vorbis quality {quality} (~{[64,80,96,112,128,160,192,224,256,320,500][min(quality,10)]} kbps)")
    # Fill summary
    out = ffmpeg_tools.ffprobe_json(dst)
    if out:
        summary.export_duration = float(out.get("format", {}).get("duration") or 0)
        for s in out.get("streams", []):
            if s.get("codec_type") == "audio":
                summary.sample_rate = int(s.get("sample_rate") or 0)
                summary.channels = int(s.get("channels") or 0)
    else:
        try:
            import mutagen.oggvorbis as ov

            o = ov.OggVorbis(str(dst))
            summary.export_duration = o.info.length
            summary.sample_rate = o.info.sample_rate
            summary.channels = o.info.channels
        except Exception:
            pass
    src_info = ffmpeg_tools.ffprobe_json(src)
    if src_info:
        summary.original_duration = float(src_info.get("format", {}).get("duration") or 0)
    if not summary.adjustments:
        summary.adjustments.append("None")
    return summary
