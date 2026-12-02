# Where things live

One rule: **the repo holds code, channel art and each video's recipe; every video file lives in `~/Documents/Videos`.**

```
~/Documents/Videos/                  every video file (KILLCLIP_OUT moves it)
  Recordings/<Game>/                 raw PS5 captures, as the PS5 names them
  <Game>/<date> <title>/             one finished video: the .mp4, thumbnail.png, the IG cover
  <Game>/Kill clips/<recording>/     killclip cuts (kills.fcpxml / .edl beside them, shorts/, montage/)
  <Game>/Montages/                   beat-synced montages pooled from several recordings
```
Game folders: `GTA 6`, `Marvel Rivals`, `Battlefield 6` (`killclip/paths.py` GAME_FOLDERS).

```
video-yt/
  killclip/ tests/ configs/ calib/ models/   the app (in git)
  tools/        reusable scripts: resolve/ (the 9x16 button), vision/, OCR, harvesters
  docs/         plans and research; archive/ holds old context exports (not in git)
  brand/        channel art (not in git: the repo is public)
    logo/  banners/  bands/ (9x16 top bands + make_bands.py)  thumbnails/  photos/  game-art/  design-canvas/
  projects/     one folder per video's recipe: scripts, subtitles, thumbnail page (not in git)
    <date>-<name>/
  work/         scratch only, safe to empty: cache/, previews/, logs/, the UI's projects and jobs
```

| When | Where it goes | Set by |
|---|---|---|
| New PS5 recording | `Videos/Recordings/<Game>/` | you copy it in |
| Short from the 9x16 button | Deliver is pre-set to `Videos/<Game>/<date> <timeline name>/` | the button |
| Thumbnail or cover | the same folder as the video, `thumbnail.png` | made in `projects/<date>-<name>/` |
| killclip cut / UI cut | `Videos/<Game>/Kill clips/<recording>/` | `paths.clips_dir()` |
| killclip beatsync | `Videos/<Game>/Montages/` | `paths.game_dir()` |
| New logo, banner or band | `brand/...`; a new `brand/bands/band-N-*.png` shows up in the button by itself | |
| A video's own scripts and subtitles | `projects/<date>-<name>/` | |
| Frames, contact sheets, drafts, caches | `work/` | |
| Posting | upload from the video's folder; the tracker's "Video file" column gets the folder name | |
