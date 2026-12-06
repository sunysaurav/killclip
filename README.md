<div align="center">

# Killclip

**Turn hours of raw console gameplay into the moments worth posting. Locally, for free.**

Drop in your PlayStation or Xbox recordings. Killclip finds the kills, the shootouts, the funniest
conversations and the WASTED screens, ranks them, and cuts clips, vertical Shorts, editor timelines and
beat-synced montages.

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Runs locally](https://img.shields.io/badge/cloud-none-brightgreen)

![A GTA 6 recording's moments, best first, each with its score and reasons](docs/images/recording.jpg)

</div>

## Contents

[Features](#features) · [Supported games](#supported-games) · [Install](#install) ·
[Use it in five steps](#use-it-in-five-steps) · [Where your files go](#where-your-files-go) ·
[Command line](#command-line) · [How it works](#how-it-works) · [Troubleshooting](#troubleshooting) ·
[Update or uninstall](#update-or-uninstall) · [Development](#development) · [License](#license)

## Features

- **Finds the moments for you.** Kill banners and kill feeds in shooters; gunfire, explosions, sirens,
  conversations and WASTED screens in GTA.
- **Ranks them.** Every GTA moment gets a 0-100 virality score with plain reasons ("10 lines of dialogue,
  sharp · sustained gunfire · ends on WASTED"), best first.
- **Browser studio, no editing skills needed.** Keep or drop moments, trim in and out on a strip of the whole
  recording, merge a mission into one clip, cut everything you kept in one click.
- **Ready to post.** 9:16 Shorts with a title and the game's own subtitles as captions, placed clear of the
  platform's buttons.
- **Beat-synced montages.** Every kill lands on a beat of your track, streaks on consecutive beats.
- **Editor friendly.** A DaVinci Resolve or Premiere timeline (FCPXML, EDL) with a marker on every kill.
- **Your colours, untouched.** HDR recordings stay HDR; clips are cut exactly as recorded.
- **Private and free.** No cloud, no account, no per-clip cost. Every model runs on your machine.

## Supported games

| game | how moments are found | setup |
|---|---|---|
| **GTA 6** | sound (gunfire, explosions, sirens, crashes), the game's subtitles, and optionally the screen (WASTED, cutscenes, map) read by a local vision model | none |
| **Marvel Rivals** | the KO / DOUBLE / TRIPLE … banner and your row in the kill feed | your in-game name, once ([calibration](docs/calibration.md)) |
| **Battlefield 6** (Battle Royale, multiplayer) | the KILL box, your kill counter, your row in the kill feed | your in-game name, once ([calibration](docs/calibration.md)) |

New games are one Python module each ([adding a game](docs/calibration.md#adding-a-game)).

## Install

### One line (macOS or Linux)

Open **Terminal** and paste:

```sh
curl -fsSL https://raw.githubusercontent.com/sunysaurav/killclip/main/install.sh | sh
```

It installs everything killclip needs and checks the machine at the end:

- **ffmpeg** and **tesseract** with Homebrew (or apt on Linux). On a Mac without Homebrew, install it first
  from [brew.sh](https://brew.sh).
- **uv**, which brings its own Python, so you don't need one.
- **killclip** itself, with the sound model for GTA. About 850 MB, mostly PyTorch.

Run the same line again any time to update.

### Optional: the GTA vision model (Apple Silicon)

On a Mac with Apple Silicon, killclip can also *look* at GTA recordings: it spots WASTED screens, cutscenes
and the pause map, and rates every conversation for the virality score. It is a one-time 21 GB download and
wants plenty of memory (tested on 48 GB).

```sh
curl -fsSL https://raw.githubusercontent.com/sunysaurav/killclip/main/install.sh | sh -s -- --vision
```

Without it GTA detection still works, from the sound and the subtitles.

### Other ways to install

```sh
uv tool install "killclip[sound] @ git+https://github.com/sunysaurav/killclip"     # with uv
pipx install "killclip[sound] @ git+https://github.com/sunysaurav/killclip"        # with pipx
```

You need `ffmpeg` and `tesseract` on the PATH (`brew install ffmpeg tesseract`). Leave out `[sound]` if you
only play Marvel Rivals or Battlefield.

Tested on macOS with Apple Silicon. Linux should work (the installer uses apt) but is less tested. Windows is
not supported.

## Use it in five steps

**1. Put your recordings in one folder.** Copy them from the console (USB stick or the PlayStation App) into
`~/Documents/Videos/Recordings/`. A folder per game helps (`GTA 6`, `Marvel Rivals`, `Battlefield 6`), but
PlayStation file names are recognised too.

**2. Start the studio.**

```sh
killclip ui
```

Your browser opens on the Library: every recording, its game, length and status.

![The Library: every recording, its game, length and status](docs/images/library.jpg)

**3. Detect.** Click **Detect** on a recording, check the game, click **Start detect**. It runs in the
background; a toast tells you when it is done. GTA takes about 12 minutes per hour of 4K footage (about 6 without
the vision model); a 12-minute Marvel Rivals match takes about 3.

![The Detect panel](docs/images/detect.jpg)

**4. Pick your moments.** Click **Open**. Moments are listed best first, each with its score and why. Click
**Drop** on the ones you don't want, or **Trim** to move the in and out points: drag the pink handles on the
strip of the whole recording, or press I and O while it plays. Tick two or more moments to merge a mission
into one clip.

![Trim: in and out handles on a strip of the whole recording](docs/images/trim.jpg)

**5. Cut.** Click **Cut kept clips**. The clips land in `~/Documents/Videos/<Game>/Kill clips/<recording>/`,
with a timeline for DaVinci Resolve beside them. From there:

- **Short** turns a clip into a 9:16 vertical with a title and the game's captions, ready for Shorts, Reels
  or TikTok.
- **Montage** cuts your kept kills on the beat of a music track. *Plan* shows which kill lands on which beat
  before anything is rendered.
- **Exports** lists everything you have made, playable, with Reveal in Finder.

![Short: a 9:16 preview with the platform's buttons shaded](docs/images/short.jpg)

Every job (detect, cut, Short, montage) appears on the **Jobs** page with its progress and log. A failed job
says what went wrong and how to fix it, with a Retry button.

## Where your files go

| what | where |
|---|---|
| your recordings | `~/Documents/Videos/Recordings/` (change it in Settings) |
| clips | `~/Documents/Videos/<Game>/Kill clips/<recording>/` |
| Shorts | `~/Documents/Videos/<Game>/Kill clips/<recording>/shorts/` |
| montages | `~/Documents/Videos/<Game>/Montages/` |
| settings, game configs, templates, models | `~/.killclip/` |
| detection results, thumbnails, job logs | `~/.killclip/work/` (scratch, safe to empty) |

Killclip never changes or moves your recordings. Delete in Exports moves a file to the Trash after you confirm.

## Command line

Everything the studio does is also a command, for scripts and batch runs:

```sh
killclip --game gta detect session.webm          # find the moments -> events.json
killclip --game gta cut --events events.json     # cut one clip per moment
killclip beatsync --events events.json --music track.mp3 --style punch
killclip doctor                                  # check this machine
```

Full reference, montage styles, Shorts, Resolve, colour and environment variables: [docs/cli.md](docs/cli.md).

## How it works

Console recordings carry no game events, only pixels and sound. For shooters, killclip reads the HUD the way
you do: template matching on the kill banner and the kill feed, at 5 frames a second, deciding which rows are
yours (90 of 93 kills across four Marvel Rivals matches, no false positives). For GTA, which has no kill feed,
it combines a sound tagger, OCR of the game's own subtitles and, optionally, a local vision model, then scores
every moment for how well it would work as a Short. On three recordings, that put 21 of 28 hand-picked good
moments in the top 10; sound alone managed 6.

Details, numbers and the scoring formula: [docs/how-it-works.md](docs/how-it-works.md).

## Troubleshooting

Start with:

```sh
killclip doctor
```

It checks ffmpeg, tesseract, fonts, the game configs, the GTA sound and vision models, and prints one block
you can paste into an issue.

| problem | fix |
|---|---|
| `killclip: command not found` right after installing | open a new Terminal window |
| a recording doesn't show in the Library | it must be under the input folder (Settings), as `.mp4`, `.webm`, `.mkv`, `.mov`, `.m4v` or `.avi`; click Rescan |
| Marvel Rivals or Battlefield finds no kills | set your in-game name in Settings and cut your name template ([calibration](docs/calibration.md)) |
| GTA moments have no WASTED or cutscene labels | the vision model is optional: `killclip doctor` says whether it is set up |
| clips look washed out in an editor | they are HDR; set the project to colour managed, or cut with `--grade natural` ([colour](docs/cli.md#colour)) |
| a job failed | open it on the Jobs page: the error, a hint, the traceback and the full log are there |

## Update or uninstall

```sh
curl -fsSL https://raw.githubusercontent.com/sunysaurav/killclip/main/install.sh | sh   # update
uv tool uninstall killclip && rm -rf ~/.killclip                                       # uninstall
```

Uninstalling leaves your videos in `~/Documents/Videos` alone. The vision model sits in the Hugging Face cache
(`~/.cache/huggingface/hub`); delete its folder there to free the 21 GB.

## Development

```sh
git clone https://github.com/sunysaurav/killclip && cd killclip
uv venv && uv pip install -e '.[sound]'
bin/killclip ui                      # runs from the checkout, which is its own home (configs/, calib/, work/)
```

For the vision model from a checkout: `uv venv -p 3.12 .venv-vlm && uv pip install -p .venv-vlm/bin/python
mlx-vlm==0.8.2`, then download `mlx-community/gemma-4-26B-A4B-it-qat-OptiQ-4bit` with `.venv-vlm/bin/hf download`.

Tests need no recordings:

```sh
.venv/bin/python tests/test_pipeline.py    # synthetic clip: detection, cutting, montage, EDL
.venv/bin/python tests/test_web.py         # the studio's server: real jobs, event stream, trim, plan, montage
.venv/bin/python tests/test_dialogue.py    # GTA subtitles: junk filter, conversations, moments
.venv/bin/python tests/test_scenes.py      # scene labels, WASTED moments, the virality score (no model needed)
.venv/bin/python tools/check_cases.py      # short real cuts with known kill counts
```

```
killclip/          the pipeline: media, detect, feed, dialogue, scenes, virality, cut, beatsync, short, cli
killclip/games/    one module per game
killclip/web/      the studio: stdlib HTTP server, job runner, static pages, no build step
configs/           one JSON per game or HUD mode
calib/             HUD templates cut from real frames
docs/              how it works, command line, calibration
tools/             calibration harvesters, the case suite, OCR and VLM bake-off scripts
tests/             synthetic-clip pipeline, web, dialogue and scoring tests
install.sh         the one-line installer
```

The studio listens on localhost only and refuses other hosts and cross-site requests. Each job runs in its
own process and survives a restart.

## Roadmap

- Show only the strongest moments by default, and join moments that touch
- Learn the virality score's weights from the moments you keep and drop
- Automatic name-template calibration from a first recording
- More games

## License

MIT for the code. See [LICENSE](LICENSE).

Bundled third-party assets, each under its own licence and shipped unmodified:

- **Anton** (titles) and **Liberation Sans** (captions), SIL Open Font License 1.1, licences in
  `killclip/assets/fonts/`.
- **AudioSet** class list, CC BY 4.0, Google.
- **PANNs** MobileNetV1 sound tagger: code adapted from Kong et al. (MIT), weights downloaded on first use from
  Zenodo record 3987831 under CC BY 4.0.
- **Gemma 4** (optional vision model), downloaded by the installer from Hugging Face under its own licence.

Game names and footage belong to their publishers. Killclip is not affiliated with Rockstar Games, NetEase or
Electronic Arts.
