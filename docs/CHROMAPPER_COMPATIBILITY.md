# ChroMapper Compatibility Report

## What is written

| File | Format | Notes |
|---|---|---|
| `Info.dat` | v2.0.0 (default) or v2.1.0 | `_songFilename: "song.ogg"`; `_coverImageFilename: "cover.png"` (or `.jpg`); `_songTimeOffset: 0`; `_environmentName: "DefaultEnvironment"`; `_difficultyRank` 1, 3, 5, 7 or 9; `_customData._editors` |
| `<Difficulty>Standard.dat` | beatmap v3.3.0 | See the field list below |
| `song.ogg` | OGG Vorbis (libvorbis q7, falling back to FFmpeg's native vorbis) | The offset is baked in: beat 0 is at 0.000 s |
| `cover.png` / `cover.jpg` | Embedded artwork, or a generated abstract cover | — |

**v3 fields written**

- `bpmEvents` (only for variable tempo)
- `rotationEvents: []`
- `colorNotes {b,x,y,c,d,a}`
- `bombNotes`
- `obstacles {b,x,y,d,w,h}`
- `sliders {c,b,x,y,d,mu,tb,tx,ty,tc,tmu,m}`
- `burstSliders {c,b,x,y,d,tb,tx,ty,sc,s}`
- `waypoints: []`
- `basicBeatmapEvents {b,et,i,f}`
- `colorBoostBeatmapEvents {b,o}`
- the three `light…EventBoxGroups` as `[]`
- `basicEventTypesWithKeywords: {"d": []}`
- `useNormalEventsAsCompatibleEvents: true`

## Why this combination

- **Difficulty files are v3.3.0**, because arcs (`sliders`) and chains (`burstSliders`) only exist in v3. v3 is the
  format ChroMapper edits natively for these objects.
- **Info.dat is v2**, because v2 Info is accepted by every ChroMapper release and every Beat Saber version that reads v3
  difficulties. v4 Info (Beat Saber 1.34+) is not written by default to avoid excluding older ChroMapper builds. The
  importer can *read* v4.
- **The offset is in the audio**, so `_songTimeOffset` is 0. That field is deprecated and treated inconsistently, which
  is why it is avoided.
- **Field names and values** were checked against the community documentation (the bsmg/wiki repository). Points that
  were verified:
  - crouch walls are `y=2, h=3` and full-height walls are `y=0, h=5`;
  - a chain head must coincide with a colour note, and `s=0` is invalid;
  - light values 0–12;
  - event types for DefaultEnvironment;
  - difficulty ranks.

## Verification status

| Check | Status |
|---|---|
| Files are valid JSON with the documented v3 / Info v2 fields | **Verified** (automated tests and post-export re-read) |
| Files re-read by our own v2/v3/v4 reader | **Verified** (every export) |
| Arc and chain endpoints attach to existing notes; walls within bounds | **Verified** (tests) |
| Audio sync: beat grid against the actual onsets in the exported `song.ogg` | **Verified**: phase error 0.01 ms; p90 onset distance 0.41 ms on the synthetic song |
| Paths with spaces and non-ASCII characters | **Verified** (tests and end-to-end CLI) |
| Map appears in ChroMapper's song list and opens in the editor | **Pending manual verification**: no ChroMapper installation was available in the development environment |
| Notes, walls, arcs, chains and lights display correctly in ChroMapper | **Pending manual verification** |
| Editing and saving in ChroMapper, then re-importing into BeatMap Studio | **Pending manual verification** (the reader supports ChroMapper's v3 output) |
| Plays in Beat Saber (PC) from CustomWIPLevels | **Pending manual verification** |
| ChroMapper / Beat Saber install auto-detection on Windows | Implemented (Steam `libraryfolders.vdf` and ChroMapper's `ChroMapperSettings.json`); **pending manual verification** on a real Windows install |

## Manual verification checklist

1. Export `samples/BeatMap Studio Demo Song`, or your own map, to `Beat Saber_Data\CustomWIPLevels`.
2. Start ChroMapper. The song should appear in the list. Open the **Expert** difficulty.
3. Check that the waveform's kicks line up with notes on whole beats. The first bar should be at 0.0 s.
4. Check that arcs, chains, walls and lighting are present (lights show on the event grid).
5. For the *Tempo Change Demo*, check that the BPM change at beat 41 appears in ChroMapper's BPM-change track.
6. Save in ChroMapper, then use *Import existing beatmap folder…* in BeatMap Studio. Note counts should match.
7. Play in Beat Saber with Practice mode.

Please record the results (ChroMapper version, Beat Saber version, pass or fail) in `DEVELOPMENT_PROGRESS.md`.
