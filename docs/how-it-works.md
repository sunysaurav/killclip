# How it works

Console recordings (PlayStation, Xbox) carry no game events, only pixels and sound. killclip finds the moments
the way you would: it reads the HUD, listens, reads the subtitles and, for GTA, looks at the screen. Then it
cuts. Everything runs on your machine; nothing is uploaded.

```
recording ──► one decode pass ──► game module ──► events ──► moments (clip in/out) ──► score & rank ──► cut / Short / montage
                                  (killclip/games/<game>.py)                                (UI: keep, drop, trim, merge)
```

The shared pipeline (`killclip/detect.py`) never changes when a game is added: each game is one module that
turns frames, audio or subtitles into events.

## Shooters: the kill feed

| game | trigger | ownership |
|---|---|---|
| Marvel Rivals | the gold banner emblem, identical for KO, DOUBLE!, TRIPLE!, QUAD!, PENTA!, HEXA! | the newest kill-feed row with your name: name on the left is a kill, name on the right is your death (the kill-cam) |
| Battlefield 6, Battle Royale | the grey **KILL** box in the score panel, scored against a KILL CONFIRMED look-alike | the personal kill counter next to the skull icon, read as a tally |
| Battlefield 6, multiplayer | the kill feed itself | a row `> you  weapon  victim`, tracked by position: rows enter at the bottom and only move up, so a row no tracked row explains is a new kill |

Everything is template matching on small grayscale crops of the HUD, at 5 frames a second. Recordings larger
than the templates (4K against 1080p) are scanned at the calibration size. About 3 minutes for a 12-minute 4K
match. For beat sync each kill is then re-read at the recording's full frame rate, so the beat lands on the
banner's first frame.

Validated against the games' own numbers (end-of-match scoreboards): **90 of 93 kills** across four Marvel
Rivals matches with no false positives; **49 of 50** in a Battlefield multiplayer match.

## GTA: sound, subtitles and the screen

GTA prints no kill feed: its HUD shows *state* (a wanted level, a mission banner), not events. So
`--game gta` combines three signals.

1. **Sound.** An AudioSet sound tagger (PANNs MobileNetV1) scores every second for gunfire, explosions,
   crashes, sirens and screams; the peaks become moments. An hour of audio takes well under a minute.
   Scoring is relative: raw tagger probabilities on game audio are small (in one recording gunfire never
   passed 0.27), so each sound is measured against its own usual level in that recording, with a floor so a
   quiet session cannot promote its loudest footstep.
2. **Subtitles.** The game's own subtitles are read across the whole recording (one sample a second, eight at a
   time: about 5.5 minutes an hour of 4K). OCR junk and HUD text are dropped, and every conversation becomes a
   moment whose in and out sit on whole lines (`killclip/dialogue.py`). Gunfire during an argument joins the
   argument; a shout during a chase joins the chase. On a 55-minute recording this found 43 conversations where
   sound alone found none in twelve minutes of cutscenes.
3. **The screen (optional, Apple Silicon).** A frame every 5 seconds, 16 to a sprite, read by a local vision
   model, Gemma 4 26B-A4B on MLX (`killclip/scenes.py`), as gameplay, cutscene, menu, map, phone, loading or
   WASTED/BUSTED, plus a few words on what happens. A WASTED screen becomes a moment of the 20 seconds that led
   to it, so the shootout and its death are one clip. The same model reads each conversation's subtitles and
   rates it 1-10 as a Short. It adds about 6 minutes an hour (about 12 minutes in all for an hour of 4K). With
   no vision model the step is skipped and the score uses everything else.

## The virality score

Every GTA moment gets a 0-100 score with its reasons, and the UI lists moments best first
(`killclip/virality.py`). Seven parts, each 0-1, are weighted and summed, then multiplied by penalties:

| part | weight | what raises it |
|---|---|---|
| action | 22% | sustained gunfire, explosions or sirens (a lone crash counts little); WASTED |
| dialogue | 21% | how many lines, how dense, insults, swearing or flirting, short quotable lines |
| wit | 14% | the vision model's 1-10 rating of the lines (with no model, this weight goes to dialogue) |
| payoff | 13% | it ends on something: WASTED or BUSTED, a punchy last line, the action peaking at the end |
| pacing | 13% | 15-60 seconds is best; very short or very long clips lose |
| story | 9% | a cutscene |
| hook | 8% | a sharp line in the first 4 seconds, or the action starting at once |

| penalty | factor |
|---|---|
| mostly menus, map or loading screens | x0.15 |
| partly menus or map | x0.6 |
| only crash, scream or engine noise | x0.5 |
| mostly the phone, no lines | x0.5 |
| hard-to-read subtitles | x0.7 |

The weights were set by hand against answer keys. On three recordings (one reviewed blind), good moments in
the top 10:

| what detection uses | good moments in the top 10 |
|---|---|
| sound only | 6 of 28 |
| + subtitles | 17 of 28 |
| + screen labels and score | 19 of 28 |
| + the model's rating of the lines | **21 of 28** |

A vision model's opinion of the *pictures* is not used: in testing every model rated the pause map a 6 or more.
Its rating of the *lines* is.

## Beat sync

The tracker assumes a constant tempo, which suits montage music: the tempo comes from the autocorrelation of the
onset curve, then the exact tempo and phase whose rigid grid sits on the strongest onsets, with no per-beat
snapping. Each kill gets a slot of beats and lands at a fixed point in it; streaks land on consecutive beats.
Options are in [cli.md](cli.md#beat-synced-montages).

## HDR

Console recordings are 10-bit PQ HDR. Outputs keep the recorded picture and its HDR tags by default.
Thumbnails and filmstrips in the UI are tone-mapped previews, because browsers cannot show 10-bit HDR
faithfully; nothing written to the output folder is graded unless you ask for it on the command line.
