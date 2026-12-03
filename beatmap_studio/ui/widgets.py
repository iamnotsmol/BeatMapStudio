"""Reusable widgets: drop zone, waveform / beat grid view, map timeline, grid preview."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..audio.importer import is_supported
from ..audio.structure import SECTION_COLOURS
from ..core.models import DIRECTION_ANGLE, DOT, DifficultyMap, Section
from ..core.timing import TimingModel
from . import theme

pg.setConfigOptions(antialias=True, background=theme.BG_ALT, foreground=theme.TEXT_DIM)


# ---------------------------------------------------------------- helpers
def card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(8)
    if title:
        t = QLabel(title)
        t.setStyleSheet(f"color:{theme.TEXT_DIM}; font-weight:600;")
        lay.addWidget(t)
    return f, lay


def label(text: str, obj: str | None = None, wrap: bool = False) -> QLabel:
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    l.setWordWrap(wrap)
    return l


class DropZone(QFrame):
    files_dropped = Signal(list)

    def __init__(self, text: str, exts_ok=is_supported, folders: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.exts_ok = exts_ok
        self.folders = folders
        lay = QVBoxLayout(self)
        self.lbl = QLabel(text)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:11pt;")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        self.setMinimumHeight(110)

    def _paths(self, e) -> list[str]:
        out = []
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p and ((self.folders and Path(p).is_dir()) or (Path(p).is_file() and self.exts_ok(p))):
                out.append(p)
        return out

    def _hover(self, on: bool) -> None:
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if self._paths(e):
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        paths = self._paths(e)
        if paths:
            self.files_dropped.emit(paths)


# ------------------------------------------------------------ waveform view
class WaveformView(pg.PlotWidget):
    """Waveform (map time) with beat grid, onsets, sections and playback cursor."""

    seek_requested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setMouseEnabled(x=True, y=False)
        self.showGrid(x=False, y=False)
        self.getPlotItem().hideAxis("left")
        self.getPlotItem().setLabel("bottom", "time (s)")
        self.setYRange(-1.15, 1.25, padding=0)
        self.wave = pg.PlotCurveItem(pen=pg.mkPen(QColor(120, 140, 165), width=1), fillLevel=0, brush=QColor(70, 85, 105, 140))
        self.wave2 = pg.PlotCurveItem(pen=pg.mkPen(QColor(120, 140, 165), width=1), fillLevel=0, brush=QColor(70, 85, 105, 140))
        self.addItem(self.wave)
        self.addItem(self.wave2)
        self.beats = pg.PlotCurveItem(pen=pg.mkPen(QColor(47, 140, 255, 110), width=1), connect="pairs")
        self.subs = pg.PlotCurveItem(pen=pg.mkPen(QColor(47, 140, 255, 45), width=1), connect="pairs")
        self.downs = pg.PlotCurveItem(pen=pg.mkPen(QColor(255, 61, 90, 170), width=1.5), connect="pairs")
        self.onsets = pg.ScatterPlotItem(size=4, brush=QColor(240, 180, 41, 170), pen=None)
        self.bpm_marks = pg.ScatterPlotItem(size=10, symbol="t", brush=QColor(62, 207, 142), pen=None)
        for it in (self.subs, self.beats, self.downs, self.onsets, self.bpm_marks):
            self.addItem(it)
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(theme.TEXT, width=1.5))
        self.addItem(self.cursor)
        self.section_items: list = []
        self.tm: TimingModel | None = None
        self.duration = 0.0
        self.subdivision = 1
        self.getPlotItem().getViewBox().sigXRangeChanged.connect(lambda *_: self._draw_grid())
        self.scene().sigMouseClicked.connect(self._clicked)

    def set_audio(self, env_t: np.ndarray, env_min: np.ndarray, env_max: np.ndarray) -> None:
        self.wave.setData(env_t, env_max)
        self.wave2.setData(env_t, env_min)
        self.duration = float(env_t[-1]) if len(env_t) else 0.0
        self.setXRange(0, min(30.0, self.duration or 30.0), padding=0)
        self.setLimits(xMin=-2, xMax=self.duration + 2)

    def set_timing(self, tm: TimingModel | None, subdivision: int = 1) -> None:
        self.tm = tm
        self.subdivision = subdivision
        if tm and tm.is_variable:
            xs = [float(tm.beat_to_time(b)) for b, _ in tm.bpm_changes[1:]]
            self.bpm_marks.setData(xs, [1.18] * len(xs))
        else:
            self.bpm_marks.setData([], [])
        self._draw_grid()

    def set_onsets(self, times_map: list[float], strengths: list[float]) -> None:
        y = [-1.05 + 0.0 * s for s in strengths]
        self.onsets.setData(times_map, y, size=[3 + 5 * min(1.0, s) for s in strengths])

    def set_sections(self, sections: list[Section], tm: TimingModel | None) -> None:
        for it in self.section_items:
            self.removeItem(it)
        self.section_items = []
        if not tm:
            return
        for s in sections:
            a, b = float(tm.beat_to_time(s.start)), float(tm.beat_to_time(s.end))
            col = QColor(SECTION_COLOURS.get(s.label, "#6c757d"))
            col.setAlpha(38)
            reg = pg.LinearRegionItem(values=(a, b), movable=False, brush=col, pen=pg.mkPen(None))
            reg.setZValue(-20)
            self.addItem(reg)
            txt = pg.TextItem(("🔒 " if s.locked else "") + s.label, color=SECTION_COLOURS.get(s.label, "#aaa"), anchor=(0, 0))
            txt.setPos(a, 1.25)
            self.addItem(txt)
            self.section_items += [reg, txt]

    def _draw_grid(self) -> None:
        if not self.tm:
            for it in (self.beats, self.subs, self.downs):
                it.setData([], [])
            return
        x0, x1 = self.getPlotItem().getViewBox().viewRange()[0]
        x0, x1 = max(0.0, x0), min(self.duration + 1, x1)
        if x1 <= x0:
            return
        tm = self.tm
        b0, b1 = tm.time_to_beat(x0), tm.time_to_beat(x1)
        if b1 - b0 > 2500:
            self.beats.setData([], [])
            self.subs.setData([], [])
            downs = [b for b in tm.grid(max(0, b0), b1, 1) if tm.is_downbeat(b)]
            xs = np.repeat(tm.beat_to_time(np.array(downs)), 2) if downs else []
            self.downs.setData(xs, np.tile([-1, 1], len(downs)) if downs else [])
            return
        beats = tm.grid(max(0, b0), b1, 1)
        down = np.array([tm.is_downbeat(b) for b in beats], dtype=bool) if len(beats) else np.array([], bool)
        tb = np.asarray(tm.beat_to_time(beats)) if len(beats) else np.array([])
        self.downs.setData(np.repeat(tb[down], 2), np.tile([-1.0, 1.0], int(down.sum())))
        self.beats.setData(np.repeat(tb[~down], 2), np.tile([-0.85, 0.85], int((~down).sum())))
        if self.subdivision > 1 and (b1 - b0) * self.subdivision < 3000:
            sb = tm.grid(max(0, b0), b1, self.subdivision)
            sb = sb[np.abs(sb - np.round(sb)) > 1e-6]
            ts = np.asarray(tm.beat_to_time(sb)) if len(sb) else np.array([])
            self.subs.setData(np.repeat(ts, 2), np.tile([-0.6, 0.6], len(ts)))
        else:
            self.subs.setData([], [])

    def set_cursor(self, t: float) -> None:
        self.cursor.setValue(t)

    def follow(self, t: float) -> None:
        x0, x1 = self.getPlotItem().getViewBox().viewRange()[0]
        if t > x1 - (x1 - x0) * 0.1 or t < x0:
            w = x1 - x0
            self.setXRange(t - w * 0.2, t + w * 0.8, padding=0)

    def _clicked(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton or ev.double():
            return
        p = self.getPlotItem().vb.mapSceneToView(ev.scenePos())
        self.seek_requested.emit(float(p.x()))


def waveform_envelope(path: str | Path, shift: float = 0.0, points: int = 6000) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import soundfile as sf

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    n = max(1, mono.size // points)
    m = mono[: mono.size // n * n].reshape(-1, n)
    t = (np.arange(m.shape[0]) * n + n / 2) / sr + shift
    return t, m.min(axis=1), m.max(axis=1)


# --------------------------------------------------------------- map view
def _arrow_path(direction: int) -> QPainterPath:
    p = QPainterPath()
    if direction == DOT:
        p.addEllipse(QRectF(-0.2, -0.2, 0.4, 0.4))
        p.addRect(QRectF(-0.5, -0.5, 1.0, 1.0))
        return p
    p.addRect(QRectF(-0.5, -0.5, 1.0, 1.0))
    tri = QPainterPath()
    # arrow pointing "down" in screen space (y grows downward in symbol space)
    tri.moveTo(-0.32, -0.05)
    tri.lineTo(0.32, -0.05)
    tri.lineTo(0.0, 0.35)
    tri.closeSubpath()
    ang = DIRECTION_ANGLE.get(direction, 0)
    tr = QTransform().rotate(-ang)
    return p.subtracted(tr.map(tri))


ARROW_SYMBOLS = {d: _arrow_path(d) for d in range(9)}
ROW_BAND = 4.6  # vertical space per grid row in the timeline


def track_y(x: int, y: int) -> float:
    return y * ROW_BAND + x


class MapTimeline(pg.PlotWidget):
    """2D mapping timeline: x = beat, y = 3 bands (rows) x 4 lanes; lights below."""

    seek_requested = Signal(float)  # beat
    region_selected = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(320)
        self.setMouseEnabled(x=True, y=False)
        pi = self.getPlotItem()
        pi.setLabel("bottom", "beat")
        pi.getAxis("left").setTicks([[(track_y(1.5, r), n) for r, n in ((0, "bottom"), (1, "middle"), (2, "top"))] + [(-3.0, "lights"), (-6.4, "density")]])
        self.setYRange(-8, track_y(3, 2) + 1.2, padding=0)
        for r in range(3):
            band = pg.LinearRegionItem(values=(r * ROW_BAND - 0.5, r * ROW_BAND + 3.5), orientation="horizontal", movable=False,
                                       brush=QColor(255, 255, 255, 8), pen=pg.mkPen(None))
            band.setZValue(-30)
            self.addItem(band)
        self.grid_lines = pg.PlotCurveItem(pen=pg.mkPen(QColor(255, 255, 255, 25)), connect="pairs")
        self.bar_lines = pg.PlotCurveItem(pen=pg.mkPen(QColor(255, 255, 255, 60)), connect="pairs")
        self.addItem(self.grid_lines)
        self.addItem(self.bar_lines)
        self.walls_item = pg.BarGraphItem(x0=[], y0=[], width=[], height=[], brush=QColor(255, 61, 90, 60), pen=pg.mkPen(QColor(255, 61, 90, 150)))
        self.addItem(self.walls_item)
        self.arc_items: list = []
        self.chain_item = pg.PlotCurveItem(pen=pg.mkPen(QColor(230, 230, 230, 180), width=2, style=Qt.PenStyle.DotLine), connect="pairs")
        self.addItem(self.chain_item)
        self.notes_item = pg.ScatterPlotItem(pxMode=True)
        self.addItem(self.notes_item)
        self.lights_item = pg.ScatterPlotItem(size=5, pen=None, symbol="s")
        self.addItem(self.lights_item)
        self.density = pg.PlotCurveItem(pen=pg.mkPen(theme.GREEN, width=1.5), fillLevel=-8, brush=QColor(62, 207, 142, 50))
        self.addItem(self.density)
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(theme.TEXT, width=1.5))
        self.addItem(self.cursor)
        self.selection = pg.LinearRegionItem(values=(0, 0), brush=QColor(47, 140, 255, 40), pen=pg.mkPen(theme.BLUE))
        self.selection.setZValue(-5)
        self.selection.hide()
        self.addItem(self.selection)
        self.selection.sigRegionChangeFinished.connect(lambda r: self.region_selected.emit(*r.getRegion()))
        self.section_items: list = []
        self.tm: TimingModel | None = None
        self.max_beat = 16.0
        self.getPlotItem().getViewBox().sigXRangeChanged.connect(lambda *_: self._draw_grid())
        self.scene().sigMouseClicked.connect(self._clicked)

    def set_map(self, dm: DifficultyMap | None, tm: TimingModel | None, sections: list[Section], end_beat: float) -> None:
        self.tm = tm
        self.max_beat = max(16.0, end_beat)
        self.setLimits(xMin=-4, xMax=self.max_beat + 4)
        for it in self.section_items + self.arc_items:
            self.removeItem(it)
        self.section_items, self.arc_items = [], []
        for s in sections:
            col = QColor(SECTION_COLOURS.get(s.label, "#6c757d"))
            col.setAlpha(28)
            reg = pg.LinearRegionItem(values=(s.start, s.end), movable=False, brush=col, pen=pg.mkPen(None))
            reg.setZValue(-40)
            txt = pg.TextItem(("🔒 " if s.locked else "") + s.label, color=SECTION_COLOURS.get(s.label, "#aaa"), anchor=(0, 1))
            txt.setPos(s.start, track_y(3, 2) + 1.2)
            self.addItem(reg)
            self.addItem(txt)
            self.section_items += [reg, txt]
        if dm is None:
            self.notes_item.setData([])
            self.walls_item.setOpts(x0=[], y0=[], width=[], height=[])
            self.lights_item.setData([], [])
            self.chain_item.setData([], [])
            self.density.setData([], [])
            return
        spots = []
        for n in dm.notes:
            col = QColor(*theme.NOTE_RED) if n.c == 0 else QColor(*theme.NOTE_BLUE)
            spots.append({"pos": (n.b, track_y(n.x, n.y)), "size": 13, "symbol": ARROW_SYMBOLS.get(n.d, ARROW_SYMBOLS[DOT]),
                          "brush": QBrush(col), "pen": pg.mkPen(col.darker(160), width=0.5)})
        self.notes_item.setData(spots)
        x0, y0, w, h = [], [], [], []
        for wl in dm.walls:
            for r in range(max(0, wl.y), min(3, wl.y + wl.h)):
                x0.append(wl.b)
                w.append(wl.d)
                y0.append(r * ROW_BAND + wl.x - 0.45)
                h.append(wl.w - 0.1)
        self.walls_item.setOpts(x0=x0, y0=y0, width=w, height=h)
        for a in dm.arcs:
            ya, yb = track_y(a.x, a.y), track_y(a.tx, a.ty)
            xs = np.linspace(a.b, a.tb, 24)
            s = (xs - a.b) / max(1e-6, a.tb - a.b)
            ys = ya + (yb - ya) * (3 * s ** 2 - 2 * s ** 3) + 0.8 * np.sin(np.pi * s)
            col = QColor(*theme.NOTE_RED) if a.c == 0 else QColor(*theme.NOTE_BLUE)
            col.setAlpha(170)
            it = pg.PlotCurveItem(xs, ys, pen=pg.mkPen(col, width=2.5))
            self.addItem(it)
            self.arc_items.append(it)
        cx, cy = [], []
        for c in dm.chains:
            cx += [c.b, c.tb]
            cy += [track_y(c.x, c.y), track_y(c.tx, c.ty)]
        self.chain_item.setData(cx, cy)
        light_cols = {0: QColor(120, 120, 120)}
        lx, ly, lb = [], [], []
        for e in dm.lights:
            if e.et > 4:
                continue
            lx.append(e.b)
            ly.append(-1.5 - e.et * 0.75)
            if e.i == 0:
                lb.append(light_cols[0])
            elif e.i <= 4:
                lb.append(QColor(*theme.NOTE_BLUE))
            elif e.i <= 8:
                lb.append(QColor(*theme.NOTE_RED))
            else:
                lb.append(QColor(240, 240, 240))
        self.lights_item.setData(lx, ly, brush=lb)
        if dm.notes and tm:
            beats = np.array([n.b for n in dm.notes])
            bins = np.arange(0, self.max_beat + 4, 2.0)
            cnt, _ = np.histogram(beats, bins)
            secs = np.diff(np.asarray(tm.beat_to_time(bins)))
            nps = cnt / np.maximum(secs, 1e-6)
            self.density.setData(bins[:-1] + 1, -8 + np.clip(nps, 0, 10) * 0.32)
        self._draw_grid()

    def _draw_grid(self) -> None:
        x0, x1 = self.getPlotItem().getViewBox().viewRange()[0]
        x0, x1 = int(max(0, math.floor(x0))), int(min(self.max_beat + 4, math.ceil(x1)))
        if x1 - x0 > 1200:
            self.grid_lines.setData([], [])
            self.bar_lines.setData([], [])
            return
        top = track_y(3, 2) + 0.6
        bars = [b for b in range(x0, x1) if self.tm and self.tm.is_downbeat(b)]
        beats = [b for b in range(x0, x1) if b not in bars]
        self.grid_lines.setData(np.repeat(beats, 2).astype(float), np.tile([-0.6, top], len(beats)))
        self.bar_lines.setData(np.repeat(bars, 2).astype(float), np.tile([-8, top], len(bars)))

    def set_cursor_beat(self, b: float) -> None:
        self.cursor.setValue(b)

    def follow(self, b: float) -> None:
        x0, x1 = self.getPlotItem().getViewBox().viewRange()[0]
        if b > x1 - (x1 - x0) * 0.15 or b < x0:
            w = x1 - x0
            self.setXRange(b - w * 0.25, b + w * 0.75, padding=0)

    def show_selection(self, a: float, b: float) -> None:
        self.selection.setRegion((a, b))
        self.selection.show()

    def _clicked(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        p = self.getPlotItem().vb.mapSceneToView(ev.scenePos())
        self.seek_requested.emit(float(p.x()))


class GridPreview(QWidget):
    """4x3 playfield showing notes approaching the cursor (next ~1.5 beats)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(240, 190)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.dm: DifficultyMap | None = None
        self.beat = 0.0
        self.window = 1.5

    def set_map(self, dm: DifficultyMap | None) -> None:
        self.dm = dm
        self.update()

    def set_beat(self, b: float) -> None:
        self.beat = b
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.BG_ALT))
        w, h = self.width(), self.height()
        cell = min((w - 20) / 4, (h - 30) / 3)
        ox, oy = (w - 4 * cell) / 2, (h - 3 * cell) / 2 + 6
        p.setPen(QPen(QColor(theme.BORDER), 1))
        for x in range(4):
            for y in range(3):
                p.drawRect(QRectF(ox + x * cell, oy + (2 - y) * cell, cell, cell))
        p.setPen(QColor(theme.TEXT_FAINT))
        p.drawText(8, 16, f"beat {self.beat:7.2f}")
        if not self.dm:
            p.end()
            return
        for wl in self.dm.walls:
            if wl.b - self.window <= self.beat <= wl.b + wl.d:
                a = 160 if wl.b <= self.beat else 70
                p.fillRect(QRectF(ox + wl.x * cell, oy + (3 - min(3, wl.y + wl.h)) * cell, wl.w * cell, min(3, wl.h) * cell),
                           QColor(255, 61, 90, a // 2))
        upcoming = [n for n in self.dm.notes if self.beat - 0.1 <= n.b <= self.beat + self.window]
        upcoming.sort(key=lambda n: -n.b)
        for n in upcoming:
            age = (n.b - self.beat) / self.window  # 0 = now, 1 = far
            scale = 0.85 - 0.45 * max(0.0, age)
            cx, cy = ox + (n.x + 0.5) * cell, oy + (2 - n.y + 0.5) * cell
            s = cell * scale
            col = QColor(*theme.NOTE_RED) if n.c == 0 else QColor(*theme.NOTE_BLUE)
            col.setAlpha(int(255 * (1 - 0.6 * max(0.0, age))))
            p.save()
            p.translate(cx, cy)
            p.setBrush(col)
            p.setPen(QPen(col.darker(170), 1))
            p.drawRoundedRect(QRectF(-s / 2, -s / 2, s, s), s * 0.12, s * 0.12)
            p.setBrush(QColor(255, 255, 255, col.alpha()))
            p.setPen(Qt.PenStyle.NoPen)
            if n.d == DOT:
                p.drawEllipse(QPointF(0, 0), s * 0.14, s * 0.14)
            else:
                p.rotate(-DIRECTION_ANGLE.get(n.d, 0))
                path = QPainterPath()
                path.moveTo(-s * 0.3, s * 0.05)
                path.lineTo(s * 0.3, s * 0.05)
                path.lineTo(0, s * 0.35)
                path.closeSubpath()
                p.drawPath(path)
            p.restore()
        p.end()
