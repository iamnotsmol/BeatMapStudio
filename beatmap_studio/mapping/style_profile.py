"""My Mapping Style – statistical analysis of the user's own maps.

This is deliberately a transparent statistical model, not machine learning:
it measures how the user's maps differ from neutral reference rates
(diagonal share, doubles, outer lanes, top row, pattern signatures …) and
turns those ratios into gentle multipliers for the pattern selector and
note realiser.  ``style_influence`` (0–1) scales how strongly they apply.

Only maps the user points at are read; nothing is uploaded anywhere.
"""
from __future__ import annotations

import json
import threading
from collections import Counter
from pathlib import Path
from typing import Callable

import numpy as np

from ..core.errors import CancelledError
from ..core.models import DIRECTION_ANGLE, DifficultyMap
from ..export.map_reader import load_map_folder

PROFILE_FORMAT = "BeatMapStudioStyleProfile"
PROFILE_VERSION = 1

# Neutral reference rates (typical modern Expert maps; used only as the
# "1.0" point for the multipliers).
REFERENCE = {
    "diag_share": 0.35, "dot_share": 0.06, "double_share": 0.10, "outer_share": 0.35, "top_share": 0.12,
    "horizontal_share": 0.08, "same_hand_share": 0.05, "crossover_share": 0.02, "stream_share": 0.15,
    "wide_move_share": 0.25,
}


def _signatures(dm: DifficultyMap, bpm: float) -> dict:
    notes = sorted((n for n in dm.notes if n.c in (0, 1)), key=lambda n: (n.b, n.c))
    n = len(notes)
    if n < 16:
        return {}
    spb = 60.0 / bpm
    diag = sum(1 for x in notes if x.d in (4, 5, 6, 7))
    dots = sum(1 for x in notes if x.d == 8)
    horiz = sum(1 for x in notes if x.d in (2, 3))
    outer = sum(1 for x in notes if x.x in (0, 3))
    top = sum(1 for x in notes if x.y == 2)
    beats = Counter(round(x.b, 3) for x in notes)
    doubles = sum(1 for x in notes if beats[round(x.b, 3)] >= 2)
    crossover = sum(1 for x in notes if (x.c == 0 and x.x >= 2) or (x.c == 1 and x.x <= 1))
    # sequence features
    order = [x.c for x in notes]
    same_hand = sum(1 for a, b, na, nb in zip(order, order[1:], notes, notes[1:]) if a == b and nb.b - na.b > 1e-3)
    gaps = np.diff([x.b for x in notes])
    stream = int(np.sum((gaps > 1e-3) & (gaps <= 0.26)))
    per_hand = {0: [x for x in notes if x.c == 0], 1: [x for x in notes if x.c == 1]}
    wide = 0
    moves = 0
    angle_changes = []
    for hand in per_hand.values():
        for a, b in zip(hand, hand[1:]):
            moves += 1
            if abs(a.x - b.x) + abs(a.y - b.y) >= 2:
                wide += 1
            if a.d in DIRECTION_ANGLE and b.d in DIRECTION_ANGLE:
                diff = abs(DIRECTION_ANGLE[a.d] - DIRECTION_ANGLE[b.d]) % 360
                angle_changes.append(min(diff, 360 - diff))
    dur_s = max(1e-6, (notes[-1].b - notes[0].b) * spb)
    return {
        "notes": n, "nps": n / dur_s,
        "diag_share": diag / n, "dot_share": dots / n, "horizontal_share": horiz / n, "outer_share": outer / n,
        "top_share": top / n, "double_share": doubles / n, "crossover_share": crossover / n,
        "same_hand_share": same_hand / max(1, n - 1), "stream_share": stream / max(1, n - 1),
        "wide_move_share": wide / max(1, moves),
        "mean_angle_change": float(np.mean(angle_changes)) if angle_changes else 0.0,
        "walls_per_min": len(dm.walls) / (dur_s / 60), "arcs_per_min": len(dm.arcs) / (dur_s / 60),
        "chains_per_min": len(dm.chains) / (dur_s / 60), "lights_per_min": len(dm.lights) / (dur_s / 60),
    }


def find_map_folders(root: str | Path) -> list[Path]:
    root = Path(root)
    out = []
    for info in list(root.rglob("Info.dat")) + list(root.rglob("info.dat")):
        if info.parent not in out:
            out.append(info.parent)
    return sorted(out)


def build_profile(root: str | Path, out_path: str | Path | None = None,
                  progress: Callable[[float, str], None] | None = None, cancel: threading.Event | None = None) -> dict:
    folders = find_map_folders(root)
    if not folders:
        raise FileNotFoundError(f"No map folders (Info.dat) found under {root}")
    per_map = []
    for i, f in enumerate(folders):
        if cancel is not None and cancel.is_set():
            raise CancelledError("Style analysis cancelled")
        if progress:
            progress(i / len(folders), f.name)
        try:
            lm = load_map_folder(f)
        except Exception:  # noqa: BLE001 - skip unreadable maps
            continue
        for dm in lm.difficulties:
            sig = _signatures(dm, lm.timing.bpm)
            if sig:
                sig.update({"map": f.name, "difficulty": dm.difficulty})
                per_map.append(sig)
    if not per_map:
        raise ValueError("No readable difficulties with at least 16 notes were found.")
    total = sum(m["notes"] for m in per_map)
    keys = [k for k in per_map[0] if isinstance(per_map[0][k], (int, float)) and k != "notes"]
    agg = {k: float(sum(m[k] * m["notes"] for m in per_map) / total) for k in keys}
    by_diff: dict[str, dict] = {}
    for m in per_map:
        by_diff.setdefault(m["difficulty"], []).append(m["nps"])
    prof = {
        "format": PROFILE_FORMAT, "version": PROFILE_VERSION, "source": str(root),
        "maps_analysed": len(per_map), "notes": total, "stats": agg,
        "nps_by_difficulty": {d: round(float(np.median(v)), 2) for d, v in by_diff.items()},
        "per_map": per_map,
    }
    prof["preference"] = preference_from_stats(agg)
    if out_path:
        Path(out_path).write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
    if progress:
        progress(1.0, "done")
    return prof


def _ratio(stats: dict, key: str, lo: float = 0.4, hi: float = 2.5) -> float:
    ref = REFERENCE[key]
    return float(np.clip((stats.get(key, ref) + 0.02) / (ref + 0.02), lo, hi))


def preference_from_stats(stats: dict) -> dict:
    """Full-strength multipliers (influence 1.0)."""
    diag, dbl, outer, top = (_ratio(stats, k) for k in ("diag_share", "double_share", "outer_share", "top_share"))
    horiz, same, cross, stream, wide = (_ratio(stats, k) for k in
                                         ("horizontal_share", "same_hand_share", "crossover_share", "stream_share", "wide_move_share"))
    return {
        "_diag_mult": diag, "_double_mult": dbl, "_wide_mult": outer, "_top_mult": top,
        "diag_flow": diag, "pendulum": diag, "double_v": dbl, "double_hit": dbl, "mirror_pair": dbl,
        "side_to_side": horiz, "sweep": wide, "wave": wide, "staircase": wide,
        "same_hand": same, "crossover": cross, "alt_stream": stream, "burst": stream,
    }


def scale_preference(pref: dict, influence: float) -> dict:
    """Interpolate multipliers geometrically between neutral (1.0) and the profile."""
    k = float(np.clip(influence, 0.0, 1.0))
    return {name: float(v) ** k for name, v in pref.items()}


def load_preference(path: str | Path, influence: float) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("format") != PROFILE_FORMAT:
        raise ValueError("Not a BeatMap Studio style profile")
    return scale_preference(d.get("preference") or preference_from_stats(d.get("stats", {})), influence)
