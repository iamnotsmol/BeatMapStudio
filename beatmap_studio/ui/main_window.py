"""Main application window: navigation, menus, background tasks and project actions."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__, pipeline
from ..audio import ffmpeg_tools
from ..core.errors import CancelledError, DependencyError, ExportBlockedError, LowConfidenceError
from ..core.models import DIFFICULTY_LABELS
from ..core.project import duplicate_project, has_newer_autosave, load_project, new_project
from ..core.preferences import Preferences, default_projects_dir
from ..export import chromapper
from ..export.exporter import safe_folder_name
from ..mapping.generator import ALL_PARTS
from . import theme
from .context import AppContext
from .dialogs import QuickResultDialog, SettingsDialog
from .pages_a import AudioPage, DashboardPage
from .pages_b import BeatPage, ConfigPage
from .pages_c import ExportPage, PreviewPage, ValidationPage

log = logging.getLogger("beatmapstudio")

NAV = ["01  Dashboard", "02  Audio & Song Info", "03  Beat Analysis", "04  Mapping Configuration",
       "05  Beatmap Preview", "06  Validation Report", "07  Export"]
P_DASH, P_AUDIO, P_BEAT, P_CONFIG, P_PREVIEW, P_VALID, P_EXPORT = range(7)


def _reporter(worker) -> pipeline.Reporter:
    return pipeline.Reporter(worker.report, worker.cancel_event)


def _preference(settings) -> dict | None:
    """Optional personal-style preference weights (My Mapping Style)."""
    if not settings.style_profile or settings.style_influence <= 0:
        return None
    try:
        from ..mapping.style_profile import load_preference

        return load_preference(settings.style_profile, settings.style_influence)
    except Exception as exc:  # noqa: BLE001 - a bad profile must not stop generation
        log.warning("Style profile ignored: %s", exc)
        return None


class MainWindow(QMainWindow):
    def __init__(self, prefs: Preferences):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)
        ctx = self.ctx = AppContext(prefs, self)
        if not prefs.projects_dir:
            prefs.projects_dir = str(default_projects_dir())
        ffmpeg_tools.set_override("ffmpeg", prefs.ffmpeg_path or None)
        ffmpeg_tools.set_override("ffprobe", prefs.ffprobe_path or None)

        central = QWidget()
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 18, 0, 12)
        logo = QLabel(f"<span style='color:{theme.BLUE};font-weight:700'>Beat</span><span style='color:{theme.RED};font-weight:700'>Map</span> Studio")
        logo.setStyleSheet("font-size: 15pt; padding: 0 18px 4px 18px;")
        sl.addWidget(logo)
        self.proj_lbl = QLabel("No project")
        self.proj_lbl.setObjectName("Faint")
        self.proj_lbl.setWordWrap(True)
        self.proj_lbl.setStyleSheet("padding: 0 18px 12px 18px;")
        sl.addWidget(self.proj_lbl)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        for n in NAV:
            self.nav.addItem(QListWidgetItem(n))
        self.nav.currentRowChanged.connect(self._goto)
        sl.addWidget(self.nav, 1)
        self.flow_lbl = QLabel("")
        self.flow_lbl.setObjectName("Faint")
        self.flow_lbl.setWordWrap(True)
        self.flow_lbl.setStyleSheet("padding: 0 18px;")
        sl.addWidget(self.flow_lbl)
        h.addWidget(side)

        self.stack = QStackedWidget()
        self.dash = DashboardPage(ctx)
        self.audio = AudioPage(ctx)
        self.beat = BeatPage(ctx)
        self.config = ConfigPage(ctx)
        self.preview = PreviewPage(ctx)
        self.valid = ValidationPage(ctx)
        self.exportp = ExportPage(ctx)
        self.pages = [self.dash, self.audio, self.beat, self.config, self.preview, self.valid, self.exportp]
        for p in self.pages:
            self.stack.addWidget(p)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # status bar with real progress + cancel
        sb = self.statusBar()
        self.stage_lbl = QLabel("")
        self.prog = QProgressBar()
        self.prog.setFixedWidth(260)
        self.prog.setRange(0, 1000)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("Danger")
        self.cancel_btn.clicked.connect(ctx.runner.cancel)
        sb.addPermanentWidget(self.stage_lbl)
        sb.addPermanentWidget(self.prog)
        sb.addPermanentWidget(self.cancel_btn)
        self._busy(False)

        self._menus()
        self._connect()
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave)
        self._apply_autosave()
        if prefs.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(prefs.window_geometry.encode()))
            except Exception:  # noqa: BLE001
                pass
        self.nav.setCurrentRow(P_DASH)
        self._refresh_all()
        if not ffmpeg_tools.find_tool("ffmpeg"):
            QTimer.singleShot(300, lambda: QMessageBox.warning(
                self, "FFmpeg not found",
                "FFmpeg is required to decode and convert audio.\n\nInstall FFmpeg (or place ffmpeg.exe in the app's bin folder) "
                "and set its location in Settings."))

    # ------------------------------------------------------------ setup
    def _menus(self) -> None:
        mb = self.menuBar()
        f = mb.addMenu("&File")

        def act(menu, text, slot, shortcut=None):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(slot)
            menu.addAction(a)
            return a

        act(f, "Quick Generate from audio…", self.dash._pick_quick, "Ctrl+G")
        act(f, "New project from audio…", self.dash._pick_new, "Ctrl+N")
        act(f, "Open project…", self.dash._pick_open, "Ctrl+O")
        act(f, "Import existing beatmap folder…", self.dash._pick_import)
        f.addSeparator()
        act(f, "Save project", self.save_project, QKeySequence.StandardKey.Save)
        act(f, "Save project as…", self.save_as)
        act(f, "Duplicate project…", self.duplicate)
        f.addSeparator()
        act(f, "Export beatmap…", lambda: self.nav.setCurrentRow(P_EXPORT), "Ctrl+E")
        f.addSeparator()
        act(f, "Quit", self.close, QKeySequence.StandardKey.Quit)
        e = mb.addMenu("&Edit")
        u = self.ctx.undo.createUndoAction(self, "Undo")
        u.setShortcut(QKeySequence.StandardKey.Undo)
        r = self.ctx.undo.createRedoAction(self, "Redo")
        r.setShortcut(QKeySequence.StandardKey.Redo)
        e.addAction(u)
        e.addAction(r)
        e.addSeparator()
        act(e, "Settings…", self.open_settings, "Ctrl+,")
        t = mb.addMenu("&Tools")
        act(t, "Re-analyse audio", lambda: self.reanalyse(None))
        act(t, "Generate beatmap", self.generate, "F5")
        act(t, "Validate", self.revalidate, "F7")
        act(t, "Auto-fix issues", self.autofix)
        act(t, "Build personal style profile from my maps…", self.build_style_profile)
        act(t, "Open in ChroMapper", self.exportp.open_chromapper)
        hm = mb.addMenu("&Help")
        act(hm, "Workflow overview", self._help)
        act(hm, "About", self._about)

    def _connect(self) -> None:
        c = self.ctx
        r = c.runner
        r.started.connect(lambda t: (self._busy(True), self.stage_lbl.setText(t)))
        r.progress.connect(self._progress)
        r.done.connect(self._task_done)
        r.error.connect(self._task_error)
        c.status.connect(lambda s: self.statusBar().showMessage(s, 8000))
        c.navigate.connect(self.nav.setCurrentRow)
        c.project_loaded.connect(self._refresh_all)
        c.analysis_changed.connect(self._refresh_all)
        c.map_changed.connect(self._map_changed)
        c.validation_changed.connect(self.valid.refresh)
        c.sections_changed.connect(lambda: self.preview.refresh() if self.stack.currentIndex() == P_PREVIEW else None)
        c.meta_changed.connect(self._update_title)
        self.dash.quick_requested.connect(self.quick_generate)
        self.dash.new_requested.connect(self.new_from_audio)
        self.dash.open_requested.connect(self.open_project)
        self.dash.import_map_requested.connect(self.import_map)
        self.dash.settings_requested.connect(self.open_settings)
        self.audio.replace_audio.connect(self.new_from_audio)
        self.audio.prepare_audio.connect(self.prepare_audio)
        self.beat.reanalyse_requested.connect(self.reanalyse)
        self.config.generate_requested.connect(self.generate)
        self.preview.regenerate_requested.connect(self.regenerate)
        self.valid.autofix_requested.connect(self.autofix)
        self.valid.revalidate_requested.connect(self.revalidate)
        self.exportp.export_requested.connect(self.export)

    # ------------------------------------------------------------ helpers
    def _busy(self, on: bool) -> None:
        self.prog.setVisible(on)
        self.cancel_btn.setVisible(on)
        if not on:
            self.stage_lbl.setText("")
            self.prog.setValue(0)

    def _progress(self, stage: int, name: str, frac: float, detail: str) -> None:
        n = len(pipeline.STAGES)
        self.stage_lbl.setText(f"Stage {stage + 1}/{n}: {name}" + (f" – {detail}" if detail and detail != name else ""))
        self.prog.setValue(int(1000 * min(1.0, max(0.0, frac))))

    def _task_done(self, result, cb) -> None:
        self._busy(False)
        if cb:
            cb(result)

    def _task_error(self, exc, tb, cb) -> None:
        self._busy(False)
        if cb and cb(exc):
            return
        if isinstance(exc, CancelledError):
            self.statusBar().showMessage("Cancelled.", 6000)
            return
        if isinstance(exc, DependencyError):
            QMessageBox.critical(self, "Missing dependency", str(exc))
            return
        box = QMessageBox(QMessageBox.Icon.Critical, "Error", str(exc) or exc.__class__.__name__, parent=self)
        box.setDetailedText(tb)
        box.exec()

    def _run(self, title: str, fn, *args, on_done=None, on_error=None, **kw) -> bool:
        if self.ctx.runner.busy:
            self.statusBar().showMessage("Another task is still running – wait or cancel it.", 6000)
            return False
        self.ctx.player.stop()
        return self.ctx.runner.run(title, fn, *args, on_done=on_done, on_error=on_error, **kw)

    def _need_project(self, analysed: bool = False) -> bool:
        p = self.ctx.project
        if not p:
            QMessageBox.information(self, APP_NAME, "Open or create a project first (Dashboard).")
            return False
        if analysed and (p.analysis is None or p.timing is None):
            QMessageBox.information(self, APP_NAME, "Analyse the audio first (Beat Analysis page).")
            return False
        return True

    def _goto(self, i: int) -> None:
        if i < 0:
            return
        self.stack.setCurrentIndex(i)
        page = self.pages[i]
        if hasattr(page, "refresh"):
            page.refresh()
        if hasattr(page, "activate"):
            page.activate()

    def _refresh_all(self) -> None:
        self._update_title()
        for p in self.pages:
            if hasattr(p, "refresh"):
                try:
                    p.refresh()
                except Exception:  # noqa: BLE001 - a page refresh must not kill the app
                    log.exception("refresh failed for %s", type(p).__name__)
        cur = self.pages[self.stack.currentIndex()]
        if hasattr(cur, "activate"):
            cur.activate()

    def _map_changed(self) -> None:
        self.ctx.mark_dirty()
        self.preview.refresh()
        self.valid.refresh()
        self.exportp.refresh()
        self._update_title()

    def _update_title(self) -> None:
        p = self.ctx.project
        if not p:
            self.proj_lbl.setText("No project")
            self.flow_lbl.setText("")
            self.setWindowTitle(f"{APP_NAME} {__version__}")
            return
        self.proj_lbl.setText(f"{p.meta.get('song_name') or p.name}\n{Path(p.path).parent}")
        self.setWindowTitle(f"{'• ' if self.ctx.dirty else ''}{p.name} – {APP_NAME} {__version__}")
        steps = [("Audio imported", p.working_audio.is_file()), ("Analysed", p.analysis is not None),
                 ("Beat grid approved", p.timing_approved), ("Generated", bool(p.difficulties)),
                 ("Validated", bool(p.validation)), ("Exported", bool(p.export.get("last_folder")))]
        self.flow_lbl.setText("<br>".join(f"<span style='color:{theme.GREEN if ok else theme.TEXT_FAINT}'>{'✓' if ok else '○'} {s}</span>"
                                          for s, ok in steps))

    def set_project(self, p, nav: int | None = None) -> None:
        self.ctx.player.unload()
        self.ctx.project = p
        self.ctx.undo.clear()
        self.ctx.dirty = False
        if p.settings.get("difficulty"):
            self.ctx.current_difficulty = p.settings["difficulty"]
        if p.difficulties and self.ctx.current_difficulty not in p.difficulties:
            self.ctx.current_difficulty = next(iter(p.difficulties))
        self.ctx.prefs.add_recent(p.path)
        self.ctx.save_prefs()
        self.ctx.project_loaded.emit()
        if nav is not None:
            self.nav.setCurrentRow(nav)

    def _confirm_discard(self) -> bool:
        if not self.ctx.project or not self.ctx.dirty:
            return True
        r = QMessageBox.question(self, APP_NAME, "Save changes to the current project?",
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Cancel:
            return False
        if r == QMessageBox.StandardButton.Save:
            self.save_project()
        return True

    def _project_folder_for(self, stem: str) -> Path:
        base = Path(self.ctx.prefs.projects_dir or default_projects_dir()) / safe_folder_name(stem)
        folder, k = base, 2
        while folder.exists() and any(folder.iterdir()):
            folder, k = Path(f"{base} ({k})"), k + 1
        return folder

    # ------------------------------------------------------------ project actions
    def new_from_audio(self, path: str) -> None:
        if not self._confirm_discard():
            return
        stem = Path(path).stem
        p = new_project(self._project_folder_for(stem), stem)
        prefs = self.ctx.prefs

        def job(worker):
            rep = _reporter(worker)
            pipeline.import_audio(p, path, rep, mapper=prefs.mapper_name)
            if prefs.detect_bpm:
                pipeline.analyse(p, rep, detect_variable=prefs.detect_variable_bpm)
            if prefs.auto_convert_audio and p.timing is not None:
                pipeline.prepare_audio(p, rep)
            p.save()
            return p

        self._run("Importing audio", job, on_done=lambda proj: self.set_project(proj, P_BEAT if proj.analysis else P_AUDIO))

    def open_project(self, path: str) -> None:
        if not self._confirm_discard():
            return
        if not Path(path).is_file():
            QMessageBox.warning(self, APP_NAME, f"Project file not found:\n{path}")
            self.ctx.prefs.recent_projects = [x for x in self.ctx.prefs.recent_projects if x != path]
            self.ctx.save_prefs()
            self.dash.refresh()
            return
        prefer_auto = False
        if has_newer_autosave(path):
            prefer_auto = QMessageBox.question(
                self, "Recover autosave?",
                "An autosaved version newer than the saved project exists (the app may have closed unexpectedly).\n\nRecover it?",
            ) == QMessageBox.StandardButton.Yes
        try:
            p = load_project(path, prefer_autosave=prefer_auto)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, APP_NAME, f"Could not open project:\n{exc}")
            return
        self.set_project(p, P_PREVIEW if p.difficulties else (P_BEAT if p.analysis else P_AUDIO))
        if prefer_auto:
            self.ctx.dirty = True
            self._update_title()

    def import_map(self, folder: str) -> None:
        if not self._confirm_discard():
            return
        prefs = self.ctx.prefs

        def job(worker):
            return pipeline.import_existing_map(folder, prefs.projects_dir or default_projects_dir(), _reporter(worker), prefs.mapper_name)

        self._run("Importing beatmap", job, on_done=lambda p: self.set_project(p, P_PREVIEW))

    def save_project(self) -> None:
        p = self.ctx.project
        if not p:
            return
        try:
            p.save()
        except OSError as exc:
            QMessageBox.critical(self, APP_NAME, f"Could not save project:\n{exc}")
            return
        self.ctx.dirty = False
        self.ctx.prefs.add_recent(p.path)
        self.ctx.save_prefs()
        self._update_title()
        self.statusBar().showMessage(f"Saved {p.path}", 5000)

    def save_as(self) -> None:
        self.duplicate(title="Save project as")

    def duplicate(self, title: str = "Duplicate project") -> None:
        p = self.ctx.project
        if not p:
            return
        name, ok = QInputDialog.getText(self, title, "New project name:", text=f"{p.name} copy")
        if not ok or not name.strip():
            return
        try:
            p.save()
            q = duplicate_project(p, self._project_folder_for(name.strip()), name.strip())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, APP_NAME, f"Could not duplicate project:\n{exc}")
            return
        self.set_project(q, self.stack.currentIndex())
        self.statusBar().showMessage(f"Now editing {q.path}", 6000)

    def _autosave(self) -> None:
        p = self.ctx.project
        if p and self.ctx.dirty and not self.ctx.runner.busy:
            try:
                p.autosave()
            except OSError as exc:
                log.warning("Autosave failed: %s", exc)

    def _apply_autosave(self) -> None:
        s = int(self.ctx.prefs.autosave_seconds)
        if s > 0:
            self.autosave_timer.start(s * 1000)
        else:
            self.autosave_timer.stop()

    def open_settings(self) -> None:
        d = SettingsDialog(self.ctx.prefs, self)
        if d.exec():
            self.ctx.save_prefs()
            self._apply_autosave()
            self._refresh_all()

    # ------------------------------------------------------------ workflow
    def quick_generate(self, path: str, ignore_confidence: bool = False, project=None) -> None:
        if project is None and not self._confirm_discard():
            return
        prefs = self.ctx.prefs
        settings = prefs.mapping_settings()
        diffs = list(dict.fromkeys([settings.difficulty] + list(prefs.difficulties)))

        def job(worker):
            return pipeline.quick_generate(path, prefs.projects_dir or default_projects_dir(), settings, diffs, prefs.mapper_name,
                                           prefs.min_confidence, worker.report, worker.cancel_event, project=project,
                                           ignore_confidence=ignore_confidence)

        def done(res):
            self.ctx.current_difficulty = settings.difficulty
            self.set_project(res.project, P_PREVIEW)
            self._show_quick_result(res.summary)

        def err(exc):
            if isinstance(exc, LowConfidenceError):
                # the project was saved up to analysis; load it so the user can review the grid
                pp = getattr(exc, "project_path", "")
                proj = load_project(pp) if pp and Path(pp).is_file() else None
                if proj:
                    self.set_project(proj, P_BEAT)
                box = QMessageBox(QMessageBox.Icon.Warning, "Please review the beat grid", str(exc), parent=self)
                review = box.addButton("Review beat grid", QMessageBox.ButtonRole.AcceptRole)
                anyway = box.addButton("Generate anyway", QMessageBox.ButtonRole.DestructiveRole)
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.exec()
                if box.clickedButton() is anyway and proj:
                    self.quick_generate(path, ignore_confidence=True, project=proj)
                elif box.clickedButton() is review:
                    self.nav.setCurrentRow(P_BEAT)
                return True
            return False

        self._run("Quick Generate", job, on_done=done, on_error=err)

    def _show_quick_result(self, summary: dict) -> None:
        d = QuickResultDialog(summary, self)
        code = d.exec()
        if code == QuickResultDialog.PREVIEW:
            self.nav.setCurrentRow(P_PREVIEW)
        elif code == QuickResultDialog.REGENERATE:
            self.regenerate(None, set(ALL_PARTS), True)
        elif code == QuickResultDialog.EXPORT:
            self.nav.setCurrentRow(P_EXPORT)
        elif code == QuickResultDialog.CHROMAPPER:
            self.nav.setCurrentRow(P_EXPORT)
            self.exportp.refresh()
            if self.ctx.prefs.export_dir:
                self.export(self.ctx.prefs.export_dir, False, self.ctx.prefs.info_version, then_open=True)
            else:
                QMessageBox.information(self, APP_NAME, "Choose an export folder (your Beat Saber CustomWIPLevels folder) on the "
                                        "Export page, export, then open the map in ChroMapper.")

    def reanalyse(self, bpm_hint) -> None:
        if not self._need_project():
            return
        p = self.ctx.project
        prefs = self.ctx.prefs
        if p.difficulties and QMessageBox.question(
                self, APP_NAME, "Re-analysing replaces the beat grid and sections. Existing notes keep their beat positions "
                                "and may no longer line up. Continue?") != QMessageBox.StandardButton.Yes:
            return
        before = self.ctx.snapshot()

        def job(worker):
            pipeline.analyse(p, _reporter(worker), detect_variable=prefs.detect_variable_bpm, force=True, bpm_hint=bpm_hint)
            return p

        def done(_):
            self.ctx.push_change("Re-analyse", before)
            self.ctx.analysis_changed.emit()
            self.ctx.timing_changed.emit()
            self.statusBar().showMessage(f"Analysis complete: {p.timing.bpm:g} BPM, confidence {p.analysis.confidence:.2f}", 8000)

        self._run("Analysing", job, on_done=done)

    def prepare_audio(self) -> None:
        if not self._need_project(analysed=True):
            return
        p = self.ctx.project

        def job(worker):
            return pipeline.prepare_audio(p, _reporter(worker))

        def done(_):
            self.ctx.mark_dirty()
            self.audio.refresh()
            self.statusBar().showMessage("song.ogg prepared.", 6000)

        self._run("Converting audio", job, on_done=done)

    def generate(self) -> None:
        if not self._need_project(analysed=True):
            return
        p = self.ctx.project
        if not p.timing_approved:
            r = QMessageBox.question(self, "Beat grid not approved",
                                     f"Timing confidence: {p.analysis.confidence:.2f} ({p.analysis.confidence_label}).\n\n"
                                     "Generate with the current beat grid anyway? (Approve it on the Beat Analysis page to skip this.)")
            if r != QMessageBox.StandardButton.Yes:
                self.nav.setCurrentRow(P_BEAT)
                return
        settings = self.config.settings()
        diffs = self.config.selected_difficulties()
        if p.difficulties and QMessageBox.question(self, APP_NAME, "Replace the existing generated map(s)? (Undo is available.)") != QMessageBox.StandardButton.Yes:
            return
        self._generate(None, set(ALL_PARTS), settings, diffs, "Generate beatmap")

    def regenerate(self, region, parts, variation: bool) -> None:
        if not self._need_project(analysed=True):
            return
        p = self.ctx.project
        settings = self.config.settings()
        if variation:
            settings.seed = int(settings.seed) + 1
            p.settings = settings.to_dict()
        if not p.difficulties:
            self.generate()
            return
        diffs = [self.ctx.current_difficulty] if region is not None or set(parts) != set(ALL_PARTS) else list(p.difficulties)
        label = "New variation" if variation else ("Regenerate section" if region else "Regenerate " + "/".join(sorted(parts)))
        self._generate(region, parts, settings, diffs, label)

    def _generate(self, region, parts, settings, diffs, label) -> None:
        p = self.ctx.project
        before = self.ctx.snapshot()
        pref = _preference(settings)

        def job(worker):
            rep = _reporter(worker)
            pipeline.generate(p, settings, diffs, rep, region=region, parts=parts, preference=pref)
            pipeline.validate_project(p, rep)
            return p

        def done(_):
            if settings.difficulty in p.difficulties and (region is None and set(parts) == set(ALL_PARTS)):
                self.ctx.current_difficulty = settings.difficulty
            self.ctx.push_change(label, before)
            self.ctx.map_changed.emit()
            self.ctx.validation_changed.emit()
            if self.stack.currentIndex() not in (P_PREVIEW,):
                self.nav.setCurrentRow(P_PREVIEW)
            crit = sum(1 for lst in p.validation.values() for x in lst if x.get("severity") == "critical")
            self.statusBar().showMessage(f"{label}: done (seed {settings.seed}). {crit} critical issue(s).", 8000)

        self._run(label, job, on_done=done)

    def revalidate(self) -> None:
        if not self._need_project(analysed=True):
            return
        p = self.ctx.project

        def job(worker):
            return pipeline.validate_project(p, _reporter(worker))

        self._run("Validating", job, on_done=lambda _: (self.ctx.validation_changed.emit(), self.exportp.refresh(), self._update_title()))

    def autofix(self) -> None:
        if not self._need_project(analysed=True):
            return
        p = self.ctx.project
        before = self.ctx.snapshot()

        def job(worker):
            return pipeline.validate_project(p, _reporter(worker), fix=True)

        def done(_):
            self.ctx.push_change("Auto-fix", before)
            self.ctx.map_changed.emit()
            self.ctx.validation_changed.emit()
            self.statusBar().showMessage("Auto-fix applied (locked sections untouched). Review the remaining issues.", 8000)

        self._run("Auto-fixing", job, on_done=done)

    def export(self, out_dir: str, make_zip: bool, info_version: str, then_open: bool = False, overwrite: bool = False) -> None:
        if not self._need_project(analysed=True):
            return
        p = self.ctx.project
        if not p.difficulties:
            QMessageBox.information(self, APP_NAME, "Generate a beatmap before exporting.")
            return
        self.ctx.prefs.export_dir = self.ctx.prefs.export_dir or out_dir
        self.ctx.save_prefs()

        def job(worker):
            rep = _reporter(worker)
            pipeline.validate_project(p, rep)
            return pipeline.export(p, out_dir, overwrite=overwrite, make_zip=make_zip, info_version=info_version, rep=rep)

        def done(res):
            p.save()
            self.ctx.dirty = False
            self.ctx.validation_changed.emit()
            lines = [f"Exported to: {res.folder}"]
            if getattr(res, "zip_path", None):
                lines.append(f"ZIP: {res.zip_path}")
            if getattr(res, "backup", None):
                lines.append(f"Previous version backed up to: {res.backup}")
            lines += ["", "Files:"] + [f"  {f}" for f in getattr(res, "files", [])]
            lines += ["", "Verification:"] + [f"  {v}" for v in getattr(res, "verification", [])]
            warns = [f"{i.difficulty}: {i.message}" for i in getattr(res, "issues", []) if i.severity == "warning"][:30]
            if warns:
                lines += ["", "Warnings (exported anyway):"] + [f"  {w}" for w in warns]
            lines += ["", "Automated checks passed is not the same as playtested: open the map in ChroMapper and test it in-game."]
            self.exportp.show_result("\n".join(lines))
            self._update_title()
            self.statusBar().showMessage("Export complete.", 8000)
            if then_open:
                self.exportp.open_chromapper()

        def err(exc):
            if isinstance(exc, FileExistsError):
                r = QMessageBox.question(self, "Overwrite?", f"{exc}\n\nOverwrite it? The existing folder is backed up first.")
                if r == QMessageBox.StandardButton.Yes:
                    self.export(out_dir, make_zip, info_version, then_open, overwrite=True)
                return True
            if isinstance(exc, ExportBlockedError):
                self.ctx.validation_changed.emit()
                QMessageBox.warning(self, "Export blocked", f"{exc}\n\nFix the critical errors (Validation Report → Auto-Fix) and export again.")
                self.nav.setCurrentRow(P_VALID)
                return True
            return False

        self._run("Exporting", job, on_done=done, on_error=err)

    def build_style_profile(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder containing your own maps (searched recursively)",
                                                  self.ctx.prefs.export_dir)
        if not folder:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save style profile", str(Path(self.ctx.prefs.projects_dir or ".") / "my_style_profile.json"),
                                             "Style profile (*.json)")
        if not out:
            return

        def job(worker):
            from ..mapping.style_profile import build_profile

            return build_profile(folder, out, progress=lambda f, msg: worker.report(5, "Analysing your maps", f, msg),
                                 cancel=worker.cancel_event)

        def done(prof):
            n = prof.get("maps_analysed", 0)
            QMessageBox.information(self, "Style profile", f"Analysed {n} difficulty file(s) – {prof.get('notes', 0)} notes.\n\nSaved to {out}\n\n"
                                    "Load it on the Mapping Configuration page and set the influence slider.")

        self._run("Building style profile", job, on_done=done)

    # ------------------------------------------------------------ misc
    def _help(self) -> None:
        QMessageBox.information(self, "Workflow", (
            "1  Import audio (Dashboard / Audio)\n2  Analyse – check BPM, first beat and sections (Beat Analysis)\n"
            "3  Approve the beat grid\n4  Configure difficulty, style, density (Mapping Configuration)\n5  Generate and review (Beatmap Preview)\n"
            "6  Validate and Auto-Fix (Validation Report)\n7  Export to CustomWIPLevels and open in ChroMapper\n8  Playtest in Beat Saber\n\n"
            "Quick Generate runs steps 1–6 in one click and stops for review if the timing confidence is low.\n\n"
            "See docs/USER_MANUAL.md for details."))

    def _about(self) -> None:
        QMessageBox.about(self, APP_NAME, f"<b>{APP_NAME} {__version__}</b><br>Local Beat Saber map generator.<br><br>"
                          "All audio analysis and mapping runs on this computer. Generated maps are a starting point – "
                          "edit them in ChroMapper and playtest them.<br><br>Uses FFmpeg, librosa, NumPy, SciPy, PySide6 and pyqtgraph; "
                          "see THIRD_PARTY_NOTICES.md.")

    def closeEvent(self, ev) -> None:  # noqa: N802
        if self.ctx.runner.busy:
            if QMessageBox.question(self, APP_NAME, "A task is running. Cancel it and quit?") != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
            self.ctx.runner.cancel()
        if not self._confirm_discard():
            ev.ignore()
            return
        self.ctx.player.unload()
        self.ctx.prefs.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.ctx.save_prefs()
        ev.accept()


__all__ = ["MainWindow", "DIFFICULTY_LABELS", "chromapper"]
