import json

from beatmap_studio.export.exporter import export_map
from beatmap_studio.mapping.config import MappingSettings
from beatmap_studio.mapping.generator import generate_difficulty
from beatmap_studio.mapping.style_profile import build_profile, load_preference, scale_preference


def test_profile_from_exported_maps(tmp_path, song_analysis):
    res, tm, secs = song_analysis
    ogg = tmp_path / "s.ogg"
    ogg.write_bytes(b"OggS" + b"\0" * 64)
    for i, style in enumerate(["Technical", "Fitness / Full-body"]):
        dm = generate_difficulty(res, tm, secs, MappingSettings(style=style, seed=i + 1)).dmap
        export_map(tmp_path / "maps", {"song_name": f"m{i}"}, tm, [dm], ogg, None, res.duration + tm.audio_shift)
    out = tmp_path / "profile.json"
    prof = build_profile(tmp_path / "maps", out)
    assert prof["maps_analysed"] == 2 and prof["notes"] > 200
    assert json.loads(out.read_text(encoding="utf-8"))["format"] == "BeatMapStudioStyleProfile"
    pref = load_preference(out, 0.0)
    assert all(abs(v - 1.0) < 1e-9 for v in pref.values())  # influence 0 = neutral
    full = load_preference(out, 1.0)
    assert full == scale_preference(prof["preference"], 1.0)
    # the preference actually changes generation
    a = generate_difficulty(res, tm, secs, MappingSettings(seed=3)).dmap
    b = generate_difficulty(res, tm, secs, MappingSettings(seed=3), preference={**full, "_diag_mult": 0.2}).dmap
    diag = lambda dm: sum(n.d in (4, 5, 6, 7) for n in dm.notes) / len(dm.notes)  # noqa: E731
    assert diag(b) < diag(a)
