#!/bin/bash
# Installs VST into ~/video-tr and builds VST.app. Safe to run again: finished parts are skipped.
# Another folder:  VST_DIR=/path/to/folder bash install.sh
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DIR="${VST_DIR:-$HOME/video-tr}"
APP="${VST_APP:-$HOME/Applications/VST.app}"
PYTHON=3.11.18
MODEL=translategemma:12b

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

say "1/6  Checking this Mac"
[ "$(uname -s)-$(uname -m)" = "Darwin-arm64" ] || stop "VST needs a Mac with Apple silicon (M1 or newer)."
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || stop "VST needs macOS 14 or newer."
xcrun --find swiftc >/dev/null 2>&1 || stop "Apple's command line tools are missing. Run  xcode-select --install  and start this again."
[ "$(($(sysctl -n hw.memsize) / 1073741824))" -ge 16 ] || echo "Warning: less than 16 GB memory. Translating will probably fail or be very slow."
case "$DIR" in *[[:space:]]*) stop "The folder must not contain spaces: $DIR";; esac
mkdir -p "$DIR"; DIR="$(cd "$DIR" && pwd)"
[ "$SRC" != "$DIR" ] || stop "Please keep the downloaded source outside of $DIR."
if [ ! -e "$DIR/models/.complete" ]; then
  FREE="$(df -g "$DIR" | awk 'NR==2 {print $4}')"
  [ "$FREE" -ge 25 ] || stop "Not enough free space: 25 GB needed, $FREE GB free."
fi
if pgrep -u "$(id -u)" -f "VST\.app/Contents/MacOS/VST" >/dev/null; then stop "Please quit VST first."; fi

TMP="$(mktemp -d)"; OLLAMA_PID=""
trap '[ -z "$OLLAMA_PID" ] || kill "$OLLAMA_PID" 2>/dev/null || true; rm -rf "$TMP"' EXIT

# get <url> <sha256> <file>: download and refuse anything that is not exactly the expected file
get() {
  curl -fL --retry 3 --progress-bar -o "$3" "$1"
  echo "$2  $3" | shasum -a 256 -c - >/dev/null || stop "Checksum does not match: $1"
}

say "2/6  Copying the program to $DIR"
mkdir -p "$DIR/tools" "$DIR/models" "$DIR/projekte"
for d in app mac; do rsync -a --delete --exclude __pycache__ "$SRC/$d/" "$DIR/$d/"; done
cp "$SRC"/{app.lock,tts.lock,test.mp4,ANLEITUNG.txt} "$DIR/"

say "3/6  Tools (uv, ffmpeg, Ollama; about 270 MB)"
if [ ! -x "$DIR/tools/uv" ]; then
  get https://github.com/astral-sh/uv/releases/download/0.14.0/uv-aarch64-apple-darwin.tar.gz \
      9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1 "$TMP/uv.tgz"
  tar -xzf "$TMP/uv.tgz" -C "$TMP"; mv "$TMP"/uv-aarch64-apple-darwin/uv* "$DIR/tools/"
fi
mkdir -p "$DIR/tools/ffmpeg"
FF=https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1
for x in ffmpeg:1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1 \
         ffprobe:6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd; do
  n="${x%%:*}"
  [ ! -x "$DIR/tools/ffmpeg/$n" ] || continue
  get "$FF/$n.zip" "${x##*:}" "$TMP/$n.zip"
  unzip -qo "$TMP/$n.zip" "$n" -d "$TMP"; chmod +x "$TMP/$n"; mv "$TMP/$n" "$DIR/tools/ffmpeg/"
done
if [ ! -x "$DIR/tools/ollama/ollama" ]; then
  get https://github.com/ollama/ollama/releases/download/v0.40.26/ollama-darwin.tgz \
      9398294c675959cbe0e01aa87682dc01efd36a38d307eaa7ce1ba4bae040ab3c "$TMP/ollama.tgz"
  mkdir "$TMP/ollama"; tar -xzf "$TMP/ollama.tgz" -C "$TMP/ollama"
  rm -rf "$DIR/tools/ollama"; mv "$TMP/ollama" "$DIR/tools/ollama"
fi

say "4/6  Python packages (about 2.5 GB)"
UV="$DIR/tools/uv"
export UV_PYTHON_INSTALL_DIR="$DIR/python" UV_PYTHON_PREFERENCE=only-managed UV_CACHE_DIR="$DIR/.uv-cache"
"$UV" python install --no-bin "$PYTHON"
for e in app tts; do
  [ -x "$DIR/env-$e/bin/python" ] || "$UV" venv --python "$PYTHON" "$DIR/env-$e"
  # The lock files are complete, so no package may bring its own versions
  "$UV" pip install --python "$DIR/env-$e/bin/python" --no-deps -r "$DIR/$e.lock"
done
rm -rf "$UV_CACHE_DIR"

say "5/6  AI models (about 13 GB, this takes a while)"
if [ ! -e "$DIR/models/.complete" ]; then
  export HF_HOME="$DIR/models/hf" HF_HUB_DISABLE_TELEMETRY=1 PYTHONUTF8=1
  (cd "$DIR/app" && "$DIR/env-app/bin/python" -c "
from huggingface_hub import snapshot_download
from common import WHISPER_MODEL
snapshot_download(WHISPER_MODEL)")
  # Loading the voice once also fetches its small helper files
  "$DIR/env-tts/bin/python" -W ignore -c "
from chatterbox.mtl_tts import ChatterboxMultilingualTTS
ChatterboxMultilingualTTS.from_pretrained(device='cpu')"
  export OLLAMA_HOST=127.0.0.1:11999 OLLAMA_MODELS="$DIR/models/ollama"
  "$DIR/tools/ollama/ollama" serve >"$TMP/ollama.log" 2>&1 & OLLAMA_PID=$!
  for _ in $(seq 60); do curl -fs "http://$OLLAMA_HOST/api/version" >/dev/null && break; sleep 0.5; done
  "$DIR/tools/ollama/ollama" pull "$MODEL" || stop "The translation model could not be downloaded. Please run this again."
  kill "$OLLAMA_PID"; wait "$OLLAMA_PID" 2>/dev/null || true; OLLAMA_PID=""
  touch "$DIR/models/Spracherkennung.bereit" "$DIR/models/Stimme.bereit" "$DIR/models/.complete"
fi

say "6/6  Building VST.app"
bash "$DIR/mac/bauen.sh" "$APP"

say "Done. Open VST:  open \"$APP\""
echo "Check everything with a short test video:  $DIR/env-app/bin/python $DIR/app/selbsttest.py"
