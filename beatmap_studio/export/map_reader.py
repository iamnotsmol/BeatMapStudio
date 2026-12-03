"""Reading existing Beat Saber maps (Info v2/v4, beatmap v2/v3).

Used for "Import existing beatmap", export verification and the My Mapping
Style analyser. v4 beatmaps are read for notes/obstacles/arcs/chains only.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..core.errors import BeatMapStudioError
from ..core.models import Arc, Bomb, BoostEvent, Chain, DifficultyMap, LightEvent, Note, Wall
from ..core.timing import TimingModel


@dataclass
class LoadedMap:
    folder: Path
    info: dict
    info_version: str
    meta: dict
    timing: TimingModel
    difficulties: list[DifficultyMap] = field(default_factory=list)
    audio_file: Path | None = None
    cover_file: Path | None = None
    beatmap_versions: dict = field(default_factory=dict)


def _load_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise BeatMapStudioError(f"Missing file: {p.name}")
    except json.JSONDecodeError as exc:
        raise BeatMapStudioError(f"{p.name} is not valid JSON: {exc}")


def find_info(folder: Path) -> Path:
    for name in ("Info.dat", "info.dat", "Info.json"):
        if (folder / name).is_file():
            return folder / name
    raise BeatMapStudioError(f"No Info.dat found in {folder}")


def read_beatmap(data: dict) -> tuple[DifficultyMap, list[tuple[float, float]], str]:
    """Parse a difficulty file. Returns (map, bpm_changes, version)."""
    dm = DifficultyMap()
    ver = str(data.get("version") or data.get("_version") or "2.0.0")
    bpm_changes: list[tuple[float, float]] = []
    if ver.startswith("3"):
        for n in data.get("colorNotes", []):
            dm.notes.append(Note(b=n.get("b", 0), x=n.get("x", 0), y=n.get("y", 0), c=n.get("c", 0), d=n.get("d", 0), a=n.get("a", 0)))
        for n in data.get("bombNotes", []):
            dm.bombs.append(Bomb(b=n.get("b", 0), x=n.get("x", 0), y=n.get("y", 0)))
        for w in data.get("obstacles", []):
            dm.walls.append(Wall(b=w.get("b", 0), x=w.get("x", 0), y=w.get("y", 0), d=w.get("d", 0), w=w.get("w", 1), h=w.get("h", 5)))
        for a in data.get("sliders", []):
            dm.arcs.append(Arc(c=a.get("c", 0), b=a.get("b", 0), x=a.get("x", 0), y=a.get("y", 0), d=a.get("d", 0), mu=a.get("mu", 1),
                               tb=a.get("tb", 0), tx=a.get("tx", 0), ty=a.get("ty", 0), tc=a.get("tc", 0), tmu=a.get("tmu", 1), m=a.get("m", 0)))
        for c in data.get("burstSliders", []):
            dm.chains.append(Chain(c=c.get("c", 0), b=c.get("b", 0), x=c.get("x", 0), y=c.get("y", 0), d=c.get("d", 0), tb=c.get("tb", 0),
                                   tx=c.get("tx", 0), ty=c.get("ty", 0), sc=c.get("sc", 3), s=c.get("s", 1)))
        for e in data.get("basicBeatmapEvents", []):
            dm.lights.append(LightEvent(b=e.get("b", 0), et=e.get("et", 0), i=e.get("i", 0), f=e.get("f", 1.0)))
        for e in data.get("colorBoostBeatmapEvents", []):
            dm.boosts.append(BoostEvent(b=e.get("b", 0), o=bool(e.get("o", False))))
        bpm_changes = [(e.get("b", 0), e.get("m", 120)) for e in data.get("bpmEvents", [])]
    elif ver.startswith("4"):
        cnd = data.get("colorNotesData", [])
        for n in data.get("colorNotes", []):
            md = cnd[n.get("i", 0)] if n.get("i", 0) < len(cnd) else {}
            dm.notes.append(Note(b=n.get("b", 0), x=md.get("x", 0), y=md.get("y", 0), c=md.get("c", 0), d=md.get("d", 0), a=md.get("a", 0)))
        od = data.get("obstaclesData", [])
        for w in data.get("obstacles", []):
            md = od[w.get("i", 0)] if w.get("i", 0) < len(od) else {}
            dm.walls.append(Wall(b=w.get("b", 0), x=md.get("x", 0), y=md.get("y", 0), d=md.get("d", 1), w=md.get("w", 1), h=md.get("h", 5)))
    else:  # v2
        for n in data.get("_notes", []):
            t = n.get("_type", 0)
            if t == 3:
                dm.bombs.append(Bomb(b=n.get("_time", 0), x=n.get("_lineIndex", 0), y=n.get("_lineLayer", 0)))
            elif t in (0, 1):
                dm.notes.append(Note(b=n.get("_time", 0), x=n.get("_lineIndex", 0), y=n.get("_lineLayer", 0), c=t, d=n.get("_cutDirection", 8)))
        for w in data.get("_obstacles", []):
            t = w.get("_type", 0)
            if t == 1:
                y, h = 2, 3
            elif t == 2:
                y, h = w.get("_lineLayer", 0), w.get("_height", 5)
            else:
                y, h = 0, 5
            dm.walls.append(Wall(b=w.get("_time", 0), x=w.get("_lineIndex", 0), y=y, d=w.get("_duration", 1), w=w.get("_width", 1), h=h))
        for a in data.get("_sliders", []):
            dm.arcs.append(Arc(c=a.get("_colorType", 0), b=a.get("_headTime", 0), x=a.get("_headLineIndex", 0), y=a.get("_headLineLayer", 0),
                               d=a.get("_headCutDirection", 0), mu=a.get("_headControlPointLengthMultiplier", 1), tb=a.get("_tailTime", 0),
                               tx=a.get("_tailLineIndex", 0), ty=a.get("_tailLineLayer", 0), tc=a.get("_tailCutDirection", 0),
                               tmu=a.get("_tailControlPointLengthMultiplier", 1), m=a.get("_sliderMidAnchorMode", 0)))
        for e in data.get("_events", []):
            t = e.get("_type", 0)
            if t == 100:
                bpm_changes.append((e.get("_time", 0), e.get("_floatValue", 120)))
            elif t == 5:
                dm.boosts.append(BoostEvent(b=e.get("_time", 0), o=bool(e.get("_value", 0))))
            else:
                dm.lights.append(LightEvent(b=e.get("_time", 0), et=t, i=e.get("_value", 0), f=e.get("_floatValue", 1.0)))
        cd = data.get("_customData") or {}
        for c in cd.get("_BPMChanges", []) or cd.get("_bpmChanges", []):
            bpm_changes.append((c.get("_time", 0), c.get("_BPM", c.get("_bpm", 120))))
    dm.sort()
    return dm, bpm_changes, ver


def load_map_folder(folder: str | Path) -> LoadedMap:
    folder = Path(folder)
    info_p = find_info(folder)
    info = _load_json(info_p)
    ver = str(info.get("_version") or info.get("version") or "2.0.0")
    if ver.startswith("4"):
        song = info.get("song", {})
        audio = info.get("audio", {})
        bpm = float(audio.get("bpm", 120))
        meta = {"song_name": song.get("title", ""), "song_sub_name": song.get("subTitle", ""), "artist": song.get("author", ""),
                "mapper": "", "preview_start_map": audio.get("previewStartTime", 0), "preview_duration": audio.get("previewDuration", 10),
                "environment": (info.get("environmentNames") or ["DefaultEnvironment"])[0]}
        audio_name = audio.get("songFilename", "song.ogg")
        cover = info.get("coverImageFilename", "cover.png")
        diffs = [(b.get("characteristic", "Standard"), b.get("difficulty", "Expert"), b.get("beatmapDataFilename"),
                  b.get("noteJumpMovementSpeed", 16), b.get("noteJumpStartBeatOffset", 0)) for b in info.get("difficultyBeatmaps", [])]
    else:
        bpm = float(info.get("_beatsPerMinute", 120))
        meta = {"song_name": info.get("_songName", ""), "song_sub_name": info.get("_songSubName", ""),
                "artist": info.get("_songAuthorName", ""), "mapper": info.get("_levelAuthorName", ""),
                "preview_start_map": info.get("_previewStartTime", 0), "preview_duration": info.get("_previewDuration", 10),
                "environment": info.get("_environmentName", "DefaultEnvironment"), "song_time_offset": info.get("_songTimeOffset", 0)}
        audio_name = info.get("_songFilename", "song.ogg")
        cover = info.get("_coverImageFilename", "cover.png")
        diffs = []
        for s in info.get("_difficultyBeatmapSets", []):
            for b in s.get("_difficultyBeatmaps", []):
                diffs.append((s.get("_beatmapCharacteristicName", "Standard"), b.get("_difficulty", "Expert"), b.get("_beatmapFilename"),
                              b.get("_noteJumpMovementSpeed", 16), b.get("_noteJumpStartBeatOffset", 0)))
    lm = LoadedMap(folder=folder, info=info, info_version=ver, meta=meta, timing=TimingModel(bpm_changes=[(0.0, bpm)]))
    lm.audio_file = folder / audio_name if (folder / audio_name).is_file() else None
    lm.cover_file = folder / cover if cover and (folder / cover).is_file() else None
    bpm_changes_all: list[tuple[float, float]] = []
    for ch, diff, fname, njs, off in diffs:
        if not fname or not (folder / fname).is_file():
            continue
        dm, bc, bver = read_beatmap(_load_json(folder / fname))
        dm.difficulty, dm.characteristic, dm.njs, dm.njs_offset = diff, ch, float(njs or 16), float(off or 0)
        lm.difficulties.append(dm)
        lm.beatmap_versions[fname] = bver
        if bc and not bpm_changes_all:
            bpm_changes_all = bc
    if bpm_changes_all:
        changes = sorted((float(b), float(m)) for b, m in bpm_changes_all)
        if changes[0][0] > 0:
            changes.insert(0, (0.0, bpm))
        lm.timing = TimingModel(bpm_changes=changes)
    return lm
