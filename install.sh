#!/bin/sh
# killclip installer for macOS and Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/sunysaurav/killclip/main/install.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/sunysaurav/killclip/main/install.sh | sh -s -- --vision
#
# Installs ffmpeg and tesseract (Homebrew or apt), uv, then killclip itself as a command-line tool with
# the GTA sound tagger. --vision also sets up the optional GTA vision model (Apple Silicon, about 21 GB).
# Run it again at any time to update. KILLCLIP_FROM installs from another source (a branch, a checkout).
set -eu

FROM="${KILLCLIP_FROM:-git+https://github.com/sunysaurav/killclip@main}"
VISION_MODEL="mlx-community/gemma-4-26B-A4B-it-qat-OptiQ-4bit"
KHOME="${KILLCLIP_HOME:-$HOME/.killclip}"
VISION=0
for arg in "$@"; do
  case "$arg" in
    --vision) VISION=1 ;;
    -h|--help) sed -n '2,10p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

say() { printf '\033[1;35m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
die() { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

# 1. ffmpeg and tesseract
missing=""
command -v ffmpeg >/dev/null 2>&1 || missing="$missing ffmpeg"
command -v tesseract >/dev/null 2>&1 || missing="$missing tesseract"
if [ -n "$missing" ]; then
  if command -v brew >/dev/null 2>&1; then
    say "Installing$missing with Homebrew"
    brew install $missing
  elif command -v apt-get >/dev/null 2>&1; then
    say "Installing$missing with apt (asks for your password)"
    sudo apt-get update -qq
    sudo apt-get install -y ffmpeg tesseract-ocr
  else
    die "killclip needs$missing. On a Mac install Homebrew first (https://brew.sh), then run this again."
  fi
fi

# 2. uv, which brings its own Python
if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (it manages Python for killclip)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  PATH="$HOME/.local/bin:$PATH"
  export PATH
fi

# 3. killclip, with the sound tagger GTA needs
say "Installing killclip from $FROM"
uv tool install --force --python 3.12 "killclip[sound] @ $FROM"
uv tool update-shell >/dev/null 2>&1 || true
BIN="$(uv tool dir --bin)"

# 4. optional: the vision model that labels GTA scenes and rates dialogue (Apple Silicon only)
if [ "$VISION" = 1 ]; then
  if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    die "--vision needs a Mac with Apple Silicon (it runs on MLX). Everything else is installed."
  fi
  say "Setting up the vision model in $KHOME/.venv-vlm (about 21 GB to download, once)"
  uv venv --allow-existing --python 3.12 "$KHOME/.venv-vlm"
  uv pip install --python "$KHOME/.venv-vlm/bin/python" "mlx-vlm==0.8.2"
  "$KHOME/.venv-vlm/bin/hf" download "$VISION_MODEL"
fi

say "Checking this machine"
"$BIN/killclip" doctor || true
echo
say "Done. Start it with:  killclip ui"
echo "    Put your recordings in ~/Documents/Videos/Recordings/<Game>/ and they show up in the Library."
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "    (open a new terminal first, so the killclip command is found)" ;;
esac
