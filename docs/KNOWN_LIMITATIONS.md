# Known Limitations

These are stated plainly so you know what to expect.

## Mapping quality

- **The output is a starting point, not a finished map.** The engine follows the music, keeps parity and uses
  musically motivated patterns. It does not understand the music the way a human mapper does: lyrics, the meaning of a
  phrase, or long-range "story". Plan on editing in ChroMapper and playtesting.
- **"Estimated difficulty" and "intensity" are heuristics** (NPS, pattern speed and movement). They are not ScoreSaber or
  BeatLeader star ratings.
- **Automated validation is not playtesting.** Comfort, readability at your NJS, and whether a pattern *feels* good can
  only be judged in-game.
- **Bombs are not generated.** The option is shown disabled and labelled as such. Imported maps keep their bombs.
- **Only the Standard characteristic is generated.** One Saber, No Arrows, 360° and 90° are not generated. Imported maps
  load only their Standard difficulties.
- **Lighting is vanilla basic events for DefaultEnvironment.**
  - There is no V3 group lighting (event boxes) and no Chroma.
  - Other environments still play the basic events, but the result may look different.
- **My Mapping Style** is a statistical bias (rates and pattern preferences), not a learned model. It cannot reproduce
  signature patterns.

## Audio analysis

- **Octave ambiguity.** Half-time grooves can be detected at half or double the felt tempo. The app warns you, caps the
  confidence and offers the alternatives, but it cannot know which feel you want. Check and use ÷2 / ×2.
- **Odd metres.** Downbeat detection assumes 4 beats per bar. 3/4 and 6/8 songs get a correct beat grid, but bar
  lines, sections and some patterns are 4-based.
- **Rubato, live recordings and songs without percussion** have lower timing confidence. Expect to adjust BPM
  changes manually.
- **Section labels are estimates** from energy, repetition and position, not from lyrics or chords.
- **Swing:** triplet placement only happens where the onsets clearly fit triplets better.

## Integration

- **ChroMapper cannot be told which map to open.** "Open in ChroMapper" starts the app; you then pick the song from its
  list. No documented command-line option for this was found.
- **The ChroMapper integration and in-game playback have not been verified by us on a real installation.** See
  `CHROMAPPER_COMPATIBILITY.md`; that verification is pending manual testing.
- **Windows packaging:**
  - The installer script and PyInstaller spec are provided, but a Windows build and install could not be run in our
    Linux build environment.
  - The PyInstaller spec was built and smoke-tested on Linux (the CLI analysis ran and the GUI started).
  - Builds are not code-signed, so expect SmartScreen warnings.
  - The packaged folder is large (about 600 MB on Linux, mostly Qt and LLVM/numba).
- **Audio playback** uses QtMultimedia and the default output device. There is no ASIO or WASAPI-exclusive support and
  no latency calibration.

## Not implemented yet (roadmap)

- Bomb patterns (reset and dodge bombs)
- Other characteristics (One Saber, No Arrows, Lawless)
- V3 event-box lighting and per-environment presets
- Direct note editing in the Preview. Editing is done in ChroMapper by design.
- A full Windows build verification pass and code signing
