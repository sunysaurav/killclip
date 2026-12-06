# Calibration and adding a game

## Your name in the kill feed (Marvel Rivals, Battlefield 6)

The shooters decide which kill-feed rows are yours by matching your in-game name. The banner and KILL-box
templates are universal and ship with killclip; the name template is yours, so cut it once per game from your
own footage. GTA needs none of this.

1. Set your in-game name: the UI's **Settings** page, or `player_name` in `~/.killclip/configs/<game>.json`.
2. Find a moment where your name shows in the kill feed, and dump frames around it with the HUD regions drawn:

   ```sh
   killclip --game marvel-rivals frames match.webm --at 123.4      # writes calib/frames/ in this folder
   ```

3. Cut your name out of one frame. Boxes are in calibration-size pixels (1080p for the bundled games):

   ```sh
   killclip --game marvel-rivals template match.webm --at 123.6 --box x0 y0 x1 y1 \
       --out ~/.killclip/calib/marvel-rivals/name.png
   ```

4. Check one moment: it prints the banner score, the feed rows and which one it took as yours.

   ```sh
   killclip --game marvel-rivals test match.webm --at 124.0
   ```

To validate a whole match, compare the detected count with your Final Hits on the end-of-match scoreboard.

## Adding a game

A new game is one module, `killclip/games/<game>.py`, plus `configs/<game>.json`. The module defines
`DEFAULTS`, `TEMPLATE_KEYS`, `regions(cfg)` and a `Detector` with `frame(t, crops)`, `flush()`, `events` and
`inspect(crops)`. A game that finds its moments some other way (GTA listens) defines
`candidates(video, cfg, info)` instead. An optional `make_refiner(cfg)` gives beat sync frame-exact kill
instants. The contract is in `killclip/games/__init__.py`.

Test detector changes on short cuts and single frames first (`tools/check_cases.py` runs short real cuts with
known kill counts); run whole recordings only at the end.
