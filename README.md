# Mac Hands

Control your Mac with your hand, using its own webcam. It runs on its own, or next to [Freefall](https://github.com/walidboulanouar/freefall) if you want voice as well.

This is an early version, tested on one Mac (M4 Pro, macOS 27) with one person's hand.

## What you need

- A Mac with Apple silicon (M1 or later), macOS 14 or later
- Apple's Command Line Tools: `xcode-select --install`
- Python 3.12 (3.11, 3.13 and 3.14 are also accepted)

## Start it

```bash
git clone https://github.com/harisankar-s/mac-hands.git
```

1. Open the folder and double-click **Start Mac Hands.command**. The first time, it asks before it downloads MediaPipe (about 270 MB) and Google's hand model (8 MB) into this folder.
2. A hand icon appears in the menu bar. Press **Control+Option+H** to turn hands on, and again to turn them off.
3. macOS asks for the camera and for permission to control the mouse. That second one is under System Settings > Privacy & Security, called Accessibility, or System & App Protection Override on macOS 27.3 and later.

## Gestures

| Do this | What happens | Tested with a real hand |
|---|---|---|
| Point | Moves the cursor | Yes |
| Pinch thumb and index finger | Click | Yes, 10 out of 10 |
| Pinch twice quickly | Double-click | Yes |
| Hold the pinch and move | Drag | Yes |
| Pinch thumb and middle finger | Right-click | Yes |
| Three fingers up, move left or right | Switch apps. Open your hand to pick | A little |
| Pinch with both hands, pull apart or together | Zoom in or out | A little |
| Two fingers up, move | Scroll | Needs more testing |
| Three fingers up, move up | Mission Control | Needs more testing |
| Little finger up, move | Volume | Not confirmed yet |
| Fist | Rest, nothing moves | Yes |

It has not been tested in low light yet.

Speed, smoothness and pinch distance are in `settings.toml`. For only moving, clicking and dragging, set `extra_gestures = false` there.

## Privacy

The camera picture is used in memory to find your hand and is never saved. The part that looks at it runs with network access and file writing blocked. The log holds finger measurements and click positions, never pictures.

This is about Mac Hands only. If you also use Freefall, it sends your requests and your screen to the AI model you choose.

## How it works

- `src/app/`: a small Swift app for the camera, the shortcut, the on-screen hand and the mouse and keys
- `src/worker.py`: finds 21 points on each hand with MediaPipe
- `src/gestures.py`: turns those points into clicks, drags and the other gestures
- `tests/`: 51 tests, plus `click-test.html`, a page for trying each gesture

Run the tests with:

```bash
.venv/bin/python -m unittest discover -s tests
```

If you change anything in `src/app/`, the app is rebuilt and macOS asks for its permissions again.

## Credits

- [Freefall](https://github.com/walidboulanouar/freefall) by Walid Boulanouar. Mac Hands is a separate app, uses none of its code and is not affiliated with it.
- [MediaPipe](https://github.com/google-ai-edge/mediapipe) by Google finds the hand.
- The one-second double-click timing comes from [touchless-mac](https://github.com/qualixar/touchless-mac).
- Written with [Claude Code](https://claude.com/claude-code).

## Licence

[MIT](LICENSE). MediaPipe and Google's hand model are downloaded separately and have their own licences.
