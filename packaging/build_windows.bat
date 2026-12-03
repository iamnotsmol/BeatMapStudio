@echo off
REM Build BeatMap Studio for Windows (run from the repository root in a "x64 Native Tools" or normal cmd prompt).
REM Requirements: Python 3.10+ (64-bit). Optional: put ffmpeg.exe and ffprobe.exe in .\bin to bundle them.
setlocal
if not exist .venv (
    py -3 -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements-dev.txt || goto :error
python -m pytest -q || goto :error
pyinstaller packaging\BeatMapStudio.spec --noconfirm --distpath dist --workpath build || goto :error
echo.
echo Built dist\BeatMapStudio\BeatMapStudio.exe
where iscc >nul 2>nul && (
    iscc packaging\installer.iss || goto :error
    echo Installer written to packaging\output
) || echo Inno Setup (iscc) not found - skipping installer. Install it from jrsoftware.org to build the setup.exe.
exit /b 0
:error
echo Build failed.
exit /b 1
