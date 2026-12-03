# Building and testing

## Run from source

```bash
python -m venv .venv && .venv\Scripts\activate      # or: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m beatmap_studio
```

## Tests

```bash
python -m pytest -q                     # 61 tests, about 1 minute
python tests/fixtures/make_fixtures.py  # optional: write the synthetic audio set with ground-truth JSON
```

**What the tests need**

- FFmpeg is needed for the conversion and end-to-end tests; those tests are skipped if FFmpeg is missing.
- The UI smoke test runs headless (`QT_QPA_PLATFORM=offscreen`). It is skipped if PySide6 is not installed.

## Windows app and installer

1. Optional: put `ffmpeg.exe` and `ffprobe.exe` in `bin\` to bundle them. Check that your FFmpeg build's licence allows
   redistribution; LGPL builds are preferable.
2. Run `packaging\build_windows.bat`. It:
   - creates a venv and installs the requirements;
   - runs the tests;
   - runs PyInstaller, which writes `dist\BeatMapStudio\BeatMapStudio.exe`;
   - builds the installer with Inno Setup, if `iscc` is on PATH, into `packaging\output\BeatMapStudio-0.9.0-Setup.exe`.

The installer offers a desktop shortcut and a `.bmsproj` file association. The installer asks whether to install for all users (admin) or just the current user.

## Linux / macOS

Run `bash packaging/build_unix.sh`. It produces an unsigned one-folder build in `dist/BeatMapStudio/`.
