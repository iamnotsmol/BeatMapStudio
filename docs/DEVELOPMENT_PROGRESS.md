# Development Progress – BeatMap Studio 0.9.0

*Last updated: 2026-12-03*

## Status summary

The full workflow works from the desktop UI and from the CLI:

```
import → convert → analyse → approve grid → configure → generate → preview/regenerate → validate/auto-fix → export
```

- **61 automated tests pass.**
- The ChroMapper and in-game checks are **pending manual verification**, because neither was available in the
  development environment.

## Completed features

| Area | Feature | State |
|---|---|---|
| Audio | Import MP3/WAV/M4A/FLAC/OGG/AAC by drag-drop or browse; original never modified | Done, tested |
| Audio | Tags and artwork extraction (ffprobe, mutagen and soundfile fallbacks); editable song info and preview time | Done, tested |
| Audio | Player: play, pause, stop, seek, volume, speed, loop, waveform | Done (UI smoke-tested; audio output not testable headless) |
| Audio | OGG conversion with sample-accurate offset baking, stream copy when possible, optional loudnorm, clipping and silence report, conversion summary | Done, tested |
| Analysis | Real-DSP BPM detection with candidates, half/double handling, confidence, overrides, tap tempo, re-analysis seeded with your BPM | Done, tested |
| Analysis | Variable-tempo map, manual BPM changes, metronome and onset preview, ms nudging | Done, tested |
| Analysis | Feature extraction, section detection, editable colour-coded sections (split, merge, re-detect, lock) | Done |
| Beat grid | Subdivisions 1/1–1/16 plus triplets, zoom, Approve Beat Grid | Done |
| Mapping | Styles: Dance/Flow, Balanced, Technical, Speed, Fitness, Custom (editable parameters) | Done, tested |
| Mapping | 16-pattern library with metadata; state-aware selection; music-to-pattern matching; repetition for repeated sections | Done |
| Mapping | Five difficulties and five density levels as independent parameters; NJS and offset auto or manual; stats | Done, tested |
| Mapping | Parity and flow engine with repair order direction → position → variation → hand swap → removal | Done, tested |
| Mapping | Walls (four levels), arcs and chains (separate intensities), lighting (six presets, reduced flashing, photosensitivity warning) | Done, tested |
| Mapping | My Mapping Style: statistical profile from your maps, influence slider | Done, tested |
| Preview | 2D timeline, playfield view, stats, section list | Done |
| Preview | Regenerate the whole map, a section, or notes/walls/arcs/lights only; locks; undo/redo; seeds; new variation | Done, tested |
| Validation | Technical, timing and gameplay checks; three severities; filters; jump to issue; Auto-Fix; export blocked on critical issues | Done, tested |
| Export | v3.3.0 difficulties with Info v2.0.0/2.1.0; folder or ZIP; backup before overwrite; overwrite confirmation; read-back verification | Done, tested |
| Export | Launch ChroMapper, open folder, instructions; Beat Saber and ChroMapper auto-detection | Done; detection **pending manual verification** on Windows |
| Projects | Save, reopen, duplicate, save as; versioned format with migration; autosave and recovery; analysis cache | Done, tested |
| Projects | Import an existing map folder (v2/v3/v4 reader) | Done |
| Infrastructure | Background workers with 11 named stages, progress and cancel | Done (UI tested) |
| Infrastructure | Quick Generate with a low-confidence stop and a summary with four actions | Done, tested |
| Infrastructure | CLI (`quick`, `analyze`, `validate`, `make-test-audio`) | Done |
| Packaging | PyInstaller spec (built and smoke-tested on Linux), Windows build script, Inno Setup installer script | Done; **the Windows build has not been run** |

## Pending / not implemented

- Bomb generation. The option is shown disabled.
- Non-Standard characteristics and V3 event-box lighting.
- **Manual verification** in ChroMapper and Beat Saber (see `CHROMAPPER_COMPATIBILITY.md`).
- A Windows build and install test; code signing.

## Known issues

- Half-time grooves (for example a 140 BPM half-time pattern) are reported at 70 BPM. They are flagged as
  octave-ambiguous, confidence is capped at 0.7, and 140 is offered as an alternative.
- Chains are rare on drum-machine audio, because they are placed on detected fills.
- In a freshly generated map, occasionally one warning-level parity or flow issue remains (for example one 90° change
  on Hard). Auto-Fix usually resolves it.
- With "Custom" lighting and flashes disabled, a few flash-type values can still come from accent events. Reduced
  flashing still applies.
- **Tempo estimate on real recordings with a slightly wandering tempo can be biased.** Seen on a real song: detected 139.10 BPM against ArrowVortex's 138.88, about a one-beat drift by the end. The variable-tempo detector only splits regions on changes of more than 4 % or more than 25 ms of residual, so 1–2 % wander is averaged into one constant tempo. Workaround: enter the BPM and offset manually, or add BPM changes. Fix planned: whole-song least-squares tempo fit and more sensitive tempo-change detection, validated on real audio.
- Downbeat and bar logic assume 4/4.
- The packaged build is large (about 630 MB on Linux).

## Key decisions

| Decision | Reason |
|---|---|
| Offset baked into `song.ogg`; `_songTimeOffset = 0` | The offset is applied exactly once, and ChroMapper and the game agree. Avoids the deprecated field. |
| Info v2 with beatmap v3.3.0 | v3 is required for arcs and chains; v2 Info works with the widest range of tools. |
| Own DSP with a harmonic comb, refined by librosa only for variable-tempo regions | Sub-millisecond accuracy on stable tempos; librosa's tracker alone was less precise. |
| Snapshot-based undo | Simple and correct across timing, sections and maps; projects are small. |
| Lower difficulties derived from higher | Keeps the choreography consistent across difficulties, as human mappers do. |
| Statistical style profile instead of ML | Transparent, quick to build, and works with a handful of maps. |
| PySide6 + pyqtgraph | Native-feeling, fast plotting of thousands of objects, LGPL. |
| No downloading of music; local only | Your requirement, and avoids copyright problems. |

## Test results (this build)

```
python -m pytest -q   →   61 passed
```

| Area | Tests |
|---|---|
| Timing | Conversions, variable tempo, serialisation, beat-0 rule, grid/quantise |
| Audio | Metadata (tagged MP3 in a non-ASCII path), clipping/silence, OGG shift applied exactly once (+0.317 s, −0.25 s, 0), invalid audio, missing FFmpeg, extensions |
| Analysis | 5 constant tempos (≤ 5 ms error asserted), leading silence/offset, 120→150 tempo change, structured song, result round-trip |
| Mapping | All 5 difficulties valid with 0 critical issues; difficulty and density monotonic and independent; notes on grid and onsets; seed determinism; parity and hand balance; autofix; walls; arcs and chains attachment; lighting and flash limit; section regeneration with locks; selective parts; derived difficulties; 5 styles; custom parameters |
| Export | v3 schema, bpmEvents, Info 2.0.0/2.1.0, unicode export round-trip with ZIP, overwrite and backup, critical blocks export, Windows-safe names |
| Projects | Save/reopen, cache invalidation, autosave recovery, duplicate, corrupt file |
| Pipeline | Quick Generate from MP3 → export → re-read → sync check (< 5 ms) and no double offset; low-confidence stop |
| Style profile | Build from exported maps, neutral at influence 0, measurably changes generation |
| UI | Every page renders a real project headless; lock and undo |

**Additional measurements made during development** (scripts not part of the suite):

- Analysis accuracy on 12 synthetic tracks:
  - beat error ≤ 0.4 ms for constant tempos;
  - 120→150 step detected exactly;
  - +6 % drift tracked within 13 ms.
- Generated Expert on the structured 128 BPM song:
  - about 420 notes, 2.85 average and 4.5 peak NPS;
  - left/right 211/209;
  - 0 validation issues;
  - generation takes about 0.1 s.
- End-to-end CLI run (MP3 in `Músic Földer`, Hard and Expert, export plus ZIP) took about 13 s. Exported `song.ogg`:
  - beat-phase error 0.01 ms;
  - p90 onset-to-grid distance 0.41 ms.
- UI end-to-end, headless:
  - Quick Generate, then lock a section, regenerate another section, new variation, undo/redo, validate, export,
    overwrite with backup, save and reopen;
  - the locked section stayed identical (121 notes).

## Compatibility

| Item | Status |
|---|---|
| Python | 3.10+ (developed on 3.13) |
| Libraries | PySide6 6.6+, numpy 1.26+/2.x, librosa 0.10+ |
| Operating systems | Developed and tested on Linux. Windows is the primary target; its code paths (CREATE_NO_WINDOW, APPDATA, Steam registry/VDF paths, reserved file names) are implemented but **not yet run on Windows** |
| ChroMapper and Beat Saber | See `CHROMAPPER_COMPATIBILITY.md` |

## Next priorities

1. Improve tempo estimation for real recordings with slight tempo wander (see Known issues); add a regression test with a synthetic wandering-tempo track.
2. Manual verification on Windows: build, install, ChroMapper open/edit/save, in-game play. Record the results here.
3. Fix anything else found in manual testing.
4. Bomb patterns (resets and dodges), with validation.
5. A time-signature setting (3/4, 6/8) for bars and sections.
6. Optional V3 event-box lighting.

## Roadmap

| Phase | Contents | State |
|---|---|---|
| 1 | Core: timing model, audio import/convert, BPM and offset analysis, project format | ✅ |
| 2 | Mapping engine: rhythm, patterns, parity, walls, arcs, chains, lighting; validator; exporter | ✅ |
| 3 | Desktop UI (7 pages), workers, undo, Quick Generate | ✅ |
| 4 | Tests, samples, packaging configuration, documentation, My Mapping Style | ✅ |
| 5 | Windows verification, ChroMapper/in-game verification, signing | ⏳ next (needs a Windows PC with ChroMapper and Beat Saber) |
| 6 | Bombs, other characteristics, odd metres, event-box lighting | Planned |

## Manual verification log

| Date | Tester | ChroMapper | Beat Saber | Result |
|---|---|---|---|---|
| 2026-12-03 | Project owner (Windows) | Used (version not recorded) | Viewed in ArcViewer | Ran from source on Windows: install, app start, Quick Generate, export and opening in ChroMapper all worked. **Sync issue on a real song:** a sped-up cover, about 139 BPM, with a slightly wandering tempo. Detected 139.099 BPM (constant); ArrowVortex reported 138.876 / 139.04. Notes started in sync and drifted by about one beat towards the end. Fixed manually by entering ArrowVortex's BPM 138.876 and first beat 143 ms on Beat Analysis. |
