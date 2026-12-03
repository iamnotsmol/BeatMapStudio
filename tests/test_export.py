"""Schema and export integrity (Info.dat v2 + beatmap v3.3.0)."""
import json
import zipfile

import pytest

from beatmap_studio.core.errors import ExportBlockedError
from beatmap_studio.core.models import Note
from beatmap_studio.core.timing import TimingModel
from beatmap_studio.export.exporter import export_map, safe_folder_name
from beatmap_studio.export.map_reader import load_map_folder
from beatmap_studio.export.schema_v3 import beatmap_v3, info_v2
from beatmap_studio.mapping.config import MappingSettings
from beatmap_studio.mapping.generator import generate_difficulty

V3_KEYS = {"version", "bpmEvents", "rotationEvents", "colorNotes", "bombNotes", "obstacles", "sliders", "burstSliders", "waypoints",
           "basicBeatmapEvents", "colorBoostBeatmapEvents", "lightColorEventBoxGroups", "lightRotationEventBoxGroups",
           "lightTranslationEventBoxGroups", "basicEventTypesWithKeywords", "useNormalEventsAsCompatibleEvents"}


@pytest.fixture(scope="module")
def maps(song_analysis):
    res, tm, secs = song_analysis
    return [generate_difficulty(res, tm, secs, MappingSettings(difficulty=d)).dmap for d in ("Hard", "Expert")]


def _fake_ogg(path):
    path.write_bytes(b"OggS" + b"\0" * 64)
    return path


def test_beatmap_v3_schema(song_analysis, maps):
    tm = song_analysis[1]
    d = beatmap_v3(maps[1], tm)
    assert set(d) == V3_KEYS and d["version"] == "3.3.0"
    assert d["bpmEvents"] == []  # constant tempo -> BPM lives in Info.dat only
    for n in d["colorNotes"]:
        assert set(n) == {"b", "x", "y", "c", "d", "a"}
    for w in d["obstacles"]:
        assert set(w) == {"b", "x", "y", "d", "w", "h"}
    for c in d["burstSliders"]:
        assert c["s"] > 0 and c["sc"] >= 2
    json.dumps(d)  # serialisable


def test_variable_tempo_bpm_events(maps):
    tm = TimingModel(bpm_changes=[(0.0, 120.0), (32.0, 150.0)])
    d = beatmap_v3(maps[0], tm)
    assert d["bpmEvents"] == [{"b": 0.0, "m": 120.0}, {"b": 32.0, "m": 150.0}]


@pytest.mark.parametrize("ver", ["2.0.0", "2.1.0"])
def test_info_schema(song_analysis, maps, ver):
    tm = song_analysis[1]
    info = info_v2({"song_name": "Sóng", "artist": "Ärtist", "mapper": "me"}, tm, maps, version=ver)
    assert info["_version"] == ver
    assert info["_songTimeOffset"] == 0  # offset is baked into song.ogg
    assert info["_beatsPerMinute"] == pytest.approx(tm.bpm)
    sets = info["_difficultyBeatmapSets"]
    assert sets[0]["_beatmapCharacteristicName"] == "Standard"
    diffs = sets[0]["_difficultyBeatmaps"]
    assert [d["_difficulty"] for d in diffs] == ["Hard", "Expert"]
    assert [d["_difficultyRank"] for d in diffs] == [5, 7]
    assert diffs[1]["_beatmapFilename"] == "ExpertStandard.dat"


def test_export_roundtrip_unicode_paths(tmp_path, song_analysis, maps):
    res, tm, secs = song_analysis
    out = tmp_path / "WIP Lévels 音"
    out.mkdir()
    ogg = _fake_ogg(tmp_path / "sóng.ogg")
    meta = {"song_name": "Tëst / Sóng: 1?", "artist": "Ärtist", "mapper": "me"}
    r = export_map(out, meta, tm, maps, ogg, None, res.duration + tm.audio_shift, make_zip=True, zip_dir=tmp_path / "zips")
    folder = out / safe_folder_name("Tëst / Sóng: 1? - Ärtist")
    assert r.folder == str(folder) and folder.is_dir()
    assert {"Info.dat", "song.ogg", "cover.png", "HardStandard.dat", "ExpertStandard.dat"} <= {p.name for p in folder.iterdir()}
    assert r.ok, r.verification
    lm = load_map_folder(folder)
    assert len(lm.difficulties) == 2
    assert len(lm.difficulties[1].notes) == len(maps[1].notes)
    assert lm.timing.bpm == pytest.approx(tm.bpm)
    with zipfile.ZipFile(r.zip_path) as z:
        assert "Info.dat" in z.namelist()
    # overwrite protection + backup
    with pytest.raises(FileExistsError):
        export_map(out, meta, tm, maps, ogg, None, res.duration + tm.audio_shift)
    r2 = export_map(out, meta, tm, maps, ogg, None, res.duration + tm.audio_shift, overwrite=True, backup_dir=tmp_path / "bk")
    assert r2.backup and (tmp_path / "bk").is_dir()


def test_critical_errors_block_export(tmp_path, song_analysis, maps):
    res, tm, secs = song_analysis
    bad = maps[1].copy()
    bad.notes.append(Note(b=8.0, x=7, y=1, c=0, d=1))  # outside the grid
    with pytest.raises(ExportBlockedError):
        export_map(tmp_path, {"song_name": "x"}, tm, [bad], _fake_ogg(tmp_path / "s.ogg"), None, res.duration + tm.audio_shift)
    assert not any(tmp_path.glob("*/Info.dat"))


def test_safe_folder_name():
    assert "/" not in safe_folder_name("a/b\\c:d*e?f\"g<h>i|j")
    assert safe_folder_name("  CON  ") != "CON"
