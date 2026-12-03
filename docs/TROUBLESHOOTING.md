# Troubleshooting

| Problem | Cause / fix |
|---|---|
| "FFmpeg not found" at startup | Install FFmpeg (e.g. `winget install Gyan.FFmpeg`) and restart, or copy `ffmpeg.exe` + `ffprobe.exe` into `bin\` next to `BeatMapStudio.exe`, or set the paths in Settings. `pip install imageio-ffmpeg` also works when running from source. |
| Import fails: "could not decode" | The file is damaged, DRM-protected (e.g. some iTunes M4P) or not audio. Convert it with another player/editor to WAV/FLAC and import that. |
| BPM is half or double | Common with half-time drums. Use ÷2 / ×2 or double-click the alternative in *Alternative tempos*, then *Approve Beat Grid*. |
| Beats drift late/early towards the end | The song has tempo variation. Check *Check end*; if needed enable variable BPM detection (Settings) and *Re-analyse*, or add BPM changes manually. |
| Notes line up at the start but drift by the end (detected BPM slightly off) | Common on sped-up or live-played songs whose tempo wanders slightly. On Beat Analysis, type the correct BPM and first beat yourself; don't click *Re-analyse* afterwards, or it replaces your values. ArrowVortex's values transfer directly: its *Music offset* −0.143 means **First beat = 143 ms**. Check with *Audio + metronome* at the start, middle and end, then *Approve Beat Grid*, regenerate and export. If only a later part slips, add a BPM change there (*Add at cursor*) and adjust its BPM. A BPM listed online may be the original song's, not your version's. |
| Grid is consistently a few ms early/late | Use the ±1 / ±10 ms nudge on *First beat* while listening with *Audio + metronome*. |
| Downbeats (red lines) are not on "1" | Change *Downbeat on beat*. This affects section boundaries and some lighting/pattern placement. |
| Quick Generate stopped with "Please review the beat grid" | Timing confidence was below the threshold. Review on Beat Analysis; *Generate anyway* is offered. The threshold is in Settings. |
| Map is out of sync in ChroMapper / game | Don't add an offset in ChroMapper – it is already baked into `song.ogg`. If you replaced `song.ogg` by hand, re-export from BeatMap Studio. Check that the editor/game audio latency calibration is correct. |
| Map not shown in ChroMapper's song list | Export to the `CustomWIPLevels` folder that ChroMapper uses (ChroMapper → Options → beat saber install path). Press the refresh button in ChroMapper's song list. |
| "Open in ChroMapper" only opens the app | Expected: ChroMapper has no documented command line option to open a specific map. Pick the song and difficulty in its list. |
| Export blocked | There are critical validation errors. Validation Report → Auto-Fix, then re-validate. |
| "A map already exists" | Confirm overwrite; the previous folder is copied to the project's `backups` folder first. |
| No sound in the preview | Check the system output device; QtMultimedia uses the default device. The analysis and export still work without audio output. |
| Too many/few notes | Change *Note density* (independent of difficulty), or change the difficulty. |
| Too many flashes | Keep *Reduced flashing* on, or choose Minimal/Ambient lighting. |
| App crashed | Reopen the project; you'll be offered the newer autosave. The log is at `%APPDATA%\BeatMapStudio\beatmapstudio.log` (Linux: `~/.config/BeatMapStudio/`). |
| Paths with accents / Asian characters | Supported (tested). If FFmpeg reports errors on such paths, update FFmpeg. |
| Windows SmartScreen warns about the installer | The build is not code-signed. Choose *More info → Run anyway*, or build from source. |
