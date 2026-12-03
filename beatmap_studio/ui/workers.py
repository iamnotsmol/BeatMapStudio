"""Background execution with progress and cancellation (keeps the UI responsive)."""
from __future__ import annotations

import logging
import threading
import traceback
from typing import Any, Callable

from ..core.errors import AudioError, BeatMapStudioError, DependencyError
from PySide6.QtCore import QObject, QThread, Signal, Slot

log = logging.getLogger("beatmapstudio")


class Worker(QObject):
    progress = Signal(int, str, float, str)  # stage, stage name, fraction, detail
    finished = Signal(object)
    failed = Signal(object, str)  # exception, traceback text

    def __init__(self, fn: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.cancel_event = threading.Event()

    def report(self, stage: int, name: str, frac: float, detail: str = "") -> None:
        self.progress.emit(stage, name, float(frac), detail)

    def run(self) -> None:
        try:
            result = self.fn(*self.args, worker=self, **self.kwargs)
        except Exception as exc:  # noqa: BLE001 - reported to the UI
            tb = traceback.format_exc()
            expected = isinstance(exc, (FileExistsError, BeatMapStudioError)) and not isinstance(exc, (DependencyError, AudioError))
            (log.info if expected else log.error)("Background task failed: %s\n%s", exc, tb)
            self.failed.emit(exc, tb)
            return
        self.finished.emit(result)


class TaskRunner(QObject):
    """Runs one Worker at a time on a QThread."""

    started = Signal(str)
    progress = Signal(int, str, float, str)
    done = Signal(object, object)  # result, callback
    error = Signal(object, str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thread: QThread | None = None
        self.worker: Worker | None = None
        self._callbacks = (None, None)

    @property
    def busy(self) -> bool:
        return self.thread is not None

    def run(self, title: str, fn, *args, on_done=None, on_error=None, **kwargs) -> bool:
        if self.busy:
            return False
        self.thread = QThread()
        self.worker = Worker(fn, *args, **kwargs)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.progress)
        self._callbacks = (on_done, on_error)
        # bound methods of this main-thread QObject -> queued connections, so completion runs on the GUI thread
        self.worker.finished.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.started.emit(title)
        self.thread.start()
        return True

    def cancel(self) -> None:
        if self.worker:
            self.worker.cancel_event.set()

    @Slot(object)
    def _on_finished(self, result) -> None:
        self._finish(result, self._callbacks[0], None, None)

    @Slot(object, str)
    def _on_failed(self, exc, tb) -> None:
        self._finish(None, None, (exc, tb), self._callbacks[1])

    def _finish(self, result, on_done, err, on_error) -> None:
        th = self.thread
        self.thread, self.worker = None, None
        if th:
            th.quit()
            th.wait(5000)
        if err is not None:
            self.error.emit(err[0], err[1], on_error)
        else:
            self.done.emit(result, on_done)
