# BeatMap Studio – Technical Documentation

## 1. Architecture

```
beatmap_studio/
  core/        timing.py (TimingModel), models.py (map objects), project.py, preferences.py, errors.py
  audio/       ffmpeg_tools, importer (probe/tags/artwork), convert (decode, quality, song.ogg),
               analysis (tempo/offset/features), structure (sections), metronome (preview render), synth (test audio)
  mapping/     config (settings/params), rhythm (event selection), patterns (library), choreo (hands/parity),
               flow (parity helpers), walls, arcs_chains, lighting, generator (orchestration), stats, style_profile
  validation/  validator (checks, repair_flow, autofix)
  export/      schema_v3 (beatmap v3 + Info v2), exporter (write/verify/zip/backup), map_reader (v2/v3/v4), chromapper
  pipeline.py  workflow steps shared by UI and CLI, with 11 named progress stages
  cli.py       command line
  ui/          PySide6 app: main_window, pages_a/b/c (7 pages), widgets (waveform, timeline, playfield),
               player (QtMultimedia), workers (QThread + cancel), context (shared state + snapshot undo), dialogs, theme
```

**Separation of concerns**

- The engine (`core`, `audio`, `mapping`, `validation`, `export`, `pipeline`) has no Qt dependency.
- The UI calls `pipeline` functions inside a `Worker` on a `QThread`.
- Progress is reported per real processing stage, and cancellation uses a `threading.Event` that is checked between
  steps.
- Completion is delivered to the GUI thread through queued signals.

## 2. Timing model (the single source of truth)

```
map_time   = source_time + audio_shift
beat 0     = map time 0 = start of song.ogg
tempo map  = [(beat, bpm), …]   (v3 bpmEvents semantics; piecewise-constant)
```

- `TimingModel.from_source_grid()` extends the detected grid backwards to the last beat at or before the start of the
  audio. That beat becomes beat 0, so `audio_shift = −(source time of that beat)`, which is ≥ 0.
- `export_ogg()` applies the shift sample-accurately:
  - **positive shift**: prepends silence with `adelay=<samples>S`;
  - **negative shift**: trims with `atrim=start_sample`.
- Info.dat `_songTimeOffset` is always 0.
- The analysis keeps source times, the project keeps the timing model, and exported objects keep beats. Nothing else
  stores offsets, so the shift is applied exactly once (this is tested).
- Subdivision 1/N means the beat is split into N parts. This is ChroMapper's precision convention.

## 3. Audio analysis (`audio/analysis.py`)

All of this is real DSP; there are no hard-coded or guessed values.

1. **Decode**: decode once to `working.wav`, then resample to 22 050 Hz mono for analysis.
2. **Onset strength**: spectral flux, hop 64 samples (2.9 ms), n_fft 512, computed in low, mid and high bands.
   - Peaks are picked adaptively.
   - Each onset time is refined in the time domain to the half-rise point of the attack, pooled in 1 ms bins of
     `win/SR` seconds.
3. **Tempo candidates**:
   - Autocorrelation of the onset envelope gives candidates.
   - Each candidate is refined with a harmonic comb: circular phase coherence of the onsets at 1×, 2× and 4× the beat
     rate.
   - If no peak falls in range, the search is extended to 15–70 BPM and the result folded into range.
4. **Octave choice**: metrical support (the share of onsets on the beat and half-beat), combined with a log-normal tempo
   prior centred on 128 BPM.
   - Doubling and halving rules handle very slow and very fast results.
   - When the octave is ambiguous, a warning is added and confidence is capped at 0.7.
   - Alternatives (½, 2, 3/2, 2/3) are always listed.
5. **Phase / first beat**:
   - Phase is estimated from the 2× harmonic, then disambiguated between beat and off-beat using low-band (kick) energy.
   - The BPM is snapped to a round value only if that changes the total drift over the song by less than 8 ms.
6. **Variable tempo**:
   - Local phase drift and local tempo are measured.
   - If the tempo is not stable, beats are tracked per region (librosa `beat_track`).
   - A continuous piecewise-linear hinge model is fitted to beat index against time.
   - The fit is converted into a `(beat, bpm)` tempo map.
7. **Downbeat**: kick energy and chroma change, measured over each of the 4 bar phases.
8. **Features**:
   - HPSS gives harmonic ratio and a vocal-band proxy.
   - Energy curves are computed overall and per band.
   - Checkerboard novelty on a 2 Hz feature matrix is used for structure.
9. **Confidence**: combines comb coherence, beat stability, octave ambiguity and onset coverage. Labels:
   ≥0.75 High, ≥0.5 Medium, otherwise Low.

The analysis cache is keyed by the working audio's hash and `ANALYSIS_ENGINE_VERSION`.

### Measured accuracy (synthetic ground truth; see DEVELOPMENT_PROGRESS.md)

| Test signal | Detected BPM | Beat error |
|---|---|---|
| 120, 95, 128, 174, 72, 110, 100 and 123.45 BPM | Exact | Max ≤ 0.4 ms |
| 120→150 BPM step change | Detected | — |
| Gradual +6 % tempo drift | Tracked | Max ≤ 13 ms |
| Half-time drum pattern at 140 BPM | 70 BPM, flagged as octave-ambiguous with 140 offered | — |

## 4. Structure detection (`audio/structure.py`)

1. Boundary candidates come from novelty peaks and energy jumps, snapped to bars and biased toward 4-bar phrases.
2. Sections must be at least 4 bars long; sections longer than 16 bars are split.
3. Sections are clustered by cosine similarity of their feature vectors (threshold 0.88) together with energy.
4. Labels are heuristic:
   - Intro and Outro by position;
   - Chorus/Drop for high-energy repeated clusters;
   - Verse for medium-energy repeated clusters;
   - Build-up and Pre-chorus only for short rising sections of 8 bars or fewer;
   - Breakdown and Bridge for low-energy sections.

## 5. Mapping engine

**Rhythm selection (`rhythm.py`)**

1. Onsets are quantised to the allowed subdivisions. Onsets more than 30 ms off the grid are ignored. A triplet must fit
   twice as well as a straight subdivision to be chosen.
2. Every beat receives a base pulse. Salience is a weighted mix of onset kind (kick, snare, melodic and so on) and metric
   position.
3. Each section gets a note budget:
   `base_nps(difficulty) × density factor × section factor × style multiplier`.
4. Shaping: build-ups ramp up, silence suppresses notes, and a seeded jitter adds variation.
5. **Repetition**: sections in the same cluster reuse the relative rhythm template of the first occurrence. When lower
   difficulties are generated in a set, they are thinned from the higher difficulty's events.
6. A rolling 2-second cap prevents density spikes.

**Patterns (`patterns.py`)**

- There are 16 patterns, each with metadata: hands, angle style, lanes, rows, complexity, tags, minimum gaps,
  difficulty range and suitable section energy.
- The patterns are:

  | | | | |
  |---|---|---|---|
  | alt_stream | diag_flow | pendulum | side_to_side |
  | sweep | wave | staircase | mirror_pair |
  | call_response | same_hand | double_hit | double_v |
  | crossover | burst | rest_dots | arc_transition |

**Choreography (`choreo.py`)**

- Per-hand state is tracked: position, last direction, parity and time.
- **Pattern choice**: a pattern must be feasible for the current state, gaps and settings. Feasible patterns are chosen
  by weighted random selection, where the weight is `style weight × personal preference`, with a penalty for repeating
  the last pattern.
- Sections in the same cluster reuse the same pattern sequence, with variations such as mirroring.

**Parity model (`flow.py`)**

- Downswings are forehand and upswings are backhand. Horizontal forehand cuts move inward.
- Each hand alternates forehand and backhand.
- Allowed deviation from a perfect reversal depends on time:

  | Gap since the hand's last note | Allowed deviation |
  |---|---|
  | < 0.55 s and < 1.5 beats | 45° |
  | ≥ 0.55 s or ≥ 1.5 beats | 90° |
  | ≥ 1.2 s or ≥ 3 beats | 180° (reset) |

- These thresholds follow the community parity guidance: 180° and 135° turns are fine, 90° turns are situational, and
  45° or 0° turns need a reset.

**Realisation**

1. Choose the hand, then the angle style. "flow" means a diagonal inward on the forehand and outward on the backhand.
2. Choose the lane and row.
3. Repair locally: try alternative directions, then fix vision blocks (centre cells of the middle row), reach and
   collisions.

**Global repair (`validator.repair_flow`)** fixes problems in this order:

1. direction
2. position
3. pattern variation
4. hand swap
5. note removal

It runs after generation, and on Auto-Fix. Locked sections are never edited.

**Walls (`walls.py`)**

- Wall types:
  - dodge walls in lane 1 or 2;
  - side walls in lane 0 or 3;
  - crouch walls (`y=2, h=3`), only in build-ups and only with a recovery gap afterwards.
- Rules:
  - a wall never blocks both centre lanes;
  - a crouch wall is never combined with a dodge wall;
  - a wall never overlaps a note in its lanes or rows.
- The rate depends on the wall level (Off, Minimal, Moderate or High), the style and the section energy.

**Arcs and chains (`arcs_chains.py`)**

- **Arcs** connect same-hand notes that are 1–4 beats apart (at least 0.55 s) in melodic passages. Head and tail attach
  to real notes.
- **Chains** form on fills. The head is a colour note. The tail runs along the cut direction and never crosses to the
  other hand's side. `sc` is at least 2 and `s` is 1.
- Easy and Normal never get chains.

**Lighting (`lighting.py`)**

- Vanilla basic events only, for DefaultEnvironment:
  - types 0–4 (lights);
  - types 8 and 9 (ring spin and zoom);
  - types 12 and 13 (laser speeds).
- Light values:

  | Value | Meaning |
  |---|---|
  | 0 | Off |
  | 1–4 | Blue: on, flash, fade, transition |
  | 5–8 | Red: on, flash, fade, transition |
  | 9–12 | White: on, flash, fade, transition |

- Presets set the accent density, whether flashes are used, laser speed range, ring spins and colour boost.
- Lighting follows sections, downbeats, kicks and snares, and energy.
- `limit_flashes` enforces at most 3 flashes per second, with groups at least 0.5 s apart, whenever reduced flashing
  is on.

**Regeneration (`generator.py`)**

- Each regeneration has a target region and a set of parts (`notes`, `walls`, `arcs`, `lights`).
- Objects outside the target and inside locked sections are kept as they are.
- Rhythm runs are split around kept notes, so a new pattern never collides with a kept one.
- Orphaned arcs and chains are dropped, and transitions are repaired with the target as the only editable area.

## 6. Validation (`validation/validator.py`)

| Category | Checks |
|---|---|
| Technical | grid bounds, colours, directions, duplicate notes, NaN/negative beats, objects after the end of the audio, wall dimensions and extent, arc and chain validity and attachment, light types, values and floats |
| Timing | BPM range, low confidence, drift, off-grid notes, notes in silence |
| Gameplay | parity, angle flow, speed (too fast for the hand), reach, hand-clap doubles, crossed doubles, crossover runs, vision blocks, density spikes, unavoidable walls, long crouch walls, early walls, recovery time, left/right imbalance, flashing rate |

Severities are critical, warning and suggestion. Export raises `ExportBlockedError` if any critical issue remains.

## 7. File formats written

- **`<Difficulty>Standard.dat`**: beatmap v3.3.0.
  - Object arrays: `colorNotes`, `bombNotes`, `obstacles`, `sliders`, `burstSliders`, `basicBeatmapEvents`,
    `colorBoostBeatmapEvents`.
  - `bpmEvents` is written only when the tempo is variable.
  - The event-box groups are written empty.
  - `basicEventTypesWithKeywords` is `{"d": []}` and `useNormalEventsAsCompatibleEvents` is `true`.
- **`Info.dat`**: v2.0.0, with v2.1.0 optional.
  - `_songTimeOffset` is 0.
  - `_difficultyRank` is 1, 3, 5, 7 or 9.
  - `_customData._editors` records BeatMap Studio.
- **Project `.bmsproj`**: JSON `{"format": "BeatMapStudioProject", "version": 1, …}`. `migrate()` upgrades older
  versions.

## 8. Extending

- **New pattern**: add a `Pattern` to `mapping/patterns.py` with its metadata, and optionally a weight in
  `STYLE_PARAMS`.
- **New style**: add a `StyleParams` entry to `mapping/config.py`.
- **New check**: add it in `validate()` with a unique `code`. If it can be fixed automatically, set `fixable` and
  handle it in `autofix`.
- **New lighting preset**: add it to `PRESETS` in `lighting.py`, and to `PHOTOSENSITIVE_PRESETS` if it flashes
  intensely.
