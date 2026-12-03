# Third-party notices

BeatMap Studio's own source code is MIT-licensed (see `LICENSE`). It depends on the following
libraries, which are **not** copied into this repository's source; they are installed by pip and, in the
packaged build, bundled by PyInstaller under their own licences.

| Component | Use | Licence |
|---|---|---|
| Qt for Python (PySide6) | Desktop UI, audio playback (QtMultimedia) | LGPL-3.0 (dynamically linked; the packaged build ships the unmodified Qt libraries, which users may replace) |
| pyqtgraph | Waveform and timeline plots | MIT |
| NumPy | Numerics | BSD-3-Clause |
| SciPy | Signal processing | BSD-3-Clause |
| librosa | Beat tracking (variable tempo regions), HPSS, chroma | ISC |
| numba (via librosa) | JIT for librosa | BSD-2-Clause |
| soundfile / libsndfile | WAV/FLAC I/O | BSD-3-Clause / LGPL-2.1 |
| mutagen | Tag and artwork reading | GPL-2.0-or-later (imported as a library; see note) |
| FFmpeg (external executable) | Decoding, OGG Vorbis encoding | LGPL-2.1+ or GPL depending on build; invoked as a separate process, not linked |
| imageio-ffmpeg (optional) | Supplies an FFmpeg binary | BSD-2-Clause (binary: see FFmpeg) |

**Note on mutagen (GPL):** mutagen is used only for reading tags/artwork and has fallbacks (ffprobe, soundfile).
If you redistribute a packaged build under terms incompatible with the GPL, remove mutagen from
`requirements.txt` / the PyInstaller spec; metadata and artwork extraction then fall back to FFmpeg/ffprobe.

**Beat Saber formats:** file layouts follow the community documentation at bsmg.wiki
(<https://github.com/bsmg/wiki>, CC BY-NC-SA 4.0). No text or code from it is copied; only the published field
names and value meanings are implemented.

**Reference editors:** No source code from ChroMapper, ArrowVortex, Audacity or any automatic mapper was copied.
The application is not affiliated with Beat Games, ChroMapper, ArrowVortex or Audacity.

**Audio:** All test and sample audio is synthesised by `beatmap_studio/audio/synth.py` (original, royalty-free).
The app never downloads music.
