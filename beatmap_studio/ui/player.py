"""Audio playback (Qt Multimedia) with seek, speed, volume and section looping.

The player tracks which *time domain* the loaded file uses so cursors can be
drawn in map time: the working copy is in source time, rendered previews and
song.ogg are in map time.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class AudioPlayer(QObject):
    position_changed = Signal(float)  # seconds in MAP time
    state_changed = Signal(bool)  # playing?
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.output.setVolume(0.8)
        self.offset = 0.0  # seconds to add to file position to get map time
        self.loop: tuple[float, float] | None = None
        self.source = ""
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self.player.playbackStateChanged.connect(self._state)
        self.player.errorOccurred.connect(lambda e, s: self.error.emit(s))

    def load(self, path: str | Path, map_offset: float = 0.0) -> None:
        path = str(path)
        self.offset = map_offset
        if path != self.source:
            self.source = path
            self.player.setSource(QUrl.fromLocalFile(path))

    def reload(self) -> None:
        src = self.source
        self.source = ""
        self.player.setSource(QUrl())
        if src:
            self.load(src, self.offset)

    def unload(self) -> None:
        self.stop()
        self.source = ""
        self.player.setSource(QUrl())

    @property
    def playing(self) -> bool:
        return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def play(self) -> None:
        if self.source:
            self.player.play()

    def pause(self) -> None:
        self.player.pause()

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def stop(self) -> None:
        self.player.stop()
        self.position_changed.emit(self.offset)

    def seek_map(self, t: float) -> None:
        self.player.setPosition(max(0, int((t - self.offset) * 1000)))
        self.position_changed.emit(t)

    def map_position(self) -> float:
        return self.player.position() / 1000.0 + self.offset

    def set_volume(self, v: float) -> None:
        self.output.setVolume(max(0.0, min(1.0, v)))

    def set_rate(self, r: float) -> None:
        self.player.setPlaybackRate(r)

    def set_loop(self, a: float | None, b: float | None = None) -> None:
        self.loop = (a, b) if a is not None and b is not None and b > a else None

    def _state(self, st) -> None:
        playing = st == QMediaPlayer.PlaybackState.PlayingState
        self._timer.start() if playing else self._timer.stop()
        self.state_changed.emit(playing)

    def _tick(self) -> None:
        t = self.map_position()
        if self.loop and t >= self.loop[1]:
            self.seek_map(self.loop[0])
            return
        self.position_changed.emit(t)
