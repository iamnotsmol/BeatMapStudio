"""Headless UI smoke test: every page builds and renders a real project (QT_QPA_PLATFORM=offscreen)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from beatmap_studio.ui import theme

    a.setStyleSheet(theme.QSS)
    return a


def test_pages_render_project(app, tmp_path, song_analysis, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    from beatmap_studio.core.preferences import Preferences
    from beatmap_studio.core.project import new_project
    from beatmap_studio.mapping.config import MappingSettings
    from beatmap_studio.mapping.generator import generate_difficulty
    from beatmap_studio.ui.main_window import MainWindow

    res, tm, secs = song_analysis
    p = new_project(tmp_path / "proj", "UI test")
    p.analysis, p.timing, p.sections = res, tm, [type(s).from_dict(s.to_dict()) for s in secs]
    p.difficulties["Expert"] = generate_difficulty(res, tm, secs, MappingSettings()).dmap
    w = MainWindow(Preferences(projects_dir=str(tmp_path / "projects")))
    w.show()
    w.set_project(p)
    for i in range(7):
        w.nav.setCurrentRow(i)
        app.processEvents()
        assert not w.grab().isNull()
    # lock toggling goes through the undo stack
    w.nav.setCurrentRow(4)
    w.preview.sections.setCurrentRow(1)
    w.preview._toggle_lock()
    assert p.sections[1].locked and w.ctx.undo.canUndo()
    w.ctx.undo.undo()
    assert not p.sections[1].locked
    w.ctx.dirty = False
    w.close()
