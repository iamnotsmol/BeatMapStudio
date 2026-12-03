# BeatMap Studio – User Manual

## 1. Before you start

- **Use your own audio.** BeatMap Studio never downloads music.
- **FFmpeg is required.** The app checks for it at startup and warns you if it is missing (see Troubleshooting).
- **Set up Settings** (*Edit → Settings*, or Dashboard → *Application settings*):
  - your mapper name;
  - your projects folder (default `Documents\BeatMap Studio\Projects`);
  - your export folder;
  - the ChroMapper executable.

  The *Detect Beat Saber / ChroMapper* button searches the Steam libraries for `Beat Saber_Data\CustomWIPLevels`
  and reads ChroMapper's own settings file to find its install.

## 2. Workflow

| # | Step | Where |
|---|---|---|
| 1 | Import audio | Dashboard or Audio |
| 2 | Analyse (automatic on import) | Beat Analysis |
| 3 | Check and approve the beat grid | Beat Analysis |
| 4 | Configure difficulty, style, density and elements | Mapping Configuration |
| 5 | Generate, review, lock and regenerate sections | Beatmap Preview |
| 6 | Validate and Auto-Fix | Validation Report |
| 7 | Export and open in ChroMapper | Export |
| 8 | Playtest in Beat Saber | — |

The sidebar shows a checklist of the steps completed for the current project.

## 3. Dashboard

- **Quick Generate**: drop a file or click *Choose audio file…*. The app imports, converts, analyses, generates the
  difficulties saved as your defaults, validates, auto-repairs and prepares `song.ogg`. A summary then opens with
  four actions: **Preview Beatmap**, **Regenerate** (new seed), **Export Beatmap** and **Open in ChroMapper**.
  - If timing confidence is below your threshold (Settings, default 0.50), generation stops. You can review the beat
    grid or *Generate anyway*.
- **New project from audio…**: imports and analyses only, so you can adjust everything before generating.
- **Open project…** and **Recent projects** (double-click): reopen `.bmsproj` files. If an autosave newer than the saved
  file exists (for example after a crash), you are offered recovery.
- **Import existing beatmap folder…**: creates a project from a map folder (Info.dat, difficulties and audio). The map's
  own BPM and notes are kept; the audio is analysed so sections can be regenerated and validated.

## 4. Audio & Song Info

- **Formats**: MP3, WAV, M4A, FLAC, OGG and AAC are supported. The original file is never modified; a working copy
  (`cache/working.wav`) is used for analysis.
- **Metadata**: song name, sub-name, artist, mapper, preview start and duration, cover image. Tags and embedded artwork
  are read automatically.
- **Player**: play, pause, stop, seek on the waveform, volume, speed (0.25–2×) and loop selection.
- **Conversion options**:
  - **Normalise loudness** (EBU R128) is off by default.
  - **Vorbis quality** defaults to 7.
  - **Trim leading silence (whole beats)** removes whole beats of silent intro; the beat grid is updated to match.
- **Prepare song.ogg** writes the export audio and shows the **conversion summary**: original and export
  format/duration, sample rate, channels, the timing offset applied, whether the stream was copied, and any adjustments.
- **Quality report**: peak level, clipping detection, leading and trailing silence.

### How the offset works (important)

ArrowVortex-style workflows often set an offset in the editor. BeatMap Studio instead **bakes the offset into
`song.ogg`**:

- If the first beat would fall before 0 s, silence is added to the start, sample-accurately.
- Beat 0 is at exactly 0 s of `song.ogg`.
- `_songTimeOffset` in Info.dat is always 0.

The offset is therefore applied exactly once. **Don't add another offset in ChroMapper.**

## 5. Beat Analysis

- **Detected tempo**: BPM, confidence (High/Medium/Low), stability, grid drift and the first reliable beat.
- **Alternative tempos**: half, double, 3/2 and 2/3 candidates with scores. Double-click one to use it.
- **Timing controls**:
  - BPM, with ÷2 and ×2 buttons.
  - First beat, with ±1 ms and ±10 ms nudges.
  - Which beat is the downbeat (bar line).
  - **Tap tempo**: tap along, then *Use tapped BPM*.
  - **Re-analyse**, or **Re-analyse using this BPM**, which seeds the analysis with your value.
- **Beat grid**: the waveform shows the beat grid (blue), downbeats (red), detected onsets (amber dots), BPM changes
  (green) and coloured sections.
  - **Grid** sets the subdivision. 1/N means one beat split into N parts, the same as ChroMapper's precision.
    1/1, 1/2, 1/4, 1/8 and 1/16 are straight; 1/3, 1/6 and 1/12 are triplets.
  - **Preview** chooses audio only, audio with a metronome, or audio with the detected onsets.
  - *Check start / middle / end* jumps to those parts of the song so you can listen for drift.
- **BPM changes**: a table of (beat, BPM) pairs for variable-tempo songs. You can add, edit and delete rows.
- **Sections**: label, start, end, energy and lock. You can split, merge, rename and re-detect sections. They are
  colour-coded by type.
- **Approve Beat Grid**: marks the timing as checked, so Generate no longer asks.

Every timing change is undoable (*Ctrl+Z*). If you change the timing after generating, regenerate so the notes follow
the new grid.

## 6. Mapping Configuration

| Setting | Meaning |
|---|---|
| Difficulties | Which difficulty files to create. Lower difficulties are derived from higher ones so the choreography stays recognisable. |
| Primary difficulty | The difficulty whose settings are shown and stored. |
| Mapping style | **Dance / Flow**: diagonal flow, pendulums, waves. **Balanced**: neutral. **Technical**: staircases, angle changes, more variety. **Speed / Challenge**: streams and bursts. **Fitness / Full-body**: wide movement, more walls and doubles. **Custom**: shows a *Custom parameters* panel (note rate, diagonals, doubles, wide movement, crossovers, stream tolerance, arcs and walls multipliers). Custom lighting has its own controls (accent density, ambient level, max laser speed, flashes, ring spins, colour boost). |
| Note density (1–5) | How many musical moments become notes. **Independent of difficulty.** |
| Pattern complexity (1–5) | The most complex pattern family allowed. |
| Crossovers | Allows controlled crossovers (Expert and Expert+ only). |
| Parity / flow validation | Enables these checks and the automatic repair. |
| Walls | Off, Minimal, Moderate or High. |
| Arcs / Chains | Off, Low, Medium or High, independently. |
| Lighting | Minimal, Ambient, Dance, Concert or High Energy. |
| Reduced flashing | Limits flashes to 3 per second; on by default. |
| NJS / offset | Automatic per difficulty and BPM, or manual. The resulting jump distance is shown. |
| Seed | The same seed and settings give the same map. *Random seed* picks a new one. |
| My Mapping Style | Load a style profile and set its influence (see §10). |

A **photosensitivity warning** appears for Concert and High Energy lighting, and when reduced flashing is off.

*Save as my defaults* stores the settings for future projects and for Quick Generate.

## 7. Beatmap Preview

- **Timeline**:
  - x axis is beats; each lane row shows notes with cut arrows (red = left, blue = right).
  - Walls are pink blocks, arcs are curves and chains are dotted.
  - Lighting is drawn per light group, and a notes-per-second curve runs along the bottom.
  - Scroll to zoom and drag to pan. Click to seek.
- **Playfield at cursor**: the 4×3 grid with the notes approaching the cursor.
- **Statistics**: note count, left/right balance, doubles, average and peak NPS, walls, arcs, chains, lights, NJS, the seed,
  and per-section density. *Estimated difficulty* is a heuristic, not an official rating.
- **Sections**: select one to zoom to it. *Lock / unlock* protects a section; locked sections are never changed by any
  regeneration or by Auto-Fix.
- **Regenerate**:
  - The entire map, or only the selected section.
  - Only notes, walls, arcs and chains, or lighting. These apply to the selected section, or to the whole map when
    nothing is selected.
  - **Generate New Variation** uses the next seed and keeps locked sections.

  Transitions into and out of a regenerated section are re-checked for parity.
- **Undo / Redo** cover every generation, lock, timing and section change.

## 8. Validation Report

**Severity levels**

- **Critical errors** block export. Examples:
  - invalid positions, directions or colours;
  - objects before beat 0 or after the end of the audio;
  - unreadable arcs or chains;
  - invalid wall dimensions.
- **Warnings**: gameplay problems you should review. Examples:
  - parity breaks and uncomfortable angle changes;
  - vision blocks and hand-clap doubles;
  - long crouch walls, density spikes, excessive flashing;
  - low timing confidence.
- **Suggestions**: optional improvements.

**Working with the table**

- **Filters**: All, Critical, Gameplay warnings, Suggestions, Timing, and Flow & parity.
- **Double-click** an issue to jump to it in the Preview.
- **Auto-Fix Issues** applies repairs in this order: change direction → change position → vary the pattern → swap hands
  → remove the note. Locked sections are skipped. Auto-Fix is undoable.

> "Passed automated checks" means **not playtested**. Always test the map in-game.

## 9. Export

- **Export to**: your `CustomWIPLevels` folder (use *Detect*), or any folder.
- **Map format**: Info.dat v2.0.0 with v3.3.0 difficulty files (recommended), or Info.dat v2.1.0.
- **Also create a ZIP**: the ZIP is saved in the project's `exports` folder.
- **Overwrite**: if the map folder already exists you are asked first. The old folder is copied to the project's `backups`
  folder before it is replaced.
- After export, every written file is read back and checked. The **Result** box shows the files, the verification and
  any warnings that were exported anyway.
- **Open in ChroMapper**: launches ChroMapper if its path is set. ChroMapper cannot be told which map to open, so pick
  the song from its list, choose the difficulty and click *Edit Map*.

## 10. My Mapping Style

1. Choose *Tools → Build personal style profile from my maps…* and pick a folder that contains your own maps (searched
   recursively). The app measures these rates and compares them with neutral reference values:
   - diagonal, dot, horizontal and double note rates;
   - outer-lane and top-row usage;
   - same-hand, crossover and stream rates;
   - wide movement;
   - walls, arcs and chains per minute;
   - NPS by difficulty.
2. Save the profile (a JSON file), load it on *Mapping Configuration* and set **Style influence**. 0 % means no effect and
   100 % means the full measured bias.

This is transparent statistics, not machine learning. It nudges pattern choice and note placement; it does not copy
your maps.

## 11. Projects and files

```
<Project>/
  <name>.bmsproj            project (JSON, versioned)
  <name>.bmsproj.autosave   autosave (interval in Settings)
  cache/working.wav         decoded working copy
  cache/analysis.json       analysis cache (reused while the audio is unchanged)
  build/song.ogg            export audio
  backups/                  previous exports, copied before an overwrite
  exports/                  ZIPs
```

- *File → Duplicate project…* and *Save project as…* create an independent copy.

## 12. Keyboard shortcuts

| Shortcut | Action |
|---|---|
| Ctrl+G | Quick Generate |
| Ctrl+N | New project |
| Ctrl+O | Open project |
| Ctrl+S | Save project |
| Ctrl+E | Export page |
| Ctrl+Z / Ctrl+Y | Undo / Redo |
| F5 | Generate |
| F7 | Validate |
| Ctrl+, | Settings |
