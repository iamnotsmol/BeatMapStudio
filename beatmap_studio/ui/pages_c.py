"""Pages 05 Beatmap Preview, 06 Validation Report and 07 Export."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from ..core.models import DIFFICULTY_LABELS, DIFFICULTY_RANK
from ..export import chromapper
from ..mapping.stats import compute_stats
from ..validation.validator import Issue, status_text, summarize
from . import theme
from .context import AppContext
from .pages_a import TransportBar, fmt_time, page_header, scroll_page
from .widgets import GridPreview, MapTimeline, card, label


class PreviewPage(QWidget):
    regenerate_requested = Signal(object, object, bool)  # region|None, parts set, new_variation

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.region: tuple[float, float] | None = None
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(page_header("Beatmap Preview", "Scrub, play and inspect the generated map. Select a section to regenerate or lock it."))
        top = QHBoxLayout()
        top.addWidget(QLabel("Difficulty"))
        self.diff = QComboBox()
        self.diff.currentIndexChanged.connect(self._diff_changed)
        top.addWidget(self.diff)
        self.follow = QCheckBox("Follow playback")
        self.follow.setChecked(True)
        top.addWidget(self.follow)
        top.addStretch(1)
        undo = QPushButton("↶ Undo")
        undo.clicked.connect(ctx.undo.undo)
        redo = QPushButton("↷ Redo")
        redo.clicked.connect(ctx.undo.redo)
        ctx.undo.canUndoChanged.connect(undo.setEnabled)
        ctx.undo.canRedoChanged.connect(redo.setEnabled)
        undo.setEnabled(False)
        redo.setEnabled(False)
        top.addWidget(undo)
        top.addWidget(redo)
        lay.addLayout(top)

        mid = QHBoxLayout()
        tc, tl = card()
        self.timeline = MapTimeline()
        self.timeline.seek_requested.connect(self._seek_beat)
        tl.addWidget(self.timeline)
        self.transport = TransportBar(ctx, self._loop_range)
        tl.addWidget(self.transport)
        tl.addWidget(label("Notes: red = left saber, blue = right saber, arrow = cut direction (circle = dot). Rows are bands "
                           "(bottom/middle/top) with 4 lanes each. Pink blocks = walls, curves = arcs, dotted = chains, "
                           "squares below = lighting (per light group), green = notes/second.", "Faint", wrap=True))
        mid.addWidget(tc, 4)
        side = QVBoxLayout()
        gc, gl = card("Playfield at cursor")
        self.grid = GridPreview()
        gl.addWidget(self.grid)
        side.addWidget(gc)
        sc, sl = card("Statistics")
        self.stats = label("—", wrap=True)
        self.stats.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.stats)
        side.addWidget(sc, 1)
        mid.addLayout(side, 1)
        lay.addLayout(mid)

        bottom = QHBoxLayout()
        secc, secl = card("Sections")
        self.sections = QListWidget()
        self.sections.currentRowChanged.connect(self._select_section)
        secl.addWidget(self.sections)
        lk = QPushButton("Lock / unlock selected section")
        lk.clicked.connect(self._toggle_lock)
        secl.addWidget(lk)
        bottom.addWidget(secc, 2)
        rc, rl = card("Regenerate")
        self.region_lbl = label("Selection: none (whole map)", "Dim")
        rl.addWidget(self.region_lbl)
        g = QGridLayout()
        buttons = [
            ("Regenerate entire map", None, {"notes", "walls", "arcs", "lights"}, False),
            ("Regenerate selected section", "sel", {"notes", "walls", "arcs", "lights"}, False),
            ("Notes only", "sel?", {"notes"}, False),
            ("Walls only", "sel?", {"walls"}, False),
            ("Arcs and chains only", "sel?", {"arcs"}, False),
            ("Lighting only", "sel?", {"lights"}, False),
        ]
        for i, (text, reg, parts, var) in enumerate(buttons):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, reg=reg, parts=parts, var=var: self._regen(reg, parts, var))
            g.addWidget(b, i // 2, i % 2)
        var = QPushButton("Generate New Variation")
        var.setObjectName("Primary")
        var.clicked.connect(lambda: self._regen(None, {"notes", "walls", "arcs", "lights"}, True))
        g.addWidget(var, 3, 0, 1, 2)
        rl.addLayout(g)
        rl.addWidget(label("Locked sections are never changed. Transitions into and out of a regenerated section are re-checked for parity and flow. "
                           "'… only' buttons apply to the selected section, or the whole map if nothing is selected.", "Faint", wrap=True))
        bottom.addWidget(rc, 3)
        lay.addLayout(bottom)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))
        ctx.player.position_changed.connect(self._pos)
        ctx.jump_to_beat.connect(self.jump)

    def _loop_range(self):
        if self.region and self.ctx.project and self.ctx.project.timing:
            tm = self.ctx.project.timing
            return float(tm.beat_to_time(self.region[0])), float(tm.beat_to_time(self.region[1]))
        x0, x1 = self.timeline.getPlotItem().getViewBox().viewRange()[0]
        tm = self.ctx.project.timing if self.ctx.project else None
        return (float(tm.beat_to_time(max(0, x0))), float(tm.beat_to_time(x1))) if tm else (0, 0)

    def activate(self) -> None:
        p = self.ctx.project
        if p and p.timing and p.working_audio.is_file():
            self.ctx.player.load(p.working_audio, p.timing.audio_shift)

    def _pos(self, t: float) -> None:
        p = self.ctx.project
        if not self.isVisible() or not p or not p.timing:
            return
        b = float(p.timing.time_to_beat(t))
        self.timeline.set_cursor_beat(b)
        self.grid.set_beat(b)
        if self.follow.isChecked() and self.ctx.player.playing:
            self.timeline.follow(b)

    def _seek_beat(self, b: float) -> None:
        p = self.ctx.project
        if p and p.timing:
            self.ctx.player.seek_map(float(p.timing.beat_to_time(max(0.0, b))))
            self.grid.set_beat(b)
            self.timeline.set_cursor_beat(b)

    def jump(self, b: float) -> None:
        self._seek_beat(b)
        self.timeline.setXRange(b - 4, b + 12, padding=0)

    def refresh(self) -> None:
        p = self.ctx.project
        self.diff.blockSignals(True)
        self.diff.clear()
        if p:
            for d in sorted(p.difficulties, key=lambda d: DIFFICULTY_RANK[d]):
                self.diff.addItem(DIFFICULTY_LABELS[d], d)
            i = self.diff.findData(self.ctx.current_difficulty)
            self.diff.setCurrentIndex(max(0, i))
        self.diff.blockSignals(False)
        self._draw()

    def _diff_changed(self, _i):
        d = self.diff.currentData()
        if d:
            self.ctx.current_difficulty = d
        self._draw()

    def _draw(self) -> None:
        p = self.ctx.project
        dm = self.ctx.current_map()
        tm = p.timing if p else None
        sections = p.sections if p else []
        end_beat = float(tm.time_to_beat((p.analysis.duration if p.analysis else 60) + tm.audio_shift)) if tm else 64
        self.timeline.set_map(dm, tm, sections, end_beat)
        key = (p.path if p else None, self.ctx.current_difficulty)
        if key != getattr(self, "_zoom_key", None):  # first view of this map: show ~16 bars, not the whole song
            self._zoom_key = key
            self.timeline.setXRange(-1, 64, padding=0)
        self.grid.set_map(dm)
        self.sections.blockSignals(True)
        self.sections.clear()
        for s in sections:
            it = QListWidgetItem(f"{'🔒 ' if s.locked else ''}{s.label}   beats {s.start:g}–{s.end:g}")
            self.sections.addItem(it)
        self.sections.blockSignals(False)
        if dm and tm:
            st = compute_stats(dm, tm, sections)
            rows = [
                ("Total notes", st.notes), ("Left / right", f"{st.left} / {st.right}"), ("Doubles", st.doubles),
                ("Average NPS", st.avg_nps), ("Peak NPS (2 s)", st.peak_nps), ("Walls", st.walls), ("Arcs", st.arcs),
                ("Chains", st.chains), ("Lighting events", st.lights), ("NJS / offset", f"{dm.njs:g} / {dm.njs_offset:g}"),
                ("Estimated difficulty*", st.est_difficulty), ("Estimated intensity*", st.intensity), ("Seed", dm.seed),
            ]
            html = "<table>" + "".join(f"<tr><td style='color:{theme.TEXT_DIM};padding-right:10px'>{k}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"
            html += "<br><b>Section density</b><br>" + "<br>".join(f"{x['label']}: {x['nps']} nps" for x in st.section_nps)
            html += f"<br><br><span style='color:{theme.TEXT_FAINT}'>*heuristic estimate, not an official rating</span>"
            self.stats.setText(html)
        else:
            self.stats.setText("No map generated yet. Use Mapping Configuration → Generate Beatmap, or Quick Generate.")

    def _select_section(self, row: int) -> None:
        p = self.ctx.project
        if not p or row < 0 or row >= len(p.sections):
            self.region = None
            self.region_lbl.setText("Selection: none (whole map)")
            return
        s = p.sections[row]
        self.region = (s.start, s.end)
        self.timeline.show_selection(s.start, s.end)
        self.timeline.setXRange(s.start - 2, s.end + 2, padding=0)
        self.region_lbl.setText(f"Selection: {s.label} (beats {s.start:g}–{s.end:g}){' – LOCKED' if s.locked else ''}")

    def _toggle_lock(self) -> None:
        p = self.ctx.project
        row = self.sections.currentRow()
        if not p or row < 0:
            return
        before = self.ctx.snapshot()
        p.sections[row].locked = not p.sections[row].locked
        self.ctx.push_change("Lock section" if p.sections[row].locked else "Unlock section", before)
        self.ctx.sections_changed.emit()
        self._draw()
        self.sections.setCurrentRow(row)

    def _regen(self, reg, parts, variation: bool) -> None:
        region = None
        if reg == "sel":
            if not self.region:
                self.ctx.status.emit("Select a section first.")
                return
            region = self.region
        elif reg == "sel?":
            region = self.region
        self.regenerate_requested.emit(region, parts, variation)


SEV_COL = {"critical": theme.RED, "warning": theme.AMBER, "suggestion": theme.TEXT_DIM}


class ValidationPage(QWidget):
    autofix_requested = Signal()
    revalidate_requested = Signal()

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(page_header("Validation Report", "Automated technical, timing and gameplay checks. Double-click an issue to jump to it in the preview."))
        top = QHBoxLayout()
        self.summary = label("", "Dim")
        top.addWidget(self.summary, 1)
        top.addWidget(QLabel("Show"))
        self.filter = QComboBox()
        self.filter.addItems(["All", "Critical errors", "Gameplay warnings", "Improvement suggestions", "Timing issues", "Flow and parity issues"])
        self.filter.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.filter)
        rv = QPushButton("Re-validate")
        rv.clicked.connect(self.revalidate_requested.emit)
        fx = QPushButton("Auto-Fix Issues")
        fx.setObjectName("Primary")
        fx.clicked.connect(self.autofix_requested.emit)
        top.addWidget(rv)
        top.addWidget(fx)
        lay.addLayout(top)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Severity", "Difficulty", "Category", "Time", "Beat", "Object", "Issue", "Recommended correction"])
        hh = self.table.horizontalHeader()
        for i in range(6):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.cellDoubleClicked.connect(self._jump)
        lay.addWidget(self.table, 1)
        lay.addWidget(label("Critical errors block export. Warnings can be acknowledged and exported. Automated validation cannot guarantee "
                            "comfort or safety – always playtest the map in-game.", "Faint", wrap=True))
        self._rows: list[Issue] = []

    def refresh(self) -> None:
        p = self.ctx.project
        self.table.setRowCount(0)
        self._rows = []
        if not p:
            return
        flt = self.filter.currentIndex()
        all_issues = []
        for d, lst in p.validation.items():
            for x in lst:
                all_issues.append(Issue.from_dict(x))
        s = summarize(all_issues)
        parts = []
        for d in sorted(p.validation, key=lambda d: -DIFFICULTY_RANK.get(d, 0)):
            parts.append(f"{DIFFICULTY_LABELS.get(d, d)}: {status_text([Issue.from_dict(x) for x in p.validation[d]])}")
        self.summary.setText(f"{s['critical']} critical · {s['warning']} warnings · {s['suggestion']} suggestions<br>" + "<br>".join(parts))
        for i in all_issues:
            if flt == 1 and i.severity != "critical":
                continue
            if flt == 2 and not (i.severity == "warning" and i.category == "gameplay"):
                continue
            if flt == 3 and i.severity != "suggestion":
                continue
            if flt == 4 and i.category != "timing":
                continue
            if flt == 5 and i.code not in ("parity", "flow_angle", "too_fast", "reach", "handclap", "crossed_double", "crossover_run"):
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            vals = [i.severity.title(), DIFFICULTY_LABELS.get(i.difficulty, i.difficulty), i.category, fmt_time(i.time) if i.time == i.time else "—",
                    f"{i.beat:.3f}" if i.beat >= 0 else "—", i.obj, i.message, i.fix]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c == 0:
                    it.setForeground(QColor(SEV_COL.get(i.severity, theme.TEXT)))
                self.table.setItem(r, c, it)
            self._rows.append(i)

    def _jump(self, row, _col):
        if 0 <= row < len(self._rows):
            i = self._rows[row]
            if i.difficulty:
                self.ctx.current_difficulty = i.difficulty
            self.ctx.navigate.emit(4)
            self.ctx.jump_to_beat.emit(max(0.0, i.beat))


class ExportPage(QWidget):
    export_requested = Signal(str, bool, str)  # out_dir, zip, info version

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(page_header("Export", "Writes Info.dat (v2) + difficulty files (v3.3.0) + song.ogg + cover – opens directly in ChroMapper."))
        row = QHBoxLayout()
        oc, ol = card("Output")
        f = QFormLayout()
        self.out = QComboBox()
        self.out.setEditable(True)
        self.out.setMinimumWidth(360)
        br = QPushButton("Browse…")
        br.clicked.connect(self._browse)
        det = QPushButton("Detect CustomWIPLevels")
        det.clicked.connect(self._detect)
        h = QHBoxLayout()
        h.addWidget(self.out, 1)
        h.addWidget(br)
        h.addWidget(det)
        f.addRow("Export to", h)
        self.fmt = QComboBox()
        self.fmt.addItem("Info.dat v2.0.0 + beatmap v3.3.0 (recommended)", "2.0.0")
        self.fmt.addItem("Info.dat v2.1.0 + beatmap v3.3.0", "2.1.0")
        f.addRow("Map format", self.fmt)
        self.zip = QCheckBox("Also create a ZIP (saved in the project's exports folder)")
        f.addRow("", self.zip)
        self.cm = QLineEdit()
        cmb = QPushButton("Browse…")
        cmb.clicked.connect(self._browse_cm)
        h2 = QHBoxLayout()
        h2.addWidget(self.cm, 1)
        h2.addWidget(cmb)
        f.addRow("ChroMapper.exe", h2)
        ol.addLayout(f)
        self.det_lbl = label("", "Faint", wrap=True)
        ol.addWidget(self.det_lbl)
        row.addWidget(oc, 3)
        sc, sl = card("Export summary")
        self.summary = label("—", wrap=True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.summary)
        sl.addStretch(1)
        row.addWidget(sc, 2)
        lay.addLayout(row)
        br2 = QHBoxLayout()
        ex = QPushButton("Export Beatmap")
        ex.setObjectName("Hero")
        ex.clicked.connect(self._export)
        of = QPushButton("Open output folder")
        of.clicked.connect(self._open_folder)
        cmo = QPushButton("Open in ChroMapper")
        cmo.clicked.connect(self.open_chromapper)
        br2.addWidget(ex)
        br2.addWidget(of)
        br2.addWidget(cmo)
        br2.addStretch(1)
        lay.addLayout(br2)
        rc, rl = card("Result")
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setMinimumHeight(180)
        rl.addWidget(self.result)
        lay.addWidget(rc)
        lay.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))

    def refresh(self) -> None:
        p, prefs = self.ctx.project, self.ctx.prefs
        cur = self.out.currentText()
        self.out.clear()
        items = []
        for x in ([p.export.get("out_dir")] if p else []) + [prefs.export_dir] + [str(d) for d in chromapper.detect_wip_dirs()]:
            if x and x not in items:
                items.append(x)
        self.out.addItems(items)
        if cur:
            self.out.setCurrentText(cur)
        self.cm.setText(prefs.chromapper_exe)
        iv = (p.export.get("info_version") if p else None) or prefs.info_version
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(iv)))
        if not p:
            self.summary.setText("No project loaded.")
            return
        from ..export.exporter import map_folder_name

        name = map_folder_name(p.meta)
        diffs = sorted(p.difficulties, key=lambda d: DIFFICULTY_RANK[d])
        files = ["Info.dat", "song.ogg", "cover.png/jpg"] + [p.difficulties[d].filename for d in diffs]
        all_issues = [Issue.from_dict(x) for lst in p.validation.values() for x in lst]
        s = summarize(all_issues)
        status = "Blocked by critical errors" if s["critical"] else ("Ready" if p.difficulties else "Nothing generated yet")
        self.summary.setText("<br>".join([
            f"<b>{name}/</b>", *[f"&nbsp;&nbsp;{f}" for f in files], "",
            f"BPM: {p.timing.bpm:g}{' (+ tempo changes)' if p.timing and p.timing.is_variable else ''}" if p.timing else "BPM: —",
            f"Audio offset baked into song.ogg: {p.timing.audio_shift * 1000:+.1f} ms" if p.timing else "",
            f"Difficulties: {', '.join(DIFFICULTY_LABELS[d] for d in diffs) or '—'}",
            f"Validation: {s['critical']} critical, {s['warning']} warnings",
            f"Status: <b>{status}</b>",
            "Last export: " + (p.export.get("last_folder") or "never"),
        ]))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose export folder", self.out.currentText())
        if d:
            self.out.setCurrentText(d)

    def _browse_cm(self):
        f, _ = QFileDialog.getOpenFileName(self, "ChroMapper executable", self.cm.text(), "Executables (*.exe);;All files (*)")
        if f:
            self.cm.setText(f)
            self.ctx.prefs.chromapper_exe = f
            self.ctx.save_prefs()

    def _detect(self):
        wips = chromapper.detect_wip_dirs()
        exe = chromapper.detect_chromapper_exe()
        if wips:
            self.out.setCurrentText(str(wips[0]))
        if exe:
            self.cm.setText(str(exe))
        self.det_lbl.setText(("Found: " + ", ".join(str(w) for w in wips)) if wips else
                             "No Beat Saber install detected. Choose your Beat Saber_Data/CustomWIPLevels folder (or any folder) manually.")

    def _export(self):
        out = self.out.currentText().strip()
        if not out:
            self.ctx.status.emit("Choose an export folder first.")
            return
        if self.ctx.project:
            self.ctx.project.export["info_version"] = self.fmt.currentData()
        self.export_requested.emit(out, self.zip.isChecked(), self.fmt.currentData())

    def show_result(self, text: str) -> None:
        self.result.setPlainText(text)
        self.refresh()

    def _open_folder(self):
        p = self.ctx.project
        folder = (p.export.get("last_folder") if p else "") or self.out.currentText()
        if folder and Path(folder).exists():
            chromapper.open_folder(folder)
        else:
            self.ctx.status.emit("Nothing exported yet.")

    def open_chromapper(self):
        exe = self.cm.text().strip() or self.ctx.prefs.chromapper_exe
        msg = chromapper.OPEN_INSTRUCTIONS
        if exe and Path(exe).is_file():
            try:
                chromapper.launch_chromapper(exe)
                self.result.appendPlainText("\nChroMapper launched.\n" + msg)
            except Exception as exc:
                self.result.appendPlainText(f"\nCould not launch ChroMapper: {exc}\n" + msg)
        else:
            self.result.appendPlainText("\nChroMapper executable not configured – set it above or in Settings.\n" + msg)
            self._open_folder()
