"""Pages 01 Dashboard and 02 Audio & Song Information."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from ..audio.importer import SUPPORTED_EXTENSIONS
from .context import AppContext
from .widgets import DropZone, WaveformView, card, label, waveform_envelope

AUDIO_FILTER = "Audio (" + " ".join(f"*{e}" for e in sorted(SUPPORTED_EXTENSIONS)) + ")"


def page_header(title: str, sub: str) -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 6)
    v.addWidget(label(title, "PageTitle"))
    v.addWidget(label(sub, "PageSub", wrap=True))
    return w


def scroll_page(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QScrollArea.Shape.NoFrame)
    inner.setObjectName("Page")
    sa.setWidget(inner)
    return sa


def fmt_time(s: float) -> str:
    s = max(0.0, float(s))
    return f"{int(s // 60)}:{s % 60:06.3f}"


class DashboardPage(QWidget):
    quick_requested = Signal(str)
    new_requested = Signal(str)
    open_requested = Signal(str)
    import_map_requested = Signal(str)
    settings_requested = Signal()

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(14)
        lay.addWidget(page_header("Dashboard", "Drop a song to Quick Generate an Expert Dance / Flow map, or start a project and review each step."))
        qc, ql = card()
        title = label("Quick Generate", "Big")
        ql.addWidget(title)
        ql.addWidget(label("Import → convert → detect BPM & offset → analyse structure → generate notes, walls, arcs, chains and lighting → "
                           "validate & repair → ready to export. Stops for a timing review if confidence is low.", "Dim", wrap=True))
        self.drop = DropZone("Drop an audio file here (MP3, WAV, M4A, FLAC, OGG, AAC)")
        self.drop.files_dropped.connect(lambda ps: self.quick_requested.emit(ps[0]))
        ql.addWidget(self.drop)
        row = QHBoxLayout()
        qb = QPushButton("Choose audio and Quick Generate…")
        qb.setObjectName("Hero")
        qb.clicked.connect(self._pick_quick)
        row.addWidget(qb)
        row.addStretch(1)
        ql.addLayout(row)
        lay.addWidget(qc)

        grid = QGridLayout()
        grid.setSpacing(14)
        ac, al = card("Projects")
        for text, slot in (("New project from audio…", self._pick_new), ("Open project…", self._pick_open),
                           ("Import existing beatmap folder…", self._pick_import), ("Application settings…", self.settings_requested.emit)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            al.addWidget(b)
        al.addStretch(1)
        grid.addWidget(ac, 0, 0)
        rc, rl = card("Recent projects")
        self.recent = QListWidget()
        self.recent.itemDoubleClicked.connect(lambda it: self.open_requested.emit(it.data(Qt.ItemDataRole.UserRole)))
        rl.addWidget(self.recent)
        grid.addWidget(rc, 0, 1)
        grid.setColumnStretch(1, 2)
        lay.addLayout(grid)
        self.defaults = label("", "Faint", wrap=True)
        lay.addWidget(self.defaults)
        lay.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))
        self.refresh()

    def refresh(self) -> None:
        self.recent.clear()
        for p in self.ctx.prefs.recent_projects:
            it = QListWidgetItem(f"{Path(p).stem}    —    {Path(p).parent}")
            it.setData(Qt.ItemDataRole.UserRole, p)
            if not Path(p).is_file():
                it.setText(it.text() + "  (missing)")
            self.recent.addItem(it)
        m = self.ctx.prefs.mapping
        self.defaults.setText(
            f"Defaults: {m['difficulty']} · {m['style']} · density {m['density']}/5 · walls {m['walls']} · arcs {m['arcs']} · "
            f"chains {m['chains']} · lighting {m['lighting']} · parity & flow validation on · all processing local")

    def _pick_quick(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose audio", "", AUDIO_FILTER)
        if p:
            self.quick_requested.emit(p)

    def _pick_new(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose audio for new project", "", AUDIO_FILTER)
        if p:
            self.new_requested.emit(p)

    def _pick_open(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open project", self.ctx.prefs.projects_dir, "BeatMap Studio project (*.bmsproj)")
        if p:
            self.open_requested.emit(p)

    def _pick_import(self):
        p = QFileDialog.getExistingDirectory(self, "Choose a map folder (containing Info.dat)", self.ctx.prefs.export_dir)
        if p:
            self.import_map_requested.emit(p)


class TransportBar(QWidget):
    """Play / pause / stop / seek / volume / speed / loop controls bound to the shared player."""

    def __init__(self, ctx: AppContext, loop_provider=None):
        super().__init__()
        self.ctx = ctx
        self.loop_provider = loop_provider
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.play = QPushButton("▶ Play")
        self.play.clicked.connect(ctx.player.toggle)
        stop = QPushButton("■ Stop")
        stop.clicked.connect(ctx.player.stop)
        self.pos = QLabel("0:00.000")
        self.pos.setMinimumWidth(80)
        vol = QSlider(Qt.Orientation.Horizontal)
        vol.setRange(0, 100)
        vol.setValue(80)
        vol.setMaximumWidth(110)
        vol.valueChanged.connect(lambda v: ctx.player.set_volume(v / 100))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 2.0)
        self.speed.setSingleStep(0.25)
        self.speed.setValue(1.0)
        self.speed.setSuffix("×")
        self.speed.valueChanged.connect(ctx.player.set_rate)
        self.loop = QCheckBox("Loop selection")
        self.loop.toggled.connect(self._loop)
        for w in (self.play, stop, self.pos, QLabel("Vol"), vol, QLabel("Speed"), self.speed, self.loop):
            h.addWidget(w)
        h.addStretch(1)
        ctx.player.state_changed.connect(lambda p: self.play.setText("❚❚ Pause" if p else "▶ Play"))
        ctx.player.position_changed.connect(lambda t: self.pos.setText(fmt_time(t)))

    def _loop(self, on: bool) -> None:
        if on and self.loop_provider:
            a, b = self.loop_provider()
            self.ctx.player.set_loop(a, b)
        else:
            self.ctx.player.set_loop(None)


class AudioPage(QWidget):
    replace_audio = Signal(str)
    prepare_audio = Signal()

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(page_header("Audio & Song Information", "Your original file is never modified; all work happens on a working copy."))
        self.drop = DropZone("Drop an audio file to start a new project (or replace this project's audio)")
        self.drop.setMinimumHeight(70)
        self.drop.files_dropped.connect(lambda ps: self.replace_audio.emit(ps[0]))
        lay.addWidget(self.drop)

        top = QHBoxLayout()
        mc, ml = card("Song metadata")
        form = QFormLayout()
        self.f_name, self.f_sub, self.f_artist, self.f_mapper = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        self.f_prev = QDoubleSpinBox()
        self.f_prev.setRange(0, 3600)
        self.f_prev.setSuffix(" s")
        self.f_prev.setDecimals(2)
        self.f_prevd = QDoubleSpinBox()
        self.f_prevd.setRange(1, 60)
        self.f_prevd.setSuffix(" s")
        for lbl, w in (("Song name", self.f_name), ("Song sub-name", self.f_sub), ("Artist", self.f_artist), ("Mapper", self.f_mapper),
                       ("Preview start (original audio)", self.f_prev), ("Preview duration", self.f_prevd)):
            form.addRow(lbl, w)
        for w in (self.f_name, self.f_sub, self.f_artist, self.f_mapper):
            w.editingFinished.connect(self._save_meta)
        self.f_prev.valueChanged.connect(self._save_meta)
        self.f_prevd.valueChanged.connect(self._save_meta)
        ml.addLayout(form)
        pb = QPushButton("Play preview segment")
        pb.clicked.connect(self._play_preview)
        ml.addWidget(pb)
        top.addWidget(mc, 3)
        cc, cl = card("Cover artwork")
        self.cover = QLabel("No artwork")
        self.cover.setFixedSize(200, 200)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setStyleSheet("border:1px solid #2c323b; border-radius:6px;")
        cl.addWidget(self.cover, alignment=Qt.AlignmentFlag.AlignHCenter)
        cb = QPushButton("Choose image…")
        cb.clicked.connect(self._choose_cover)
        cl.addWidget(cb)
        cl.addWidget(label("If none is set, an original abstract cover is generated at export.", "Faint", wrap=True))
        top.addWidget(cc, 2)
        ic, il = card("Audio file")
        self.info = label("—", wrap=True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        il.addWidget(self.info)
        il.addStretch(1)
        top.addWidget(ic, 3)
        lay.addLayout(top)

        wc, wl = card("Waveform (original audio timeline)")
        self.wave = WaveformView()
        self.wave.seek_requested.connect(lambda t: self.ctx.player.seek_map(t))
        wl.addWidget(self.wave)
        self.transport = TransportBar(ctx, self._loop_range)
        wl.addWidget(self.transport)
        lay.addWidget(wc)

        conv_row = QHBoxLayout()
        oc, ol = card("Audio conversion (replaces Audacity)")
        self.o_norm = QCheckBox("Loudness normalisation (−14 LUFS) – off by default")
        self.o_trim = QSpinBox()
        self.o_trim.setRange(0, 64)
        self.o_trim.setSuffix(" beats")
        self.o_q = QSpinBox()
        self.o_q.setRange(3, 10)
        f2 = QFormLayout()
        f2.addRow("", self.o_norm)
        f2.addRow("Trim leading silence (whole beats)", self.o_trim)
        f2.addRow("OGG Vorbis quality", self.o_q)
        ol.addLayout(f2)
        ol.addWidget(label("Timing note: leading silence is only trimmed in whole beats and every change is reflected in the beat grid. "
                           "The exported song.ogg is aligned so beat 0 = 0 s, and Info.dat's offset stays 0 (never applied twice).", "Faint", wrap=True))
        self.o_norm.toggled.connect(self._save_opts)
        self.o_trim.valueChanged.connect(self._save_opts)
        self.o_q.valueChanged.connect(self._save_opts)
        b = QPushButton("Prepare song.ogg now")
        b.setObjectName("Primary")
        b.clicked.connect(self.prepare_audio.emit)
        ol.addWidget(b)
        conv_row.addWidget(oc, 1)
        sc, sl = card("Conversion summary")
        self.summary = label("Not prepared yet.", wrap=True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.summary)
        sl.addStretch(1)
        conv_row.addWidget(sc, 1)
        lay.addLayout(conv_row)
        lay.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))
        ctx.player.position_changed.connect(self._pos)
        self._loading = False

    def _loop_range(self):
        x0, x1 = self.wave.getPlotItem().getViewBox().viewRange()[0]
        return max(0, x0), x1

    def _pos(self, t: float) -> None:
        if self.isVisible():
            self.wave.set_cursor(t)

    def activate(self) -> None:
        p = self.ctx.project
        if p and p.working_audio.is_file():
            self.ctx.player.load(p.working_audio, 0.0)

    def refresh(self) -> None:
        p = self.ctx.project
        self._loading = True
        if not p:
            self.info.setText("No project loaded.")
            self._loading = False
            return
        m = p.meta
        self.f_name.setText(m.get("song_name", ""))
        self.f_sub.setText(m.get("song_sub_name", ""))
        self.f_artist.setText(m.get("artist", ""))
        self.f_mapper.setText(m.get("mapper", "") or self.ctx.prefs.mapper_name)
        self.f_prev.setValue(float(m.get("preview_start", 0)))
        self.f_prevd.setValue(float(m.get("preview_duration", 10)))
        cp = p.cover_path
        if cp:
            pm = QPixmap(str(cp))
            self.cover.setPixmap(pm.scaled(200, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.cover.setPixmap(QPixmap())
            self.cover.setText("No artwork")
        ai, q = p.audio_info, p.quality
        lines = [
            f"<b>{Path(p.original_audio).name}</b>",
            f"Format: {ai.get('format', '?')} / {ai.get('codec', '?')}",
            f"Duration: {fmt_time(ai.get('duration', 0))}",
            f"Sample rate: {ai.get('sample_rate', 0)} Hz · Channels: {ai.get('channels', 0)}",
            f"Bitrate: {int(ai.get('bitrate', 0)) // 1000} kbps" if ai.get("bitrate") else "Bitrate: n/a",
            f"Album: {ai.get('album', '') or '—'}",
        ]
        if q:
            lines.append(f"Peak: {q.get('peak', 0):.3f} · Clipping: {'DETECTED' if q.get('clipping_detected') else 'none detected'}")
            lines.append(f"Leading silence: {q.get('leading_silence', 0):.3f} s · Trailing silence: {q.get('trailing_silence', 0):.3f} s")
            if q.get("leading_silence", 0) > 3 or q.get("trailing_silence", 0) > 5:
                lines.append("<span style='color:#f0b429'>Excessive silence detected – consider trimming leading beats.</span>")
        self.info.setText("<br>".join(lines))
        o = p.audio_options
        self.o_norm.setChecked(bool(o.get("normalize", False)))
        self.o_trim.setValue(int(o.get("trim_leading_beats", 0)))
        self.o_q.setValue(int(o.get("quality", 7)))
        c = p.conversion
        if c:
            self.summary.setText("<br>".join([
                f"Original format: {c.get('original_format', '')}", f"Export format: {c.get('export_format', '')} (song.ogg)",
                f"Original duration: {fmt_time(c.get('original_duration', 0))}", f"Export duration: {fmt_time(c.get('export_duration', 0))}",
                f"Sample rate: {c.get('sample_rate', 0)} Hz · Channels: {c.get('channels', 0)}",
                f"Final audio synchronisation offset: {c.get('sync_offset', 0) * 1000:+.1f} ms (baked into song.ogg; Info.dat offset = 0)",
                "Adjustments:<br>• " + "<br>• ".join(c.get("adjustments", [])),
            ]))
        else:
            shift = p.timing.audio_shift if p.timing else 0.0
            self.summary.setText(f"Not prepared yet. Planned synchronisation offset: {shift * 1000:+.1f} ms." if p.timing else "Not prepared yet.")
        if p.working_audio.is_file():
            try:
                t, mn, mx = waveform_envelope(p.working_audio)
                self.wave.set_audio(t, mn, mx)
            except Exception:
                pass
        self._loading = False

    def _save_meta(self) -> None:
        p = self.ctx.project
        if not p or self._loading:
            return
        p.meta.update({"song_name": self.f_name.text().strip(), "song_sub_name": self.f_sub.text().strip(),
                       "artist": self.f_artist.text().strip(), "mapper": self.f_mapper.text().strip(),
                       "preview_start": self.f_prev.value(), "preview_duration": self.f_prevd.value()})
        self.ctx.mark_dirty()
        self.ctx.meta_changed.emit()

    def _save_opts(self) -> None:
        p = self.ctx.project
        if not p or self._loading:
            return
        old_trim = int(p.audio_options.get("trim_leading_beats", 0))
        p.audio_options.update({"normalize": self.o_norm.isChecked(), "trim_leading_beats": self.o_trim.value(), "quality": self.o_q.value()})
        p.conversion = {}
        if old_trim != self.o_trim.value() and p.analysis is not None:
            before = self.ctx.snapshot()
            p.timing = p.analysis.timing_model(trim_leading_beats=self.o_trim.value())
            p.timing_approved = False
            self.ctx.push_change("Change leading trim", before)
            self.ctx.timing_changed.emit()
        self.ctx.mark_dirty()

    def _choose_cover(self) -> None:
        p = self.ctx.project
        if not p:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose cover image", "", "Images (*.png *.jpg *.jpeg)")
        if f:
            import shutil

            dst = p.folder / ("cover" + Path(f).suffix.lower().replace(".jpeg", ".jpg"))
            for old in (p.folder / "cover.png", p.folder / "cover.jpg"):
                if old.exists() and old != dst:
                    old.unlink()
            shutil.copyfile(f, dst)
            p.meta["cover"] = dst.name
            self.ctx.mark_dirty()
            self.refresh()

    def _play_preview(self) -> None:
        p = self.ctx.project
        if not p:
            return
        self.ctx.player.load(p.working_audio, 0.0)
        a = self.f_prev.value()
        self.ctx.player.set_loop(a, a + self.f_prevd.value())
        self.ctx.player.seek_map(a)
        self.ctx.player.play()
