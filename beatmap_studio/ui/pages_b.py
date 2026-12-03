"""Pages 03 Beat Analysis (timing editor) and 04 Mapping Configuration."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..audio.metronome import render_preview
from ..audio.structure import LABELS
from ..core.models import DIFFICULTIES, DIFFICULTY_LABELS, Section
from ..core.timing import SUBDIVISIONS, TimingModel
from ..mapping.config import (
    DENSITY_LABELS, FX_LEVELS, LIGHT_PRESETS, STYLES, WALL_LEVELS, MappingSettings, auto_njs, jump_distance,
)
from ..mapping.lighting import PHOTOSENSITIVE_PRESETS
from .context import AppContext
from .pages_a import TransportBar, fmt_time, page_header, scroll_page
from .widgets import WaveformView, card, label, waveform_envelope


class BeatPage(QWidget):
    reanalyse_requested = Signal(object)  # bpm hint or None

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self._taps: list[float] = []
        self._loading = False
        self.preview_mode = "none"
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(page_header("Beat Analysis", "Verify tempo and beat alignment with the metronome before generating. Times shown are in the exported song timeline (beat 0 = 0 s)."))

        top = QHBoxLayout()
        sc, sl = card("Detected tempo")
        self.bpm_big = label("— BPM", "Big")
        sl.addWidget(self.bpm_big)
        self.conf = label("", wrap=True)
        sl.addWidget(self.conf)
        self.warn = label("", "Warn", wrap=True)
        sl.addWidget(self.warn)
        sl.addStretch(1)
        top.addWidget(sc, 2)

        ec, el = card("Timing controls")
        g = QGridLayout()
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(10, 1000)
        self.bpm.setDecimals(3)
        self.bpm.setKeyboardTracking(False)
        self.bpm.valueChanged.connect(self._bpm_edited)
        g.addWidget(QLabel("BPM"), 0, 0)
        g.addWidget(self.bpm, 0, 1)
        half = QPushButton("÷2")
        dbl = QPushButton("×2")
        half.clicked.connect(lambda: self.bpm.setValue(self.bpm.value() / 2))
        dbl.clicked.connect(lambda: self.bpm.setValue(self.bpm.value() * 2))
        g.addWidget(half, 0, 2)
        g.addWidget(dbl, 0, 3)
        self.first = QDoubleSpinBox()
        self.first.setRange(-10000, 600000)
        self.first.setDecimals(1)
        self.first.setSuffix(" ms")
        self.first.setKeyboardTracking(False)
        self.first.valueChanged.connect(self._first_edited)
        g.addWidget(QLabel("First beat (original audio)"), 1, 0)
        g.addWidget(self.first, 1, 1)
        nud = QHBoxLayout()
        for d in (-10, -1, 1, 10):
            b = QPushButton(f"{d:+d} ms")
            b.clicked.connect(lambda _=False, d=d: self.first.setValue(self.first.value() + d))
            nud.addWidget(b)
        g.addLayout(nud, 1, 2, 1, 2)
        self.bar_phase = QSpinBox()
        self.bar_phase.setRange(0, 15)
        self.bar_phase.valueChanged.connect(self._phase_edited)
        g.addWidget(QLabel("Downbeat on beat"), 2, 0)
        g.addWidget(self.bar_phase, 2, 1)
        self.shift_lbl = label("", "Faint")
        g.addWidget(self.shift_lbl, 2, 2, 1, 2)
        el.addLayout(g)
        tap_row = QHBoxLayout()
        self.tap = QPushButton("Tap tempo")
        self.tap.clicked.connect(self._tap)
        self.tap_lbl = QLabel("tap along…")
        use_tap = QPushButton("Use tapped BPM")
        use_tap.clicked.connect(self._use_tap)
        re = QPushButton("Re-analyse")
        re.clicked.connect(lambda: self.reanalyse_requested.emit(None))
        reh = QPushButton("Re-analyse using this BPM")
        reh.clicked.connect(lambda: self.reanalyse_requested.emit(self.bpm.value()))
        for w in (self.tap, self.tap_lbl, use_tap, re, reh):
            tap_row.addWidget(w)
        el.addLayout(tap_row)
        top.addWidget(ec, 4)

        cc, cl = card("Alternative tempos")
        self.cands = QListWidget()
        self.cands.itemDoubleClicked.connect(lambda it: self.bpm.setValue(it.data(Qt.ItemDataRole.UserRole)))
        cl.addWidget(self.cands)
        cl.addWidget(label("Double-click to use. Half/double time are offered, never chosen just because they hit more onsets.", "Faint", wrap=True))
        top.addWidget(cc, 2)
        lay.addLayout(top)

        wc, wl = card("Beat grid")
        ctl = QHBoxLayout()
        self.sub = QComboBox()
        self.sub.addItems(list(SUBDIVISIONS))
        self.sub.currentTextChanged.connect(lambda _: self._grid())
        self.mode = QComboBox()
        self.mode.addItems(["Audio only", "Audio + metronome", "Audio + onset clicks"])
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.show_onsets = QCheckBox("Show detected onsets")
        self.show_onsets.setChecked(True)
        self.show_onsets.toggled.connect(lambda _: self._onsets())
        ctl.addWidget(QLabel("Grid"))
        ctl.addWidget(self.sub)
        ctl.addWidget(QLabel("Preview"))
        ctl.addWidget(self.mode)
        ctl.addWidget(self.show_onsets)
        for name, frac in (("Check start", 0.0), ("Check middle", 0.5), ("Check end", 1.0)):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, f=frac: self._check(f))
            ctl.addWidget(b)
        ctl.addStretch(1)
        wl.addLayout(ctl)
        wl.addWidget(label("Subdivision 1/N = one beat split into N parts (ChroMapper precision). 1 beat = quarter note; 1/3 and 1/6 are triplets. "
                           "Blue = beats, red = downbeats, amber dots = detected onsets, green triangles = BPM changes.", "Faint", wrap=True))
        self.wave = WaveformView()
        self.wave.setMinimumHeight(260)
        self.wave.seek_requested.connect(lambda t: self.ctx.player.seek_map(t))
        wl.addWidget(self.wave)
        self.transport = TransportBar(ctx, self._loop_range)
        wl.addWidget(self.transport)
        lay.addWidget(wc)

        bottom = QHBoxLayout()
        bc, bl = card("BPM changes (tempo map)")
        self.bpm_table = QTableWidget(0, 2)
        self.bpm_table.setHorizontalHeaderLabels(["Beat", "BPM"])
        self.bpm_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.bpm_table.itemChanged.connect(self._bpm_table_edited)
        bl.addWidget(self.bpm_table)
        br = QHBoxLayout()
        addb = QPushButton("Add at cursor")
        addb.clicked.connect(self._add_bpm_change)
        rmb = QPushButton("Remove selected")
        rmb.clicked.connect(self._remove_bpm_change)
        br.addWidget(addb)
        br.addWidget(rmb)
        bl.addLayout(br)
        bottom.addWidget(bc, 2)

        secc, secl = card("Song sections")
        self.sec_table = QTableWidget(0, 5)
        self.sec_table.setHorizontalHeaderLabels(["Label", "Start beat", "End beat", "Energy", "Locked"])
        self.sec_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.sec_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.sec_table.itemChanged.connect(self._sec_edited)
        secl.addWidget(self.sec_table)
        sr = QHBoxLayout()
        for text, fn in (("Split at cursor", self._split_section), ("Merge with next", self._merge_section), ("Re-detect sections", self._redetect)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            sr.addWidget(b)
        secl.addLayout(sr)
        secl.addWidget(label("Labels are estimates from energy, repetition and position – rename or adjust freely.", "Faint", wrap=True))
        bottom.addWidget(secc, 3)
        lay.addLayout(bottom)

        ac, al = card()
        ar = QHBoxLayout()
        self.approve_lbl = label("Beat grid not approved yet.", "Warn")
        ar.addWidget(self.approve_lbl, 1)
        self.approve = QPushButton("Approve Beat Grid")
        self.approve.setObjectName("Primary")
        self.approve.clicked.connect(self._approve)
        ar.addWidget(self.approve)
        al.addLayout(ar)
        lay.addWidget(ac)
        lay.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))
        ctx.player.position_changed.connect(self._pos)

    # -------------------------------------------------------------- state
    def _pos(self, t):
        if self.isVisible():
            self.wave.set_cursor(t)
            if self.ctx.player.playing:
                self.wave.follow(t)

    def _loop_range(self):
        x0, x1 = self.wave.getPlotItem().getViewBox().viewRange()[0]
        return max(0, x0), x1

    def activate(self) -> None:
        self._load_audio_for_mode()

    def refresh(self) -> None:
        p = self.ctx.project
        self._loading = True
        try:
            if not p or not p.analysis or not p.timing:
                self.bpm_big.setText("— BPM")
                self.conf.setText("Import audio to analyse." if not p else "Analysis pending.")
                return
            res, tm = p.analysis, p.timing
            self.bpm_big.setText(f"{tm.bpm:g} BPM" + ("  (variable)" if tm.is_variable else ""))
            self.conf.setText(f"Confidence: <b>{res.confidence:.2f}</b> – {res.confidence_label}<br>"
                              f"Stability: {res.stability:.2f} · grid drift vs onsets: {res.drift_ms:.0f} ms<br>"
                              f"First reliable beat: {res.first_beat_time * 1000:.1f} ms · first sound: {res.first_sound_time * 1000:.1f} ms")
            self.warn.setText("<br>".join(res.warnings))
            self.bpm.setValue(tm.bpm)
            anchor = float(tm.beat_to_source_time(max(0.0, math.ceil(tm.source_time_to_beat(res.first_sound_time) - 1e-6))))
            self.first.setValue(anchor * 1000)
            self.bar_phase.setValue(int(tm.downbeat_beat) % tm.beats_per_bar)
            self.shift_lbl.setText(f"song.ogg offset: {tm.audio_shift * 1000:+.1f} ms (silence added {'before' if tm.audio_shift >= 0 else 'trimmed'})")
            self.cands.clear()
            for c in res.candidates:
                it = QListWidgetItem(f"{c.bpm:g} BPM   ({c.relation}, score {c.score:.2f})")
                it.setData(Qt.ItemDataRole.UserRole, float(c.bpm))
                self.cands.addItem(it)
            self.bpm_table.blockSignals(True)
            self.bpm_table.setRowCount(0)
            for b, m in tm.bpm_changes:
                r = self.bpm_table.rowCount()
                self.bpm_table.insertRow(r)
                self.bpm_table.setItem(r, 0, QTableWidgetItem(f"{b:g}"))
                self.bpm_table.setItem(r, 1, QTableWidgetItem(f"{m:g}"))
            self.bpm_table.blockSignals(False)
            self._sections_table()
            self._approval_label()
            if p.working_audio.is_file():
                t, mn, mx = waveform_envelope(p.working_audio, shift=tm.audio_shift)
                self.wave.set_audio(t, mn, mx)
            self._grid()
            self._onsets()
            self.wave.set_sections(p.sections, tm)
        finally:
            self._loading = False

    def _approval_label(self):
        p = self.ctx.project
        if p and p.timing_approved:
            self.approve_lbl.setText("✓ Beat grid approved.")
            self.approve_lbl.setObjectName("Ok")
        else:
            self.approve_lbl.setText("Beat grid not approved yet – listen with the metronome at the start, middle and end.")
            self.approve_lbl.setObjectName("Warn")
        self.approve_lbl.style().unpolish(self.approve_lbl)
        self.approve_lbl.style().polish(self.approve_lbl)

    def _sections_table(self):
        p = self.ctx.project
        self.sec_table.blockSignals(True)
        self.sec_table.setRowCount(0)
        for s in p.sections:
            r = self.sec_table.rowCount()
            self.sec_table.insertRow(r)
            cb = QComboBox()
            cb.setEditable(True)
            cb.addItems(LABELS)
            cb.setCurrentText(s.label)
            cb.currentTextChanged.connect(lambda txt, r=r: self._label_changed(r, txt))
            self.sec_table.setCellWidget(r, 0, cb)
            self.sec_table.setItem(r, 1, QTableWidgetItem(f"{s.start:g}"))
            self.sec_table.setItem(r, 2, QTableWidgetItem(f"{s.end:g}"))
            self.sec_table.setItem(r, 3, QTableWidgetItem(f"{s.energy:.2f}"))
            lk = QTableWidgetItem("")
            lk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            lk.setCheckState(Qt.CheckState.Checked if s.locked else Qt.CheckState.Unchecked)
            self.sec_table.setItem(r, 4, lk)
        self.sec_table.blockSignals(False)

    def _grid(self):
        p = self.ctx.project
        if p and p.timing:
            self.wave.set_timing(p.timing, SUBDIVISIONS[self.sub.currentText()])

    def _onsets(self):
        p = self.ctx.project
        if p and p.analysis and p.timing and self.show_onsets.isChecked():
            ts = [o.t + p.timing.audio_shift for o in p.analysis.onsets]
            self.wave.set_onsets(ts, [o.strength for o in p.analysis.onsets])
        else:
            self.wave.set_onsets([], [])

    # ------------------------------------------------------------ editing
    def _rebuild(self, text: str, bpm: float | None = None, anchor_ms: float | None = None, phase: int | None = None,
                 changes: list | None = None) -> None:
        p = self.ctx.project
        if not p or not p.timing or self._loading:
            return
        before = self.ctx.snapshot()
        tm = p.timing
        trim = int(p.audio_options.get("trim_leading_beats", 0))
        if changes is not None:
            new = TimingModel(bpm_changes=changes, audio_shift=tm.audio_shift, beats_per_bar=tm.beats_per_bar, downbeat_beat=tm.downbeat_beat)
        else:
            anchor = (anchor_ms if anchor_ms is not None else self.first.value()) / 1000.0
            if tm.is_variable and bpm is None:
                # shift the whole tempo map in time
                delta = anchor - float(tm.beat_to_source_time(max(0.0, math.ceil(tm.source_time_to_beat(p.analysis.first_sound_time) - 1e-6))))
                new = TimingModel(bpm_changes=tm.bpm_changes, audio_shift=tm.audio_shift - delta, beats_per_bar=tm.beats_per_bar,
                                  downbeat_beat=tm.downbeat_beat)
            else:
                db_src = float(tm.beat_to_source_time(tm.downbeat_beat))
                new = TimingModel.from_source_grid(anchor, bpm=bpm or tm.bpm, beats_per_bar=tm.beats_per_bar,
                                                   downbeat_source_time=db_src, trim_leading_beats=trim)
        if phase is not None:
            new.downbeat_beat = float(phase % new.beats_per_bar)
        p.timing = new
        p.timing_approved = False
        p.conversion = {}
        from ..pipeline import rebuild_after_timing_change

        rebuild_after_timing_change(p)
        self.ctx.push_change(text, before)
        self.ctx.timing_changed.emit()
        self.ctx.sections_changed.emit()
        if p.difficulties:
            self.ctx.status.emit("Timing changed – regenerate the map so notes follow the new grid.")

    def _bpm_edited(self, v):
        if not self._loading:
            self._rebuild("Change BPM", bpm=v)

    def _first_edited(self, v):
        if not self._loading:
            self._rebuild("Move beat grid", anchor_ms=v, bpm=None if (self.ctx.project and self.ctx.project.timing and self.ctx.project.timing.is_variable) else self.bpm.value())

    def _phase_edited(self, v):
        if not self._loading and self.ctx.project and self.ctx.project.timing:
            p = self.ctx.project
            before = self.ctx.snapshot()
            p.timing.downbeat_beat = float(v % p.timing.beats_per_bar)
            p.timing_approved = False
            self.ctx.push_change("Change downbeat", before)
            self.ctx.timing_changed.emit()

    def _bpm_table_edited(self, _item):
        if self._loading:
            return
        rows = []
        try:
            for r in range(self.bpm_table.rowCount()):
                rows.append((float(self.bpm_table.item(r, 0).text()), float(self.bpm_table.item(r, 1).text())))
        except (ValueError, AttributeError):
            QMessageBox.warning(self, "Invalid value", "Beat and BPM must be numbers.")
            self.refresh()
            return
        self._rebuild("Edit tempo map", changes=rows)

    def _add_bpm_change(self):
        p = self.ctx.project
        if not p or not p.timing:
            return
        b = round(p.timing.time_to_beat(self.ctx.player.map_position()))
        ch = list(p.timing.bpm_changes) + [(float(max(1, b)), p.timing.bpm_at_beat(b))]
        self._rebuild("Add BPM change", changes=ch)

    def _remove_bpm_change(self):
        p = self.ctx.project
        r = self.bpm_table.currentRow()
        if not p or not p.timing or r <= 0:
            return
        ch = [c for i, c in enumerate(p.timing.bpm_changes) if i != r]
        self._rebuild("Remove BPM change", changes=ch)

    def _tap(self):
        now = time.perf_counter()
        if self._taps and now - self._taps[-1] > 2.0:
            self._taps = []
        self._taps.append(now)
        self._taps = self._taps[-16:]
        if len(self._taps) >= 4:
            iv = np.diff(self._taps)
            self.tap_lbl.setText(f"{60.0 / np.median(iv):.2f} BPM ({len(self._taps)} taps)")
        else:
            self.tap_lbl.setText(f"{len(self._taps)} taps…")

    def _use_tap(self):
        if len(self._taps) >= 4:
            self.bpm.setValue(round(60.0 / float(np.median(np.diff(self._taps))), 2))

    def _check(self, frac: float):
        p = self.ctx.project
        if not p or not p.analysis:
            return
        dur = p.analysis.duration + p.timing.audio_shift
        a = max(0.0, min(dur - 8, (dur - 8) * frac))
        self.wave.setXRange(a, a + 8, padding=0)
        if self.mode.currentIndex() == 0:
            self.mode.setCurrentIndex(1)
        self._load_audio_for_mode()
        self.ctx.player.set_loop(a, a + 8)
        self.ctx.player.seek_map(a)
        self.ctx.player.play()

    def _mode_changed(self, _i):
        self._load_audio_for_mode()

    def _load_audio_for_mode(self):
        p = self.ctx.project
        if not p or not p.timing or not p.working_audio.is_file():
            return
        pos = self.ctx.player.map_position()
        was = self.ctx.player.playing
        mode = ["none", "metronome", "onsets"][self.mode.currentIndex()]
        if mode == "none":
            self.ctx.player.load(p.working_audio, p.timing.audio_shift)
        else:
            out = p.cache_dir / f"preview_{mode}.wav"
            self.ctx.status.emit("Rendering preview…")
            self.ctx.player.unload()
            render_preview(p.working_audio, out, p.timing, mode=mode,
                           onset_times_source=[o.t for o in p.analysis.onsets] if p.analysis else None,
                           subdivision=SUBDIVISIONS[self.sub.currentText()] if mode == "metronome" else 1)
            self.ctx.player.load(out, 0.0)
            self.ctx.status.emit("Preview ready.")
        self.preview_mode = mode
        self.ctx.player.seek_map(pos)
        if was:
            self.ctx.player.play()

    # ------------------------------------------------------------ sections
    def _label_changed(self, row, txt):
        p = self.ctx.project
        if not p or row >= len(p.sections):
            return
        before = self.ctx.snapshot()
        p.sections[row].label = txt
        self.ctx.push_change("Rename section", before)
        self.wave.set_sections(p.sections, p.timing)
        self.ctx.sections_changed.emit()

    def _sec_edited(self, item):
        p = self.ctx.project
        if not p or self._loading:
            return
        r, c = item.row(), item.column()
        before = self.ctx.snapshot()
        s = p.sections[r]
        try:
            if c == 1:
                s.start = float(item.text())
                if r > 0:
                    p.sections[r - 1].end = s.start
            elif c == 2:
                s.end = float(item.text())
                if r + 1 < len(p.sections):
                    p.sections[r + 1].start = s.end
            elif c == 3:
                s.energy = max(0.0, min(1.0, float(item.text())))
            elif c == 4:
                s.locked = item.checkState() == Qt.CheckState.Checked
        except ValueError:
            pass
        self.ctx.push_change("Edit section", before)
        self._loading = True
        self._sections_table()
        self._loading = False
        self.wave.set_sections(p.sections, p.timing)
        self.ctx.sections_changed.emit()

    def _split_section(self):
        p = self.ctx.project
        if not p or not p.timing:
            return
        b = round(p.timing.time_to_beat(self.ctx.player.map_position()))
        for i, s in enumerate(p.sections):
            if s.start < b < s.end:
                before = self.ctx.snapshot()
                new = Section(start=float(b), end=s.end, label=s.label, energy=s.energy, cluster=s.cluster + 1000)
                s.end = float(b)
                p.sections.insert(i + 1, new)
                self.ctx.push_change("Split section", before)
                self.refresh()
                self.ctx.sections_changed.emit()
                return

    def _merge_section(self):
        p = self.ctx.project
        r = self.sec_table.currentRow()
        if not p or r < 0 or r + 1 >= len(p.sections):
            return
        before = self.ctx.snapshot()
        p.sections[r].end = p.sections[r + 1].end
        del p.sections[r + 1]
        self.ctx.push_change("Merge sections", before)
        self.refresh()
        self.ctx.sections_changed.emit()

    def _redetect(self):
        p = self.ctx.project
        if not p or not p.analysis or not p.timing:
            return
        from ..audio.structure import detect_sections

        before = self.ctx.snapshot()
        p.sections = detect_sections(p.analysis, p.timing)
        self.ctx.push_change("Re-detect sections", before)
        self.refresh()
        self.ctx.sections_changed.emit()

    def _approve(self):
        p = self.ctx.project
        if not p or not p.timing:
            return
        before = self.ctx.snapshot()
        p.timing_approved = True
        self.ctx.push_change("Approve beat grid", before)
        self._approval_label()
        self.ctx.status.emit("Beat grid approved.")


class ConfigPage(QWidget):
    generate_requested = Signal()

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self._loading = False
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(page_header("Mapping Configuration", "Difficulty and density are separate: density changes how many moments become notes; difficulty changes speed, patterns, reach and subdivisions."))
        row = QHBoxLayout()
        dc, dl = card("Difficulties")
        self.diff_checks = {}
        for d in DIFFICULTIES:
            cb = QCheckBox(DIFFICULTY_LABELS[d])
            cb.toggled.connect(self._changed)
            self.diff_checks[d] = cb
            dl.addWidget(cb)
        self.primary = QComboBox()
        for d in DIFFICULTIES:
            self.primary.addItem(DIFFICULTY_LABELS[d], d)
        self.primary.currentIndexChanged.connect(self._changed)
        dl.addWidget(label("Primary difficulty (settings below)", "Faint"))
        dl.addWidget(self.primary)
        dl.addWidget(label("Lower difficulties derive their rhythm from higher ones so choreography stays recognisable.", "Faint", wrap=True))
        dl.addStretch(1)
        row.addWidget(dc, 1)

        sc, sl = card("Style & density")
        f = QFormLayout()
        self.style = QComboBox()
        self.style.addItems(STYLES)
        self.density = QSlider(Qt.Orientation.Horizontal)
        self.density.setRange(1, 5)
        self.density_lbl = QLabel()
        self.complexity = QSlider(Qt.Orientation.Horizontal)
        self.complexity.setRange(1, 5)
        self.complexity_lbl = QLabel()
        self.crossovers = QCheckBox("Allow controlled crossovers (Expert+ / Expert)")
        self.parity = QCheckBox("Parity validation")
        self.flow = QCheckBox("Flow validation")
        self.bombs = QCheckBox("Bombs (not generated in this version)")
        self.bombs.setEnabled(False)
        self.bombs.setToolTip("Bomb generation is not implemented yet; bombs are never placed.")
        f.addRow("Mapping style", self.style)
        dr = QHBoxLayout()
        dr.addWidget(self.density)
        dr.addWidget(self.density_lbl)
        f.addRow("Note density", dr)
        cr = QHBoxLayout()
        cr.addWidget(self.complexity)
        cr.addWidget(self.complexity_lbl)
        f.addRow("Pattern complexity", cr)
        f.addRow("", self.crossovers)
        f.addRow("", self.parity)
        f.addRow("", self.flow)
        f.addRow("", self.bombs)
        sl.addLayout(f)
        for w in (self.style,):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.density, self.complexity):
            w.valueChanged.connect(self._changed)
        for w in (self.crossovers, self.parity, self.flow):
            w.toggled.connect(self._changed)
        row.addWidget(sc, 2)

        fc, fl = card("Walls, arcs, chains & lighting")
        f2 = QFormLayout()
        self.walls, self.arcs, self.chains, self.lighting = QComboBox(), QComboBox(), QComboBox(), QComboBox()
        self.walls.addItems(WALL_LEVELS)
        self.arcs.addItems(FX_LEVELS)
        self.chains.addItems(FX_LEVELS)
        self.lighting.addItems(LIGHT_PRESETS)
        self.reduced = QCheckBox("Reduced flashing (≤ 3 flashes/s)")
        f2.addRow("Wall intensity", self.walls)
        f2.addRow("Arc intensity", self.arcs)
        f2.addRow("Chain intensity", self.chains)
        f2.addRow("Lighting preset", self.lighting)
        f2.addRow("", self.reduced)
        fl.addLayout(f2)
        self.photo = label("", "Warn", wrap=True)
        fl.addWidget(self.photo)
        for w in (self.walls, self.arcs, self.chains, self.lighting):
            w.currentIndexChanged.connect(self._changed)
        self.reduced.toggled.connect(self._changed)
        row.addWidget(fc, 2)
        lay.addLayout(row)

        # Custom style / custom lighting parameters (shown only when "Custom" is selected)
        self.custom_card, cl = card("Custom parameters")
        cg = QGridLayout()
        self.cs = {}
        style_fields = [("nps_mult", "Note rate ×", 0.5, 1.6, 0.05, 1.0), ("diag_mult", "Diagonals ×", 0.2, 2.0, 0.05, 1.0),
                        ("double_mult", "Doubles ×", 0.0, 2.5, 0.05, 1.0), ("wide", "Wide movement", 0.0, 1.0, 0.05, 0.15),
                        ("crossover_rate", "Crossovers", 0.0, 0.1, 0.005, 0.02), ("stream_tolerance", "Stream tolerance", 0.5, 2.0, 0.05, 1.0),
                        ("arc_mult", "Arcs ×", 0.0, 2.0, 0.05, 1.0), ("wall_mult", "Walls ×", 0.0, 2.0, 0.05, 1.0)]
        self.custom_style_lbl = label("Custom style", "Dim")
        cg.addWidget(self.custom_style_lbl, 0, 0, 1, 4)
        for i, (key, text, lo, hi, step, default) in enumerate(style_fields):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(step)
            sp.setDecimals(3)
            sp.setValue(default)
            sp.valueChanged.connect(self._changed)
            self.cs[key] = (sp, default)
            cg.addWidget(QLabel(text), 1 + i // 4, (i % 4) * 2)
            cg.addWidget(sp, 1 + i // 4, (i % 4) * 2 + 1)
        self.custom_light_lbl = label("Custom lighting", "Dim")
        cg.addWidget(self.custom_light_lbl, 3, 0, 1, 4)
        self.cl_accent = QDoubleSpinBox()
        self.cl_accent.setRange(0.0, 1.5)
        self.cl_accent.setSingleStep(0.05)
        self.cl_accent.setValue(0.8)
        self.cl_ambient = QDoubleSpinBox()
        self.cl_ambient.setRange(0.0, 1.0)
        self.cl_ambient.setSingleStep(0.05)
        self.cl_ambient.setValue(0.8)
        self.cl_speed = QSpinBox()
        self.cl_speed.setRange(0, 10)
        self.cl_speed.setValue(4)
        self.cl_flash, self.cl_spin, self.cl_boost = QCheckBox("Flashes"), QCheckBox("Ring spins"), QCheckBox("Colour boost")
        self.cl_flash.setChecked(True)
        self.cl_spin.setChecked(True)
        for w, t, c in ((self.cl_accent, "Accent density", 0), (self.cl_ambient, "Ambient level", 2), (self.cl_speed, "Max laser speed", 4)):
            cg.addWidget(QLabel(t), 4, c)
            cg.addWidget(w, 4, c + 1)
            w.valueChanged.connect(self._changed)
        for i, w in enumerate((self.cl_flash, self.cl_spin, self.cl_boost)):
            cg.addWidget(w, 5, i * 2)
            w.toggled.connect(self._changed)
        cl.addLayout(cg)
        self.custom_card.setVisible(False)
        lay.addWidget(self.custom_card)

        ac, al = card("Advanced")
        g = QGridLayout()
        self.njs_auto = QCheckBox("Automatic NJS / offset")
        self.njs = QDoubleSpinBox()
        self.njs.setRange(5, 30)
        self.njs.setDecimals(1)
        self.off = QDoubleSpinBox()
        self.off.setRange(-4, 4)
        self.off.setDecimals(3)
        self.off.setSingleStep(0.125)
        self.jd = label("", "Faint")
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_000_000_000)
        rnd = QPushButton("Random seed")
        rnd.clicked.connect(lambda: self.seed.setValue(int(np.random.default_rng().integers(1, 1_000_000))))
        self.profile_lbl = label("No personal style profile", "Faint")
        prof = QPushButton("Load My Mapping Style profile…")
        prof.clicked.connect(self._load_profile)
        self.influence = QSlider(Qt.Orientation.Horizontal)
        self.influence.setRange(0, 100)
        self.influence_lbl = QLabel("0%")
        g.addWidget(self.njs_auto, 0, 0)
        g.addWidget(QLabel("NJS"), 0, 1)
        g.addWidget(self.njs, 0, 2)
        g.addWidget(QLabel("Start beat offset"), 0, 3)
        g.addWidget(self.off, 0, 4)
        g.addWidget(self.jd, 0, 5)
        g.addWidget(QLabel("Generation seed"), 1, 0)
        g.addWidget(self.seed, 1, 1, 1, 2)
        g.addWidget(rnd, 1, 3)
        g.addWidget(prof, 2, 0)
        g.addWidget(self.profile_lbl, 2, 1, 1, 2)
        g.addWidget(QLabel("Style influence"), 2, 3)
        g.addWidget(self.influence, 2, 4)
        g.addWidget(self.influence_lbl, 2, 5)
        al.addLayout(g)
        for w in (self.njs, self.off):
            w.valueChanged.connect(self._changed)
        self.seed.valueChanged.connect(self._changed)
        self.njs_auto.toggled.connect(self._changed)
        self.influence.valueChanged.connect(self._changed)
        lay.addWidget(ac)

        br = QHBoxLayout()
        save_def = QPushButton("Save as my defaults")
        save_def.clicked.connect(self._save_defaults)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        gen = QPushButton("Generate Beatmap")
        gen.setObjectName("Hero")
        gen.clicked.connect(self.generate_requested.emit)
        br.addWidget(save_def)
        br.addWidget(reset)
        br.addStretch(1)
        br.addWidget(gen)
        lay.addLayout(br)
        lay.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))

    # ---------------------------------------------------------------
    def settings(self) -> MappingSettings:
        p = self.ctx.project
        base = p.settings if (p and p.settings) else self.ctx.prefs.mapping
        return MappingSettings.from_dict(base)

    def selected_difficulties(self) -> list[str]:
        out = [d for d, cb in self.diff_checks.items() if cb.isChecked()]
        prim = self.primary.currentData()
        if prim not in out:
            out.append(prim)
        return out

    def refresh(self) -> None:
        self._loading = True
        s = self.settings()
        p = self.ctx.project
        diffs = list(p.difficulties) if (p and p.difficulties) else self.ctx.prefs.difficulties
        for d, cb in self.diff_checks.items():
            cb.setChecked(d in diffs or d == s.difficulty)
        self.primary.setCurrentIndex(DIFFICULTIES.index(s.difficulty))
        self.style.setCurrentText(s.style)
        self.density.setValue(int(s.density))
        self.complexity.setValue(int(s.pattern_complexity))
        self.crossovers.setChecked(s.crossovers)
        self.parity.setChecked(s.parity_validation)
        self.flow.setChecked(s.flow_validation)
        self.walls.setCurrentText(s.walls)
        self.arcs.setCurrentText(s.arcs)
        self.chains.setCurrentText(s.chains)
        self.lighting.setCurrentText(s.lighting)
        self.reduced.setChecked(s.reduced_flashing)
        self.njs_auto.setChecked(s.njs is None)
        self.seed.setValue(int(s.seed))
        self.influence.setValue(int(s.style_influence * 100))
        self.profile_lbl.setText(s.style_profile or "No personal style profile")
        self._load_custom(s)
        self._loading = False
        self._labels(s)

    def _labels(self, s: MappingSettings) -> None:
        self.density_lbl.setText(f"{s.density}/5 – {DENSITY_LABELS[int(s.density)]}")
        self.complexity_lbl.setText(f"{s.pattern_complexity}/5")
        self.influence_lbl.setText(f"{int(s.style_influence * 100)}%")
        p = self.ctx.project
        bpm = p.timing.bpm if (p and p.timing) else 120.0
        njs, off = auto_njs(s.difficulty, bpm)
        if s.njs is None:
            self.njs.blockSignals(True)
            self.off.blockSignals(True)
            self.njs.setValue(njs)
            self.off.setValue(off)
            self.njs.blockSignals(False)
            self.off.blockSignals(False)
        self.njs.setEnabled(s.njs is not None)
        self.off.setEnabled(s.njs is not None)
        jd = jump_distance(bpm, self.njs.value(), self.off.value())
        self.jd.setText(f"Jump distance ≈ {jd:.1f} m at {bpm:g} BPM")
        warn = []
        if s.lighting in PHOTOSENSITIVE_PRESETS:
            warn.append("⚠ Photosensitivity warning: this lighting preset uses intense flashing and colour boosts.")
        if not s.reduced_flashing and s.lighting not in ("Off",):
            warn.append("⚠ Reduced flashing is off – lighting may flash more than 3 times per second.")
        self.photo.setText("\n".join(warn))

    def _changed(self, *_):
        if self._loading:
            return
        s = self.settings()
        s.difficulty = self.primary.currentData()
        s.style = self.style.currentText()
        s.density = self.density.value()
        s.pattern_complexity = self.complexity.value()
        s.crossovers = self.crossovers.isChecked()
        s.parity_validation = self.parity.isChecked()
        s.flow_validation = self.flow.isChecked()
        s.walls, s.arcs, s.chains = self.walls.currentText(), self.arcs.currentText(), self.chains.currentText()
        s.lighting = self.lighting.currentText()
        s.reduced_flashing = self.reduced.isChecked()
        if self.njs_auto.isChecked():
            s.njs = s.njs_offset = None
        else:
            s.njs, s.njs_offset = self.njs.value(), self.off.value()
        s.seed = self.seed.value()
        s.style_influence = self.influence.value() / 100.0
        custom = {k: sp.value() for k, (sp, _d) in self.cs.items()} if s.style == "Custom" else {}
        if s.lighting == "Custom":
            custom["lighting"] = {"accent": self.cl_accent.value(), "ambient": self.cl_ambient.value(), "speed_max": self.cl_speed.value(),
                                  "flash": self.cl_flash.isChecked(), "spin": self.cl_spin.isChecked(), "boost": self.cl_boost.isChecked()}
        s.custom = custom
        self._custom_visibility(s)
        if self.ctx.project:
            self.ctx.project.settings = s.to_dict()
            self.ctx.mark_dirty()
        else:
            self.ctx.prefs.mapping = s.to_dict()
        self._labels(s)

    def _custom_visibility(self, s: MappingSettings) -> None:
        cs, cl = s.style == "Custom", s.lighting == "Custom"
        self.custom_card.setVisible(cs or cl)
        for k, (sp, _d) in self.cs.items():
            sp.setEnabled(cs)
        self.custom_style_lbl.setText("Custom style" + ("" if cs else " (select style 'Custom' to edit)"))
        for w in (self.cl_accent, self.cl_ambient, self.cl_speed, self.cl_flash, self.cl_spin, self.cl_boost):
            w.setEnabled(cl)
        self.custom_light_lbl.setText("Custom lighting" + ("" if cl else " (select lighting 'Custom' to edit)"))

    def _load_custom(self, s: MappingSettings) -> None:
        c = s.custom or {}
        for k, (sp, d) in self.cs.items():
            sp.setValue(float(c.get(k, d)))
        lc = c.get("lighting") or {}
        self.cl_accent.setValue(float(lc.get("accent", 0.8)))
        self.cl_ambient.setValue(float(lc.get("ambient", 0.8)))
        self.cl_speed.setValue(int(lc.get("speed_max", 4)))
        self.cl_flash.setChecked(bool(lc.get("flash", True)))
        self.cl_spin.setChecked(bool(lc.get("spin", True)))
        self.cl_boost.setChecked(bool(lc.get("boost", False)))
        self._custom_visibility(s)

    def _save_defaults(self):
        self.ctx.prefs.mapping = self.settings().to_dict()
        self.ctx.prefs.difficulties = self.selected_difficulties()
        self.ctx.save_prefs()
        self.ctx.status.emit("Saved as default mapping settings.")

    def _reset(self):
        if self.ctx.project:
            self.ctx.project.settings = MappingSettings().to_dict()
        self.ctx.prefs.mapping = MappingSettings().to_dict()
        self.refresh()

    def _load_profile(self):
        f, _ = QFileDialog.getOpenFileName(self, "Load style profile", "", "Style profile (*.json)")
        if f:
            s = self.settings()
            s.style_profile = f
            if s.style_influence == 0:
                s.style_influence = 0.5
            if self.ctx.project:
                self.ctx.project.settings = s.to_dict()
            self.refresh()
