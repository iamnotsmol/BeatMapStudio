"""Shared application context passed to every page."""
from __future__ import annotations

import copy
import json

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from ..core.models import DifficultyMap, Section
from ..core.preferences import Preferences, save_preferences
from ..core.project import Project
from ..core.timing import TimingModel
from .player import AudioPlayer
from .workers import TaskRunner


class AppContext(QObject):
    project_loaded = Signal()
    analysis_changed = Signal()
    timing_changed = Signal()
    sections_changed = Signal()
    map_changed = Signal()
    validation_changed = Signal()
    meta_changed = Signal()
    navigate = Signal(int)
    jump_to_beat = Signal(float)
    status = Signal(str)

    def __init__(self, prefs: Preferences, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.project: Project | None = None
        self.runner = TaskRunner(self)
        self.player = AudioPlayer(self)
        self.undo = QUndoStack(self)
        self.current_difficulty = "Expert"
        self.dirty = False

    # ----------------------------------------------------------- helpers
    def has_project(self) -> bool:
        return self.project is not None

    def save_prefs(self) -> None:
        save_preferences(self.prefs)

    def mark_dirty(self) -> None:
        self.dirty = True

    def current_map(self) -> DifficultyMap | None:
        if not self.project:
            return None
        dm = self.project.difficulties.get(self.current_difficulty)
        if dm is None and self.project.difficulties:
            self.current_difficulty = next(iter(self.project.difficulties))
            dm = self.project.difficulties[self.current_difficulty]
        return dm

    # ------------------------------------------------------------- undo
    def snapshot(self) -> dict:
        p = self.project
        return {
            "difficulties": {k: v.to_dict() for k, v in p.difficulties.items()},
            "sections": [s.to_dict() for s in p.sections],
            "timing": p.timing.to_dict() if p.timing else None,
            "timing_approved": p.timing_approved,
        }

    def restore(self, snap: dict) -> None:
        p = self.project
        p.difficulties = {k: DifficultyMap.from_dict(v) for k, v in snap["difficulties"].items()}
        p.sections = [Section.from_dict(s) for s in snap["sections"]]
        old_timing = p.timing.to_dict() if p.timing else None
        p.timing = TimingModel.from_dict(snap["timing"]) if snap["timing"] else None
        p.timing_approved = snap["timing_approved"]
        if old_timing != snap["timing"]:
            self.timing_changed.emit()
        self.sections_changed.emit()
        self.map_changed.emit()
        self.mark_dirty()

    def push_change(self, text: str, before: dict) -> None:
        """Record an already-applied change (before -> current state) on the undo stack."""
        after = self.snapshot()
        if json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True):
            return
        self.undo.push(SnapshotCommand(self, text, before, after))
        self.mark_dirty()


class SnapshotCommand(QUndoCommand):
    def __init__(self, ctx: AppContext, text: str, before: dict, after: dict):
        super().__init__(text)
        self.ctx, self.before, self.after = ctx, copy.deepcopy(before), copy.deepcopy(after)
        self._first = True

    def redo(self) -> None:
        if self._first:  # change was already applied when pushed
            self._first = False
            return
        self.ctx.restore(self.after)

    def undo(self) -> None:
        self.ctx.restore(self.before)
