"""Schema-specific serialisers: Info.dat v2.x and beatmap v3.3.0.

References (BSMG wiki, map-format/info.md and beatmap.md / lightshow.md):
* Info v2: ``_version``, ``_songName``, ``_songSubName``, ``_songAuthorName``,
  ``_levelAuthorName``, ``_beatsPerMinute``, ``_shuffle``, ``_shufflePeriod``,
  ``_previewStartTime``, ``_previewDuration``, ``_songFilename``,
  ``_coverImageFilename``, ``_environmentName``,
  ``_allDirectionsEnvironmentName``, ``_songTimeOffset`` (deprecated; always 0
  here), ``_difficultyBeatmapSets`` -> ``_beatmapCharacteristicName`` ->
  ``_difficultyBeatmaps`` (``_difficulty``, ``_difficultyRank``,
  ``_beatmapFilename``, ``_noteJumpMovementSpeed``, ``_noteJumpStartBeatOffset``).
* Beatmap v3: ``colorNotes`` {b,x,y,c,d,a}, ``bombNotes`` {b,x,y},
  ``obstacles`` {b,x,y,d,w,h}, ``sliders`` {c,b,x,y,d,mu,tb,tx,ty,tc,tmu,m},
  ``burstSliders`` {c,b,x,y,d,tb,tx,ty,sc,s}, ``bpmEvents`` {b,m},
  ``basicBeatmapEvents`` {b,et,i,f}, ``colorBoostBeatmapEvents`` {b,o}.

Info and difficulty files intentionally use *different* schema versions.
"""
from __future__ import annotations

from ..core.models import DIFFICULTY_RANK, DifficultyMap
from ..core.timing import TimingModel

BEATMAP_VERSION = "3.3.0"
INFO_VERSIONS = ("2.0.0", "2.1.0")


def _r(x: float, nd: int = 6) -> float:
    v = round(float(x), nd)
    return int(v) if v == int(v) and abs(v) < 1e15 else v


def beatmap_v3(dm: DifficultyMap, tm: TimingModel) -> dict:
    d: dict = {"version": BEATMAP_VERSION}
    d["bpmEvents"] = [{"b": _r(b), "m": _r(m, 4)} for b, m in tm.bpm_changes] if tm.is_variable else []
    d["rotationEvents"] = []
    d["colorNotes"] = [{"b": _r(n.b), "x": int(n.x), "y": int(n.y), "c": int(n.c), "d": int(n.d), "a": int(n.a)} for n in dm.notes]
    d["bombNotes"] = [{"b": _r(n.b), "x": int(n.x), "y": int(n.y)} for n in dm.bombs]
    d["obstacles"] = [{"b": _r(w.b), "x": int(w.x), "y": int(w.y), "d": _r(w.d), "w": int(w.w), "h": int(w.h)} for w in dm.walls]
    d["sliders"] = [
        {"c": int(a.c), "b": _r(a.b), "x": int(a.x), "y": int(a.y), "d": int(a.d), "mu": _r(a.mu), "tb": _r(a.tb),
         "tx": int(a.tx), "ty": int(a.ty), "tc": int(a.tc), "tmu": _r(a.tmu), "m": int(a.m)}
        for a in dm.arcs
    ]
    d["burstSliders"] = [
        {"c": int(c.c), "b": _r(c.b), "x": int(c.x), "y": int(c.y), "d": int(c.d), "tb": _r(c.tb), "tx": int(c.tx),
         "ty": int(c.ty), "sc": int(c.sc), "s": _r(c.s)}
        for c in dm.chains
    ]
    d["waypoints"] = []
    d["basicBeatmapEvents"] = [{"b": _r(e.b), "et": int(e.et), "i": int(e.i), "f": _r(e.f, 4)} for e in dm.lights]
    d["colorBoostBeatmapEvents"] = [{"b": _r(e.b), "o": bool(e.o)} for e in dm.boosts]
    d["lightColorEventBoxGroups"] = []
    d["lightRotationEventBoxGroups"] = []
    d["lightTranslationEventBoxGroups"] = []
    d["basicEventTypesWithKeywords"] = {"d": []}
    d["useNormalEventsAsCompatibleEvents"] = True
    return d


def info_v2(
    meta: dict,
    tm: TimingModel,
    difficulties: list[DifficultyMap],
    version: str = "2.0.0",
    song_filename: str = "song.ogg",
    cover_filename: str = "cover.png",
    app_version: str = "",
) -> dict:
    if version not in INFO_VERSIONS:
        raise ValueError(f"Unsupported Info.dat version {version}")
    env = meta.get("environment", "DefaultEnvironment")
    info = {
        "_version": version,
        "_songName": meta.get("song_name", ""),
        "_songSubName": meta.get("song_sub_name", ""),
        "_songAuthorName": meta.get("artist", ""),
        "_levelAuthorName": meta.get("mapper", ""),
        "_beatsPerMinute": _r(tm.bpm, 4),
        "_shuffle": 0,
        "_shufflePeriod": 0.5,
        "_previewStartTime": _r(meta.get("preview_start_map", 0.0), 3),
        "_previewDuration": _r(meta.get("preview_duration", 10.0), 3),
        "_songFilename": song_filename,
        "_coverImageFilename": cover_filename,
        "_environmentName": env,
        "_allDirectionsEnvironmentName": "GlassDesertEnvironment",
        "_songTimeOffset": 0,
        "_customData": {"_editors": {"_lastEditedBy": "BeatMapStudio", "BeatMapStudio": {"version": app_version}}},
    }
    if version == "2.1.0":
        info["_environmentNames"] = [env]
        info["_colorSchemes"] = []
    sets: dict[str, list] = {}
    for dm in sorted(difficulties, key=lambda d: DIFFICULTY_RANK[d.difficulty]):
        entry = {
            "_difficulty": dm.difficulty,
            "_difficultyRank": DIFFICULTY_RANK[dm.difficulty],
            "_beatmapFilename": dm.filename,
            "_noteJumpMovementSpeed": _r(dm.njs, 3),
            "_noteJumpStartBeatOffset": _r(dm.njs_offset, 3),
        }
        if version == "2.1.0":
            entry["_environmentNameIdx"] = 0
        sets.setdefault(dm.characteristic, []).append(entry)
    info["_difficultyBeatmapSets"] = [
        {"_beatmapCharacteristicName": ch, "_difficultyBeatmaps": lst} for ch, lst in sets.items()
    ]
    return info
