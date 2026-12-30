#!/bin/bash
# Double-click to start Mac Hands. The first time, it sets everything up in
# this folder, after asking you. Safe to run again at any time.
set -euo pipefail
cd "$(dirname "$0")"

MODEL_URL="https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
MODEL_SHA="fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
MODEL="models/hand_landmarker.task"

stop() { echo; echo "Stopped: $1"; exit 1; }
model_ok() { [ -f "$1" ] && [ "$(shasum -a 256 "$1" | cut -d' ' -f1)" = "$MODEL_SHA" ]; }
python_ok() { .venv/bin/python -B -c 'import mediapipe, numpy' >/dev/null 2>&1; }

[ "$(uname -m)" = "arm64" ] || stop "Mac Hands needs an Apple silicon Mac (M1 or later)."
xcrun --find swiftc >/dev/null 2>&1 || stop "Apple's Command Line Tools are missing. Run: xcode-select --install"

if ! python_ok || ! model_ok "$MODEL"; then
  echo "Mac Hands needs to download, into this folder only:"
  echo "  - MediaPipe and its supporting packages (about 270 MB on disk)"
  echo "  - Google's hand model (8 MB)"
  read -r -p "Continue? [y/N] " answer
  case "$answer" in y|Y|yes|Yes) ;; *) stop "nothing was installed." ;; esac

  if ! python_ok; then
    python=""
    for v in 3.12 3.13 3.11 3.14; do
      if command -v "python$v" >/dev/null 2>&1; then python="$(command -v "python$v")"; break; fi
    done
    [ -n "$python" ] || stop "Python 3.12 is missing. Get it from python.org, then run this again."
    "$python" -m venv --clear .venv
    .venv/bin/python -m pip install --quiet --disable-pip-version-check --only-binary :all: -r requirements.txt
  fi
  if ! model_ok "$MODEL"; then
    mkdir -p models
    curl -fsS --max-time 120 -o "$MODEL.part" "$MODEL_URL"
    model_ok "$MODEL.part" || { rm -f "$MODEL.part"; stop "the hand model download did not match its checksum."; }
    mv "$MODEL.part" "$MODEL"
  fi
fi

src/app/build.sh
open "Mac Hands.app"
echo
echo "Mac Hands is running: look for the hand icon in the menu bar."
echo "Control+Option+H turns hands on and off. You can close this window."
