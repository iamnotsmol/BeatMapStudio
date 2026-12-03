# PyInstaller spec – build with:  pyinstaller packaging/BeatMapStudio.spec --noconfirm
# Produces dist/BeatMapStudio/ (one-folder build: faster start-up than one-file, friendlier to antivirus).
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas = collect_data_files("librosa") + collect_data_files("pyqtgraph")
datas += [(os.path.join(ROOT, "docs"), "docs"), (os.path.join(ROOT, "LICENSE"), "."), (os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), ".")]
binaries = []
# Bundle FFmpeg if bin/ffmpeg(.exe) and bin/ffprobe(.exe) were placed in the repo (see docs/BUILDING.md)
for name in ("ffmpeg.exe", "ffprobe.exe", "ffmpeg", "ffprobe"):
    p = os.path.join(ROOT, "bin", name)
    if os.path.isfile(p):
        binaries.append((p, "bin"))
hidden = collect_submodules("librosa") + collect_submodules("scipy.signal") + ["soundfile", "mutagen"]

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtPdf"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="BeatMapStudio", console=False,
          icon=os.path.join(ROOT, "packaging", "icon.ico") if os.path.isfile(os.path.join(ROOT, "packaging", "icon.ico")) else None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="BeatMapStudio")
