"""Shared swing / parity / flow rules used by the generator and the validator.

Parity model (per hand): swings alternate between *forehand* (palm leads)
and *backhand* (back of hand leads). For both hands, downward swings are
forehand and upward swings are backhand. Horizontal swings: a forehand moves
the hand inward (left hand -> right, right hand -> left), a backhand moves it
outward.

Flow rule (BSMG wiki, "Basic Flow Concepts"): the angle between consecutive
swings of the same hand should be a reversal (180°) or close to it (135°);
90° only with enough time; 45°/0° is a reset.
"""
from __future__ import annotations

import math

from ..core.models import (
    DIRECTION_VECTORS, DOT, DOWN, DOWN_LEFT, DOWN_RIGHT, LEFT, RIGHT, UP, UP_LEFT, UP_RIGHT,
)

FOREHAND, BACKHAND = "F", "B"
LEFT_HAND, RIGHT_HAND = 0, 1


def parity_of(direction: int, hand: int) -> str | None:
    """Return F/B for a cut direction, or None for a dot (fits either)."""
    if direction in (DOWN, DOWN_LEFT, DOWN_RIGHT):
        return FOREHAND
    if direction in (UP, UP_LEFT, UP_RIGHT):
        return BACKHAND
    if direction == LEFT:
        return FOREHAND if hand == RIGHT_HAND else BACKHAND
    if direction == RIGHT:
        return FOREHAND if hand == LEFT_HAND else BACKHAND
    return None


def angle_of(direction: int) -> float | None:
    v = DIRECTION_VECTORS.get(direction)
    if v is None:
        return None
    return math.degrees(math.atan2(v[1], v[0])) % 360


def angle_change(prev_dir: int, new_dir: int) -> float | None:
    """Deviation (deg) of ``new_dir`` from a perfect reversal of ``prev_dir``.

    0 = perfect reversal (ideal), 45 = 135° pattern (fine), 90 = 90° pattern,
    135/180 = reset territory. ``None`` if either is a dot.
    """
    a, b = angle_of(prev_dir), angle_of(new_dir)
    if a is None or b is None:
        return None
    rev = (a + 180) % 360
    d = abs(b - rev) % 360
    return min(d, 360 - d)


def max_deviation_for_gap(gap_s: float, gap_beats: float) -> float:
    """How far from a perfect reversal a transition may be, given the time available."""
    if gap_s >= 1.2 or gap_beats >= 3:
        return 180.0  # a full reset is fine with enough time
    if gap_s >= 0.55 or gap_beats >= 1.5:
        return 90.0
    return 45.0


def direction_for(hand: int, parity: str, style: str) -> int:
    """Concrete cut direction for a hand/parity and an angle style.

    styles: straight, diag_in, diag_out, horiz, dot
    'in' means towards the body centre-line, 'out' away from it.
    """
    down = parity == FOREHAND
    left = hand == LEFT_HAND
    if style == "dot":
        return DOT
    if style == "straight":
        return DOWN if down else UP
    if style == "horiz":
        if down:  # forehand moves inward
            return RIGHT if left else LEFT
        return LEFT if left else RIGHT
    inward = style == "diag_in"
    if down:
        if left:
            return DOWN_RIGHT if inward else DOWN_LEFT
        return DOWN_LEFT if inward else DOWN_RIGHT
    if left:
        return UP_RIGHT if inward else UP_LEFT
    return UP_LEFT if inward else UP_RIGHT


def flip(parity: str) -> str:
    return BACKHAND if parity == FOREHAND else FOREHAND


def is_vision_block(x: int, y: int) -> bool:
    return y == 1 and x in (1, 2)


def lane_side_ok(hand: int, x: int) -> bool:
    return x <= 1 if hand == LEFT_HAND else x >= 2
