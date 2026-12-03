"""Application entry point for the desktop UI."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler


def _setup_logging() -> str:
    from ..core.preferences import config_dir

    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / "beatmapstudio.log"
    root = logging.getLogger("beatmapstudio")
    root.setLevel(logging.INFO)
    if not root.handlers:
        h = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(h)
        root.addHandler(logging.StreamHandler(sys.stderr))
    return str(path)


def run(argv: list[str]) -> int:
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    from .. import APP_NAME, __version__
    from ..core.preferences import load_preferences
    from . import theme
    from .main_window import MainWindow

    log_path = _setup_logging()
    log = logging.getLogger("beatmapstudio")
    log.info("%s %s starting (log: %s)", APP_NAME, __version__, log_path)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("BeatMapStudio")
    app.setStyle("Fusion")
    f = QFont()
    f.setPointSize(10)
    app.setFont(f)
    app.setStyleSheet(theme.QSS)
    import pyqtgraph as pg

    pg.setConfigOptions(antialias=True, background=theme.BG_ALT, foreground=theme.TEXT_DIM)

    def excepthook(t, v, tb):
        log.error("Unhandled exception", exc_info=(t, v, tb))
        sys.__excepthook__(t, v, tb)

    sys.excepthook = excepthook
    win = MainWindow(load_preferences())
    win.show()
    # open a project / audio file passed on the command line (e.g. file association)
    args = [a for a in argv[1:] if not a.startswith("-")]
    if args:
        from pathlib import Path

        a = args[0]
        if a.lower().endswith(".bmsproj"):
            win.open_project(a)
        elif Path(a).is_file():
            win.new_from_audio(a)
    return app.exec()
