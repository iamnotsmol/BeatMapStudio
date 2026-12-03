"""Projects: save/reopen, autosave, duplicate, analysis cache, migration."""
import json

import pytest

from beatmap_studio.core.project import (PROJECT_VERSION, duplicate_project, has_newer_autosave, load_project, new_project)
from beatmap_studio.mapping.config import MappingSettings
from beatmap_studio.mapping.generator import generate_difficulty


def _project(tmp_path, song_analysis, name="Prōject 1"):
    res, tm, secs = song_analysis
    p = new_project(tmp_path / "Pröjects" / name, name)
    p.analysis, p.timing, p.sections = res, tm, [type(s).from_dict(s.to_dict()) for s in secs]
    p.audio_hash = "abc"
    p.difficulties["Expert"] = generate_difficulty(res, tm, secs, MappingSettings()).dmap
    p.sections[1].locked = True
    p.meta["song_name"] = "Sóng"
    return p


def test_save_and_reopen(tmp_path, song_analysis):
    p = _project(tmp_path, song_analysis)
    p.save()
    p.save_analysis_cache()
    q = load_project(p.path)
    assert q.meta["song_name"] == "Sóng"
    assert q.timing.to_dict() == p.timing.to_dict()
    assert [s.to_dict() for s in q.sections] == [s.to_dict() for s in p.sections]
    assert q.sections[1].locked
    a, b = q.difficulties["Expert"], p.difficulties["Expert"]
    assert [(n.b, n.x, n.y, n.c, n.d) for n in a.notes] == [(n.b, n.x, n.y, n.c, n.d) for n in b.notes]
    assert len(a.walls) == len(b.walls) and len(a.arcs) == len(b.arcs) and len(a.lights) == len(b.lights)
    assert q.analysis is not None and q.analysis.bpm == p.analysis.bpm  # from cache
    d = json.loads(open(p.path, encoding="utf-8").read())
    assert d["format"] == "BeatMapStudioProject" and d["version"] == PROJECT_VERSION


def test_analysis_cache_invalidated_by_audio_hash(tmp_path, song_analysis):
    p = _project(tmp_path, song_analysis)
    p.save()
    p.save_analysis_cache()
    d = json.loads(open(p.path, encoding="utf-8").read())
    d["audio_hash"] = "different"
    open(p.path, "w", encoding="utf-8").write(json.dumps(d))
    assert load_project(p.path).analysis is None


def test_autosave_recovery(tmp_path, song_analysis):
    p = _project(tmp_path, song_analysis)
    p.save()
    p.meta["song_name"] = "Changed"
    p.autosave()
    assert has_newer_autosave(p.path)
    assert load_project(p.path).meta["song_name"] == "Sóng"
    assert load_project(p.path, prefer_autosave=True).meta["song_name"] == "Changed"


def test_duplicate(tmp_path, song_analysis):
    p = _project(tmp_path, song_analysis)
    p.save()
    q = duplicate_project(p, tmp_path / "Pröjects" / "Copy", "Cöpy")
    assert q.path != p.path and q.name == "Cöpy"
    assert len(load_project(q.path).difficulties["Expert"].notes) == len(p.difficulties["Expert"].notes)


def test_corrupt_project(tmp_path):
    from beatmap_studio.core.errors import BeatMapStudioError

    f = tmp_path / "bad.bmsproj"
    f.write_text("{not json", encoding="utf-8")
    with pytest.raises(BeatMapStudioError):
        load_project(f)
