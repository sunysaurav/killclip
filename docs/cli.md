# Command line

Everything the browser UI does is also a command. `killclip --help` and `killclip <command> --help` list every option.

## Quick start

```sh
killclip --game marvel-rivals detect match.webm               # -> events.json, events.csv
killclip cut --edl                                           # one clip per moment + kills.edl, in <Game>/Kill clips/<recording>/
killclip cut --fcpxml                                        # + kills.fcpxml, a marker per kill
killclip cut --vertical --out shorts                         # 9:16 centre-cropped versions, to a folder of your choice
killclip beatsync --events events.json --music track.mp3 --style freeze   # to <Game>/Montages/
```

`--game` picks `configs/<game>.json`: `gta`, `marvel-rivals`, `battlefield-6` (Battle Royale) or `battlefield-6-mp` (multiplayer). `KILLCLIP_GAME` and `KILLCLIP_PLAYER` set the game and your in-game name for a shell.

## Commands

| command | purpose |
|---|---|
| `ui` | the browser UI; `--port`, `--no-open` |
| `doctor` | check this machine has everything the tool needs, in one pasteable block |
| `probe` | resolution, frame rate, duration, HDR |
| `detect` | find the moments, write `events.json` and `events.csv` |
| `cut` | one clip per moment; `--vertical`, `--edl`, `--fcpxml`, `--pre`/`--post` windows, `--only` ids |
| `timeline` | `kills.fcpxml` for clips already cut: the clips end to end, a marker on every kill |
| `montage` | join clips with crossfades |
| `beatsync` | beat-synced montage from one or more events files |
| `captions` | read the game's own on-screen subtitles into an SRT |
| `short` | compose a finished 9:16 Short with a title and captions |
| `frames`, `template`, `test` | calibration: dump frames with the regions drawn, cut a template, inspect one moment ([calibration](calibration.md)) |

Global options: `--grade none|natural|vivid` (colour, see below), `-v` for debug output on the console. Every run writes a full log to `work/logs/`.

## GTA

```sh
killclip --game gta detect session.webm --out events.json   # moments from sound, subtitles and (optionally) the screen
killclip --game gta cut --events events.json               # one clip per moment, in GTA 6/Kill clips/
```

In `configs/gta.json`: `"dialogue": false` turns off the subtitle pass, `"scenes": false` the vision model,
`sound_threshold` (default 0.3) is how strong a sound must be to start a moment, and `sound_weights` says how
much each kind of sound counts. How it works: [how-it-works.md](how-it-works.md#gta-sound-subtitles-and-the-screen).

## Beat-synced montages

```sh
killclip beatsync --events events-a.json events-b.json --music track.mp3 --style punch --out montage.mp4
```

Each kill gets a slot of `--beats-per-kill` beats (default 4, one bar) and lands `--kill-at` of the way through it.

| style | into the kill | on the kill frame | after |
|---|---|---|---|
| `slowmo` (default) | slow motion, 0.5x | | fast, 1.5x |
| `clean` | 1x, the cut before it on a beat too | | 1x |
| `punch` | 1x | 8% zoom punch, eased out over 6 frames | 1x |
| `freeze` | rush in at 2x | white flash, frame held one beat | 1x |

- **Streaks**: kills within `--streak-gap` seconds (default 6) share a slot and land on consecutive beats. `--streak-gap 0` makes every kill solo.
- **Several recordings**: pass every events file. Overlapping recordings of the same play (a console saving overlapping clips) are found by the constant offset between their kill times and deduplicated. When the track is shorter than the kill list, streaks are kept first.
- **Placement**: `--music-start SECONDS` starts at the build-up before a drop; `--bpm` forces the tempo if the tracker picks half or double; `--pattern 0.75:1.25` overrides a style's speeds; `--effect none|punch|flash` mixes looks.

## Finished vertical Shorts

```sh
killclip --game gta captions clip.mp4                       # the game's own subtitles -> SRT
killclip --game gta short clip.mp4 --title "He said he could drive" \
    --panel-aspect 1.33 --out short.mp4                     # 1080x1920, ready to post
```

`short` composes the clip for Reels, TikTok or Shorts: the gameplay blurred and darkened as a background, the
clip centred, the title at the top and captions underneath, all clear of the platform's own buttons
(`--platform reels|tiktok|shorts|all|none`). `--panel-aspect 1.33` crops the gameplay's sides so it fills more
of the tall frame; leave it off to keep the whole 16:9 scene.

Captions come from the **game's own on-screen subtitles**, read with OCR, not from transcribing the audio.
Game dialogue sits under engine noise and music; on one GTA clip Whisper heard "It's been a lot gabbing on the
shelf with no rusty" where the game's caption read "It's been a lot, yeah, we got to chill, no Rusty". Set
`caption_region` in the game's config to the strip the game prints dialogue in. `--srt` uses your own file,
`--no-captions` none.

## Editing in DaVinci Resolve

`cut --fcpxml` (or `timeline` for clips you already cut) writes `kills.fcpxml`: the clips end to end on one
timeline, with a marker on every kill named after its banner (KO, DOUBLE … PENTA) or, for GTA, the sound that
made the moment. In Resolve, free version included: **File → Import → Timeline**, pick the file. The UI's
*Cut kept clips* writes one too. The timeline points at the cut MP4s, not the recording, because Resolve cannot
read the console's WebM. Clips cut with `--grade none` keep their HDR tags; if they look washed out, set the
project to *DaVinci YRGB Color Managed*, or cut with `--grade natural` for SDR.

## Colour

Console recordings are HDR (10-bit PQ, BT.2020). With the default `--grade none` every output keeps the pixels
as recorded and carries the HDR tags, so macOS, iOS and YouTube show it the way the game looked.
`--grade natural` tone-maps to SDR through a generated 3D LUT for players that cannot show HDR; `--grade vivid`
adds saturation on top. The UI never changes colour: everything it cuts is as recorded.

## Encoding and decoding

Both run in software, and that is the fast path rather than a fallback. Measured on an M5 Pro, per 5 seconds of
4K for encoding and 30 seconds at the detector's own 5 fps for decoding:

| operation | hardware | software |
|---|---|---|
| encode 4K | `h264_videotoolbox` 40M, 4.30 s | `libx264 veryfast crf 20`, **2.32 s** |
| decode 4K VP9 | `-hwaccel videotoolbox`, 9.93 s | **3.68 s** |
| decode 1080p H.264 | `-hwaccel videotoolbox`, 6.01 s | **0.96 s** |

The chip has no VP9 decoder, and for H.264 moving frames out of the media engine into system memory costs more
than decoding them across every core. `--encoder` / `KILLCLIP_ENCODER` and `KILLCLIP_HWACCEL` exist for anyone
who wants the hardware path back; neither is the default. `killclip doctor` shows what was chosen and why.

## Folders and environment variables

| variable | default | what |
|---|---|---|
| `KILLCLIP_OUT` | `~/Documents/Videos` | every video: recordings in `Recordings/<Game>/`, clips in `<Game>/Kill clips/<recording>/`, montages in `<Game>/Montages/` |
| `KILLCLIP_VIDEOS` | `<KILLCLIP_OUT>/Recordings` | where the UI's Library looks for recordings |
| `KILLCLIP_HOME` | `~/.killclip` (a checkout uses itself) | configs, templates, models, the vision model's Python, and `work/` |
| `KILLCLIP_WORK` | `<home>/work` | scratch: UI projects, jobs, caches, run logs; safe to empty |
| `KILLCLIP_GAME`, `KILLCLIP_PLAYER` | `marvel-rivals`, the config's | game and in-game name for the command line |
| `KILLCLIP_ENCODER`, `KILLCLIP_HWACCEL` | software | force a hardware encoder or decoder |
| `KILLCLIP_VLM_PYTHON` | `<home>/.venv-vlm/bin/python` | the Python that runs the GTA vision model |
| `KILLCLIP_TMP`, `KILLCLIP_KEEP_TEMP` | system temp | where renders work, and keep their files for debugging |
| `KILLCLIP_LOG_DIR` | `<work>/logs` | run logs |

The UI's Settings page stores the input and output folders and your name per game in `work/settings.json`;
`KILLCLIP_VIDEOS` and `KILLCLIP_OUT` win when set.
