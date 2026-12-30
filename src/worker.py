"""Finds the hand in each camera frame and answers with moves and clicks.

Mac Hands.app starts this with no network access and sends frames through a
pipe. Frames live in memory only; nothing here writes a picture anywhere.

In (stdin), little-endian:
  b"S" + 2 doubles: screen width, height      hands turned on
  b"F" + 3 doubles: time, cursor x, cursor y  + WIDTH*HEIGHT*4 bytes of BGRA
Out (stdout), one line per message:
  "ready" once
  to S: "speak=0|1 hud=0|1 problem=<text or nothing>"
  to F: "ok", then any of ";move x y", ";down x y clicks", ";drag x y", ";up x y",
        ";right x y", ";scroll n", ";key name", ";mode name", and
        ";hand x y x y ..." (21 points per hand, measured from the cursor)
"""

import os
import struct
import sys
import time
import tomllib
import types
from pathlib import Path

# Keep stdout for our answers only; anything a library prints goes to the log.
answers = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)

# MediaPipe loads matplotlib for drawing pictures of hands. We never draw any,
# and matplotlib refuses to start in a process that cannot write files.
plots = types.ModuleType("matplotlib")
plots.pyplot = types.ModuleType("matplotlib.pyplot")
sys.modules.update({"matplotlib": plots, "matplotlib.pyplot": plots.pyplot})

import numpy as np  # noqa: E402
import mediapipe as mp  # noqa: E402
from mediapipe.tasks.python import BaseOptions, vision  # noqa: E402

from gestures import INDEX_TIP, HandMouse, Settings, hand_size  # noqa: E402

WIDTH, HEIGHT = 640, 360
ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "hand_landmarker.task"
SETTINGS = ROOT / "settings.toml"
DRAWN_HAND = 105   # screen points from wrist to middle knuckle
LOGGED = {"right": "right-click", "key": "gesture"}


def log(text):
    now = time.time()
    print(time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now * 10) % 10}", text, file=sys.stderr, flush=True)


def load_settings():
    try:
        return Settings.from_dict(tomllib.loads(SETTINGS.read_text()))
    except FileNotFoundError:
        return Settings(), ["settings.toml is missing, using defaults"]
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        return Settings(), [f"settings.toml has a typo ({e}), using defaults"]


def make_tracker(settings):
    c = settings.hand_confidence
    return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2 if settings.extra_gestures else 1,
        min_hand_detection_confidence=c,
        min_hand_presence_confidence=c,
        min_tracking_confidence=c,
    ))


def drawing(hands):
    """The hands as line points around the cursor, mirrored like the cursor."""
    aspect, out = WIDTH / HEIGHT, []
    x0, y0 = hands[0][INDEX_TIP]
    scale = DRAWN_HAND / hand_size(hands[0], aspect)
    for hand in hands:
        for x, y in hand:
            out += (f"{(x0 - x) * aspect * scale:.0f}", f"{(y - y0) * scale:.0f}")
    return ";hand " + " ".join(out)


def read_exactly(stream, size):
    data = stream.read(size)
    return data if data is not None and len(data) == size else None


def main():
    stdin = sys.stdin.buffer
    settings, _ = load_settings()
    tracker = make_tracker(settings)
    hand, mode = None, "point"
    last_ms = 0
    clicks = frames = seen = 0
    started = time.monotonic()
    print("ready", file=answers)

    while (kind := stdin.read(1)):
        if kind == b"S":
            if hand:
                log(f"last time: {clicks} clicks in total")
            head = read_exactly(stdin, 16)
            if head is None:
                break
            width, height = struct.unpack("<2d", head)
            settings, problems = load_settings()
            tracker.close()
            tracker = make_tracker(settings)
            hand = HandMouse(settings, width, height, WIDTH / HEIGHT)
            last_ms = 0
            clicks = frames = seen = 0
            started = time.monotonic()
            log(f"hands on: {settings}")
            for p in problems:
                log(f"settings: {p}")
            mode = "point"
            print(f"speak={settings.speak:d} hud={settings.show_hand:d} problem={', '.join(problems)}", file=answers)

        elif kind == b"F":
            head = read_exactly(stdin, 24)
            pixels = read_exactly(stdin, WIDTH * HEIGHT * 4)
            if head is None or pixels is None:
                break
            t, cx, cy = struct.unpack("<3d", head)
            bgra = np.frombuffer(pixels, np.uint8).reshape(HEIGHT, WIDTH, 4)
            image = mp.Image(image_format=mp.ImageFormat.SRGB,
                             data=np.ascontiguousarray(bgra[:, :, 2::-1]))
            last_ms = max(last_ms + 1, int(t * 1000))   # must always increase
            found = tracker.detect_for_video(image, last_ms)
            hands = [[(p.x, p.y) for p in h] for h in found.hand_landmarks]
            solid = [[(p.x, p.y, p.z) for p in h] for h in found.hand_world_landmarks]

            answer = "ok"
            dragging = hand.dragging if hand else False
            for name, *values in (hand.update(hands, t, (cx, cy), solid) if hand else []):
                answer += f";{name} " + " ".join(v if isinstance(v, str) else f"{v:.1f}" for v in values)
                if name == "down":
                    clicks += 1
                    double = "  double-click" if values[2] == 2 else ""
                    log(f"click {clicks} at {values[0]:.0f}, {values[1]:.0f} (gap {hand.ratio:.2f}){double}")
                elif name in LOGGED:
                    log(f"{LOGGED[name]} {' '.join(str(v) if isinstance(v, str) else f'{v:.0f}' for v in values)}")
            if hand:
                if hand.dragging and not dragging:
                    log("dragging")
                if hand.mode != mode:
                    mode = hand.mode
                    answer += f";mode {mode}"
                    log(f"mode {mode}")
                if settings.show_hand and hands:
                    # The hand in charge first, so it is the one at the cursor.
                    answer += drawing(sorted(hands, key=lambda h: h[0] != hand.wrist))
            print(answer, file=answers)
            if hands and hand and frames % 8 == 0 and hand.middle_ratio is not None:
                # Numbers only, to tune gestures to a real hand.
                straight = " ".join(f"{v:.2f}" for v in hand.shape.straight)
                reach = " ".join(f"{v:.2f}" for v in hand.shape.reach)
                log(f"  hands {len(hands)}  straight {straight}  reach {reach}  gaps {hand.ratio:.2f} {hand.middle_ratio:.2f}"
                    f"  {hand.shape.pinch_cm:.1f} cm  {hand.shape.name(hand.mode)}")

            frames += 1
            seen += bool(hands)
            if frames % 150 == 0:
                fps = 150 / max(1e-6, time.monotonic() - started)
                log(f"{fps:.0f} frames a second, hand seen in {seen / 1.5:.0f}% of them")
                started, seen = time.monotonic(), 0
        else:
            log(f"unknown message {kind!r}, stopping")
            break


if __name__ == "__main__":
    main()
