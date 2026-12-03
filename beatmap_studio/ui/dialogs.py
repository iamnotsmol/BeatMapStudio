"""Dialogs: application settings and the Quick Generate result."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ..audio import ffmpeg_tools
from ..core.preferences import Preferences
from ..export import chromapper


def _path_row(edit: QLineEdit, folder: bool, filt: str = "") -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.addWidget(edit, 1)
    b = QPushButton("Browse…")

    def pick():
        if folder:
            p = QFileDialog.getExistingDirectory(w, "Choose folder", edit.text())
        else:
            p, _ = QFileDialog.getOpenFileName(w, "Choose file", edit.text(), filt)
        if p:
            edit.setText(p)

    b.clicked.connect(pick)
    h.addWidget(b)
    return w


class SettingsDialog(QDialog):
    def __init__(self, prefs: Preferences, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Application settings")
        self.setMinimumWidth(640)
        self.prefs = prefs
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.mapper = QLineEdit(prefs.mapper_name)
        self.projects = QLineEdit(prefs.projects_dir)
        self.export = QLineEdit(prefs.export_dir)
        self.cm = QLineEdit(prefs.chromapper_exe)
        self.ff = QLineEdit(prefs.ffmpeg_path)
        self.fp = QLineEdit(prefs.ffprobe_path)
        self.info = QComboBox()
        self.info.addItems(["2.0.0", "2.1.0"])
        self.info.setCurrentText(prefs.info_version)
        self.conf = QDoubleSpinBox()
        self.conf.setRange(0.0, 1.0)
        self.conf.setSingleStep(0.05)
        self.conf.setValue(prefs.min_confidence)
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 3600)
        self.autosave.setSuffix(" s (0 = off)")
        self.autosave.setValue(prefs.autosave_seconds)
        self.var = QCheckBox("Detect variable BPM")
        self.var.setChecked(prefs.detect_variable_bpm)
        self.conv = QCheckBox("Convert audio automatically on import")
        self.conv.setChecked(prefs.auto_convert_audio)
        f.addRow("Mapper name", self.mapper)
        f.addRow("Projects folder", _path_row(self.projects, True))
        f.addRow("Export folder (CustomWIPLevels)", _path_row(self.export, True))
        det = QPushButton("Detect Beat Saber / ChroMapper")
        det.clicked.connect(self._detect)
        f.addRow("", det)
        self.det_lbl = QLabel("")
        self.det_lbl.setObjectName("Faint")
        self.det_lbl.setWordWrap(True)
        f.addRow("", self.det_lbl)
        f.addRow("ChroMapper executable", _path_row(self.cm, False, "Executables (*.exe);;All files (*)"))
        f.addRow("FFmpeg executable", _path_row(self.ff, False))
        f.addRow("FFprobe executable (optional)", _path_row(self.fp, False))
        found = ffmpeg_tools.find_tool("ffmpeg")
        f.addRow("", QLabel(f"FFmpeg in use: {found or 'NOT FOUND'}"))
        f.addRow("Info.dat version", self.info)
        f.addRow("Quick Generate: minimum timing confidence", self.conf)
        f.addRow("Autosave interval", self.autosave)
        f.addRow("", self.var)
        f.addRow("", self.conv)
        lay.addLayout(f)
        note = QLabel("All audio analysis and map generation run locally on this computer. No internet connection or paid service is used.")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _detect(self) -> None:
        wips = chromapper.detect_wip_dirs()
        exe = chromapper.detect_chromapper_exe()
        msg = []
        if wips:
            self.export.setText(str(wips[0]))
            msg.append(f"CustomWIPLevels: {wips[0]}")
        else:
            msg.append("No Beat Saber installation detected – choose the CustomWIPLevels folder manually.")
        if exe:
            self.cm.setText(str(exe))
            msg.append(f"ChroMapper: {exe}")
        else:
            msg.append("ChroMapper.exe not found automatically.")
        self.det_lbl.setText("\n".join(msg))

    def _save(self) -> None:
        p = self.prefs
        p.mapper_name = self.mapper.text().strip()
        p.projects_dir = self.projects.text().strip()
        p.export_dir = self.export.text().strip()
        p.chromapper_exe = self.cm.text().strip()
        p.ffmpeg_path = self.ff.text().strip()
        p.ffprobe_path = self.fp.text().strip()
        p.info_version = self.info.currentText()
        p.min_confidence = self.conf.value()
        p.autosave_seconds = self.autosave.value()
        p.detect_variable_bpm = self.var.isChecked()
        p.auto_convert_audio = self.conv.isChecked()
        ffmpeg_tools.set_override("ffmpeg", p.ffmpeg_path or None)
        ffmpeg_tools.set_override("ffprobe", p.ffprobe_path or None)
        self.accept()


class QuickResultDialog(QDialog):
    PREVIEW, REGENERATE, EXPORT, CHROMAPPER = range(1, 5)

    def __init__(self, summary: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quick Generate complete")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        t = QLabel("Beatmap generated")
        t.setObjectName("PageTitle")
        lay.addWidget(t)
        g = QGridLayout()
        for i, (k, v) in enumerate(summary.items()):
            a = QLabel(k)
            a.setObjectName("Dim")
            b = QLabel(str(v))
            b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(a, i, 0)
            g.addWidget(b, i, 1)
        lay.addLayout(g)
        n = QLabel("Automated checks are not a substitute for playtesting in-game.")
        n.setObjectName("Faint")
        lay.addWidget(n)
        h = QHBoxLayout()
        for text, code, obj in (("Preview Beatmap", self.PREVIEW, ""), ("Regenerate", self.REGENERATE, ""),
                                ("Export Beatmap", self.EXPORT, "Primary"), ("Open in ChroMapper", self.CHROMAPPER, "")):
            b = QPushButton(text)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(lambda _=False, c=code: self.done(c))
            h.addWidget(b)
        lay.addLayout(h)
