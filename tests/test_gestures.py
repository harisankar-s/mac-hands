"""Checks the hand logic with made-up hands. No camera, no mouse.

Run: .venv/bin/python -B -m unittest discover tests
"""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from gestures import HandMouse, Settings, Shape, flat, pinch_ratio  # noqa: E402

W, H, ASPECT, FPS = 1728, 1117, 640 / 360, 30

# Knuckles in hand sizes from the wrist, and which way each finger points.
FINGERS = {"i": (5, -0.25, -0.95, -0.10), "m": (9, 0.0, -1.0, 0.0),
           "r": (13, 0.20, -0.93, 0.10), "p": (17, 0.40, -0.80, 0.22)}


def make_hand(x, y, gap=1.0, up="imrp", size=0.22, noise=0.0, rng=random, middle_gap=None, thumb_on_middle=False, half=""):
    """A hand with its index tip at (x, y) and the thumb `gap` hand sizes from
    it. `up` lists straight fingers, `half` half-bent ones. Coordinates are
    picture parts."""
    pts = [(0.0, 0.0)] * 21
    for name, (k, kx, ky, lean) in FINGERS.items():
        reach = (0.45, 0.70, 0.95) if name in up else (0.32, 0.12, -0.12)
        pts[k] = (kx, ky)
        for n, r in enumerate(reach, 1):
            pts[k + n] = (kx + lean * r, ky - r)
        if name in half:                             # like a little finger that will not fold
            pts[k + 1], pts[k + 2], pts[k + 3] = (kx + 0.05, ky - 0.42), (kx + 0.24, ky - 0.55), (kx + 0.36, ky - 0.42)
    ix, iy = pts[8]
    if gap < 0.8 and "i" in up:                      # a pinching index bends toward the thumb
        bend = (0.8 - gap) * 0.5
        pts[8] = ix, iy = ix, iy + bend
        pts[7] = (pts[7][0], pts[7][1] + bend * 0.3)
    pts[4] = (ix - gap, iy)
    if middle_gap is not None:                       # thumb to middle finger; the index comes along
        pts[8] = ix, iy = ix, iy + 0.25
        pts[12] = (pts[12][0], pts[12][1] + 0.35)
        pts[4] = (pts[12][0], pts[12][1] + middle_gap)
    if thumb_on_middle:                              # the usual one-finger pointing hand
        pts[4] = (pts[12][0] + 0.05, pts[12][1])
    pts[3] = (pts[4][0] * 0.6 - 0.1, pts[4][1] * 0.6)
    n = lambda: rng.gauss(0, noise) if noise else 0.0  # noqa: E731
    return [(x + (px - ix) * size / ASPECT + n() / ASPECT, y + (py - iy) * size + n()) for px, py in pts]


class Run:
    """Plays frames into HandMouse and keeps score like the app does."""

    def __init__(self, settings=None, fps=FPS):
        self.m = HandMouse(settings or Settings(), W, H, ASPECT)
        self.t, self.fps = 100.0, fps
        self.cursor, self.path = (200.0, 200.0), []
        self.clicks, self.ups, self.drags, self.rights, self.keys, self.scrolled = [], [], [], [], [], []
        self.held, self.doubles = False, 0

    def frame(self, *hands):
        self.t += 1 / self.fps
        for name, *a in self.m.update([h for h in hands if h], self.t, self.cursor):
            if name in ("move", "drag", "down", "up"):
                self.cursor = tuple(a[:2])
            if name == "down":
                assert not self.held, "pressed twice without letting go"
                self.held = True
                self.clicks.append(tuple(a[:2]))
                self.doubles += a[2] == 2
            elif name == "up":
                assert self.held, "let go without pressing"
                self.held = False
                self.ups.append(tuple(a))
            elif name == "drag":
                assert self.held, "dragging without pressing"
                self.drags.append(tuple(a))
            elif name == "move":
                assert not self.held, "plain move while pressed"
            elif name == "right":
                self.rights.append(tuple(a))
            elif name == "key":
                self.keys.append(a[0])
            elif name == "scroll":
                self.scrolled.append(a[0])
        self.path.append(self.cursor)

    def hold(self, seconds, x=0.5, y=0.4, gap=1.0, **kw):
        for _ in range(round(seconds * self.fps)):
            self.frame(make_hand(x, y, gap, **kw))

    def go(self, seconds, start, end, **kw):
        n = round(seconds * self.fps)
        for i in range(1, n + 1):
            self.frame(make_hand(*(a + (b - a) * i / n for a, b in zip(start, end)), **kw))

    def pinch(self, x=0.5, y=0.4, **kw):
        """Close, hold and open, with the fingertip dropping as it closes."""
        for g in (0.8, 0.55, 0.38, 0.22):
            self.frame(make_hand(x, y + (1 - g) * 0.05, g, **kw))
        self.hold(0.15, x, y + 0.05, 0.1, **kw)
        for g in (0.3, 0.5, 0.8):
            self.frame(make_hand(x, y + (1 - g) * 0.05, g, **kw))
        self.hold(0.3, x, y, 1.0, **kw)

    def only_clicks(self):
        return not (self.drags or self.rights or self.keys or self.scrolled)


class Clicks(unittest.TestCase):
    def test_ten_pinches_ten_clicks_in_any_hand_shape(self):
        for up in ("imrp", "i", "imp"):
            r = Run()
            r.hold(1, up=up)
            for _ in range(10):
                r.pinch(up=up)
            self.assertEqual((len(r.clicks), len(r.ups)), (10, 10), up)
            self.assertTrue(r.only_clicks(), up)

    def test_ten_pinches_with_shaky_tracking_and_slow_camera(self):
        for seed in range(40):
            for fps in (15, 30):
                rng = random.Random(seed)
                r = Run(fps=fps)
                r.hold(1, noise=0.004, rng=rng)
                for _ in range(10):
                    r.pinch(noise=0.004, rng=rng)
                self.assertEqual(len(r.clicks), 10, f"seed {seed}, {fps} fps")
                self.assertTrue(r.only_clicks(), f"seed {seed}, {fps} fps")

    def test_holding_a_pinch_is_one_click_and_no_drag(self):
        r = Run()
        r.hold(1)
        r.hold(3, gap=0.1, noise=0.003, rng=random.Random(2))
        r.hold(0.5)
        self.assertEqual((len(r.clicks), len(r.ups), r.drags), (1, 1, []))

    def test_wobbling_at_the_threshold_is_one_click(self):
        r = Run()
        r.hold(1)
        for i in range(90):
            r.frame(make_hand(0.5, 0.4, 0.24 if i % 4 < 2 else 0.33))
        self.assertEqual(len(r.clicks), 1)

    def test_closing_into_a_fist_does_not_click(self):
        for frames in (2, 3, 4):         # thumb meets index for a moment on the way
            r = Run()
            r.hold(1, up="i")
            for _ in range(3):
                r.hold(frames / FPS, gap=0.15, up="i")
                r.hold(0.5, gap=0.15, up="")
                r.hold(0.6, up="i")
            self.assertEqual((r.clicks, r.keys), ([], []), frames)

    def test_very_quick_pinches_with_curled_fingers_all_click(self):
        for closed in (2, 3, 5, 9):
            r = Run()
            r.hold(1, up="i")
            for _ in range(10):
                r.hold(closed / FPS, gap=0.12, up="i")
                r.hold(1.1, up="i")
            self.assertEqual((len(r.clicks), len(r.ups), r.doubles), (10, 10, 0), closed)
            self.assertTrue(r.only_clicks())

    def test_quick_pinch_with_the_other_hand_open_still_clicks(self):
        r, other = Run(), make_hand(0.85, 0.6, size=0.15)
        for _ in range(30):
            r.frame(make_hand(0.4, 0.4), other)
        for _ in range(5):
            for g in [0.1] * 4 + [1.0] * 20:
                r.frame(make_hand(0.4, 0.4, g), other)
        self.assertEqual((len(r.clicks), len(r.ups), r.keys), (5, 5, []))

    def test_a_held_pinch_that_wobbles_like_a_real_one_is_one_click(self):
        for seed in range(30):           # held pinches on a real hand read 0.05 to 0.17
            rng = random.Random(seed)
            r = Run()
            r.hold(1)
            for _ in range(60):
                r.frame(make_hand(0.5, 0.4, rng.uniform(0.05, 0.17)))
            r.hold(0.5)
            self.assertEqual((len(r.clicks), r.drags), (1, []), seed)

    def test_double_pinch_even_when_the_fingers_barely_open(self):
        for peak in (0.30, 0.45, 0.9):   # 0.27 to 0.42 on a real hand
            r = Run()
            r.hold(1)
            for i, g in enumerate((0.6, 0.3, 0.12, 0.1, 0.12, 0.2, peak, peak, 0.2, 0.12, 0.1, 0.12, 0.3, 0.6)):
                r.frame(make_hand(0.5 + i * 0.002, 0.4, g))     # the hand drifts a little
            r.hold(0.5)
            self.assertEqual((len(r.clicks), len(r.ups), r.doubles), (2, 2, 1), peak)
            self.assertEqual(r.clicks[0], r.clicks[1])      # macOS needs the same spot

    def test_a_slower_double_pinch_lands_on_the_first_spot(self):
        r = Run()
        r.hold(1)
        r.hold(0.15, gap=0.1)
        r.go(0.5, (0.5, 0.4), (0.51, 0.4))
        r.hold(0.15, 0.51, gap=0.1)
        self.assertEqual((len(r.clicks), r.doubles), (2, 1))
        self.assertEqual(r.clicks[0], r.clicks[1])

    def test_slow_or_distant_clicks_are_not_double_clicks(self):
        r = Run()
        r.hold(1)
        r.pinch()
        r.hold(1.2)
        r.pinch()
        r.go(0.3, (0.5, 0.4), (0.4, 0.4))
        r.pinch(0.4)
        self.assertEqual((len(r.clicks), r.doubles), (3, 0))

    def test_one_bad_frame_does_not_click(self):
        r = Run()
        r.hold(1)
        r.hold(1 / FPS, gap=0.05)
        r.hold(1)
        self.assertEqual(r.clicks, [])

    def test_hand_that_arrives_pinched_or_passes_through_does_not_click(self):
        r = Run()
        r.hold(1, gap=0.1)
        self.assertEqual(r.clicks, [])
        r = Run()
        r.hold(0.15)
        r.hold(0.3, gap=0.1)
        self.assertEqual(r.clicks, [])

    def test_pinch_shape_at_the_picture_edge_does_not_click(self):
        r = Run()
        r.hold(1, x=0.8)
        r.hold(0.3, x=0.99, gap=0.1)
        r.hold(0.3, x=0.8, gap=0.1)
        self.assertEqual(r.clicks, [])

    def test_losing_the_hand_lets_go_and_does_not_click_twice(self):
        r = Run()
        r.hold(1)
        r.hold(0.5, gap=0.1)
        for _ in range(20):
            r.frame()
        self.assertFalse(r.held)
        r.hold(0.5, gap=0.1)
        self.assertEqual(len(r.clicks), 1)

    def test_click_lands_where_you_pointed(self):
        r = Run()
        r.hold(2)
        aimed = r.cursor
        r.pinch()
        x, y = r.clicks[0]
        self.assertLess(((x - aimed[0]) ** 2 + (y - aimed[1]) ** 2) ** 0.5, 15)

    def test_distance_from_camera_does_not_matter(self):
        near = pinch_ratio(make_hand(0.5, 0.3, 0.2, size=0.4), ASPECT)
        far = pinch_ratio(make_hand(0.5, 0.3, 0.2, size=0.1), ASPECT)
        self.assertAlmostEqual(near, far, places=6)


class Gestures(unittest.TestCase):
    def test_hand_shapes(self):
        for up, want in (("imrp", "point"), ("i", "point"), ("im", "scroll"), ("imr", "swipe"), ("p", "volume"), ("", "rest")):
            self.assertEqual(Shape(flat(make_hand(0.5, 0.4, up=up), ASPECT)).name(), want, up)
        for up, half, want in (("imr", "p", "swipe"), ("im", "p", "scroll"), ("p", "r", "volume")):
            self.assertEqual(Shape(flat(make_hand(0.5, 0.4, up=up, half=half), ASPECT)).name(), want, up + half)

    def test_shapes_measured_on_a_real_hand(self):
        for straight, reach, want in (
            ((0.95, 0.97, 0.97, 0.92), (1.7, 1.76, 1.7, 1.6), "point"),    # open
            ((0.95, 0.97, 0.93, 0.84), (1.7, 1.71, 1.7, 1.5), "point"),    # relaxed
            ((0.97, 0.99, 0.99, 0.77), (1.7, 1.72, 1.7, 1.3), "swipe"),    # little finger held down
            ((0.56, 0.43, 0.64, 0.99), (1.0, 0.88, 1.0, 1.81), "volume"),
            ((0.75, 0.61, 0.71, 0.88), (1.1, 1.12, 1.1, 1.56), "volume"),
            ((0.66, 0.33, 0.46, 0.44), (1.0, 0.86, 0.9, 0.95), "rest"),
        ):
            shape = Shape(flat(make_hand(0.5, 0.4), ASPECT))
            shape.straight, shape.reach = straight, reach
            self.assertEqual(shape.name(), want, straight)

    def test_raising_the_little_finger_does_not_click_first(self):
        r = Run()
        r.hold(1)
        for _ in range(5):               # the hand folds, index tip near the thumb
            r.frame(make_hand(0.5, 0.4, 0.1, up="", half="p"))
        r.hold(0.3, up="p", gap=0.25)
        r.go(0.6, (0.5, 0.4), (0.5, 0.25), up="p", gap=0.25)
        self.assertEqual((set(r.keys), r.clicks), ({"volume_up"}, []))

    def test_a_pinch_out_of_a_relaxed_three_finger_hand_still_clicks(self):
        r = Run()
        r.hold(1, up="imr", half="p")
        self.assertEqual(r.m.mode, "swipe")
        for _ in range(3):
            r.hold(0.25, gap=0.1, up="imr", half="p")
            r.hold(0.8, up="imr", half="p")
        self.assertEqual((len(r.clicks), len(r.ups), r.keys), (3, 3, []))

    def test_drag_follows_the_hand_and_lets_go(self):
        r = Run()
        r.hold(1, 0.6, 0.4)
        r.hold(0.3, 0.6, 0.4, 0.1)
        start = r.clicks[0]
        r.go(0.6, (0.6, 0.4), (0.45, 0.5), gap=0.1)
        r.hold(0.4, 0.45, 0.5, 0.1)
        end = r.cursor
        r.hold(0.4, 0.45, 0.5)
        self.assertEqual((len(r.clicks), len(r.ups)), (1, 1))
        self.assertGreater(end[0] - start[0], 250)     # picture left = screen right
        self.assertGreater(end[1] - start[1], 100)
        self.assertLess(abs(r.ups[0][0] - end[0]), 40)

    def test_a_drag_survives_fingers_loosening_on_the_way(self):
        for loose in (0.34, 0.42):                     # as measured on a real hand
            r = Run()
            r.hold(1, 0.7)
            r.hold(0.3, 0.7, gap=0.15)
            r.go(0.3, (0.7, 0.4), (0.6, 0.4), gap=0.2)
            r.go(0.6, (0.6, 0.4), (0.4, 0.45), gap=loose)
            self.assertTrue(r.held, loose)
            r.hold(0.4, 0.4, 0.45)
            self.assertEqual((len(r.clicks), len(r.ups)), (1, 1), loose)
            self.assertGreater(r.ups[0][0] - r.clicks[0][0], 600)

    def test_a_drag_can_be_dropped_by_opening_only_a_little(self):
        r = Run()
        r.hold(1, 0.7)
        r.hold(0.3, 0.7, gap=0.15)
        r.go(0.6, (0.7, 0.4), (0.5, 0.4), gap=0.2)
        r.hold(1, 0.5, gap=0.43)
        self.assertEqual((len(r.clicks), r.held), (1, False))

    def test_pinching_and_moving_at_once_drags(self):
        r = Run()
        r.hold(1, 0.7)
        start = len(r.path)
        r.go(0.8, (0.7, 0.4), (0.4, 0.4), gap=0.12)
        self.assertLess(next(i for i, p in enumerate(r.path[start:]) if p in r.drags), 12)
        r.hold(0.3, 0.4, gap=0.12)
        self.assertGreater(r.cursor[0] - r.clicks[0][0], 750)    # it caught up with the hand

    def test_a_pinch_right_after_a_drop_is_not_a_double_click(self):
        r = Run()
        r.hold(1, 0.7)
        r.hold(0.1, 0.7, gap=0.1)
        r.go(0.25, (0.7, 0.4), (0.62, 0.4), gap=0.1)
        r.go(0.2, (0.62, 0.4), (0.7, 0.4), gap=0.1)     # there and back again
        r.hold(0.1, 0.7, gap=0.1)
        r.hold(0.15, 0.7)
        r.hold(0.15, 0.7, gap=0.1)
        self.assertTrue(r.drags)
        self.assertEqual((len(r.clicks), r.doubles), (2, 0))
        self.assertEqual(r.ups[0], r.drags[-1])         # dropped where it was held

    def test_dragging_works_with_the_other_hand_resting_half_closed(self):
        rest = make_hand(0.85, 0.75, 0.2, size=0.15)
        r = Run()
        for _ in range(30):
            r.frame(make_hand(0.6, 0.4), rest)
        for _ in range(10):
            r.frame(make_hand(0.6, 0.4, 0.12), rest)
        for i in range(20):
            r.frame(make_hand(0.6 - i * 0.01, 0.4, 0.15), rest)
        self.assertEqual((len(r.clicks), r.keys, r.m.mode), (1, [], "point"))
        self.assertGreater(r.cursor[0] - r.clicks[0][0], 300)

    def test_quick_pinches_while_moving_do_not_drag(self):
        r = Run()
        r.hold(1, 0.7)
        for i in range(6):
            x = 0.7 - i * 0.06
            r.go(0.2, (x, 0.4), (x - 0.02, 0.42), gap=0.1)
            r.go(0.3, (x - 0.02, 0.42), (x - 0.06, 0.4))
        self.assertEqual((len(r.clicks), r.drags), (6, []))

    def test_losing_the_hand_ends_a_drag(self):
        r = Run()
        r.hold(1, 0.6)
        r.hold(0.3, 0.6, gap=0.1)
        r.go(0.5, (0.6, 0.4), (0.45, 0.4), gap=0.1)
        self.assertTrue(r.drags and r.held)
        for _ in range(15):
            r.frame()
        self.assertFalse(r.held)

    def test_ten_middle_pinches_ten_right_clicks(self):
        for seed in range(20):
            rng = random.Random(seed)
            r = Run()
            r.hold(1, noise=0.003, rng=rng)
            for _ in range(10):
                r.hold(0.2, middle_gap=0.08, noise=0.003, rng=rng)
                r.hold(0.4, noise=0.003, rng=rng)
            self.assertEqual((len(r.rights), r.clicks), (10, []), seed)

    def test_pointing_with_the_thumb_on_the_middle_finger_is_not_a_right_click(self):
        r = Run()
        r.hold(1)
        r.hold(2, up="i", thumb_on_middle=True, noise=0.003, rng=random.Random(3))
        self.assertEqual(r.rights, [])

    def test_two_fingers_scroll_and_the_cursor_holds(self):
        for y0, y1, sign in ((0.3, 0.5, 1), (0.5, 0.3, -1)):
            r = Run()
            r.hold(1, y=y0)
            r.hold(0.3, y=y0, up="im")
            before = r.cursor
            r.go(0.5, (0.5, y0), (0.5, y1), up="im")
            self.assertGreater(sign * sum(r.scrolled), 300)
            self.assertEqual(r.cursor, before)
            self.assertEqual((r.clicks, r.keys), ([], []))

    def test_two_fingers_held_still_do_not_scroll(self):
        r = Run()
        r.hold(1)
        r.hold(2, up="im", noise=0.002, rng=random.Random(4))
        self.assertLess(sum(map(abs, r.scrolled)), 60)

    def test_three_fingers_step_through_apps_and_dropping_them_picks_one(self):
        for x1, want in ((0.30, "app_next"), (0.70, "app_previous")):    # picture left = screen right
            r = Run()
            r.hold(1)
            r.hold(0.6, up="imr")
            r.go(0.5, (0.5, 0.4), (x1, 0.4), up="imr")
            r.hold(0.4, x1, up="imr")
            self.assertEqual((r.keys, r.clicks), ([want] * 3, []))       # still choosing
            r.hold(0.5, x1)
            self.assertEqual((r.keys, r.clicks), ([want] * 3 + ["app_done"], []))

    def test_the_app_switcher_closes_when_the_hand_leaves(self):
        r = Run()
        r.hold(1)
        r.hold(0.6, up="imr")
        r.go(0.3, (0.5, 0.4), (0.4, 0.4), up="imr")
        for _ in range(15):
            r.frame()
        self.assertEqual((r.keys[0], r.keys[-1], r.keys.count("app_done")), ("app_next", "app_done", 1))

    def test_three_fingers_up_opens_mission_control_once(self):
        r = Run()
        r.hold(1)
        r.hold(0.6, up="imr")
        r.go(0.3, (0.5, 0.4), (0.5, 0.12), up="imr")
        r.go(0.3, (0.5, 0.12), (0.4, 0.12), up="imr")
        r.hold(0.5, 0.4, 0.12)
        self.assertEqual((r.keys, r.clicks), (["mission_control"], []))

    def test_little_finger_changes_volume_both_ways(self):
        for y1, want in ((0.25, "volume_up"), (0.55, "volume_down")):
            r = Run()
            r.hold(1)
            r.hold(0.3, up="p")
            r.go(0.6, (0.5, 0.4), (0.5, y1), up="p")
            self.assertGreaterEqual(len(r.keys), 3)
            self.assertEqual((set(r.keys), r.clicks), ({want}, []))

    def test_a_small_hand_movement_changes_the_volume(self):
        r = Run()
        r.hold(1)
        r.hold(0.3, up="p")
        r.go(0.5, (0.5, 0.4), (0.5, 0.35), up="p")
        r.hold(0.3, 0.5, 0.35, up="p")
        self.assertEqual(r.keys, ["volume_up"] * 2)

    def test_opening_the_hand_does_not_nudge_volume_or_scroll(self):
        for up in ("p", "im"):
            r = Run()
            r.hold(1)
            r.hold(0.5, up=up)
            r.scrolled.clear()
            r.go(0.2, (0.5, 0.4), (0.5, 0.55))        # opens and drops at once
            self.assertEqual((r.keys, r.scrolled), ([], []), up)

    def test_volume_holds_still_with_the_hand(self):
        r = Run()
        r.hold(1)
        r.hold(3, up="p", noise=0.003, rng=random.Random(5))
        self.assertEqual(r.keys, [])

    def test_two_hand_zoom_without_clicking(self):
        for a, b, want in ((0.06, 0.2, "zoom_in"), (0.2, 0.06, "zoom_out")):
            for lead in (0, 5):     # the second hand may pinch a little later
                r = Run()
                r.hold(1, 0.5 - a, gap=1.0)
                for i in range(12):
                    r.frame(make_hand(0.5 - a, 0.4, 1.0, size=0.15), make_hand(0.5 + a, 0.4, 1.0, size=0.15))
                for i in range(12):
                    r.frame(make_hand(0.5 - a, 0.4, 0.1, size=0.15), make_hand(0.5 + a, 0.4, 0.1 if i >= lead else 1.0, size=0.15))
                for i in range(20):
                    d = a + (b - a) * (i + 1) / 20
                    r.frame(make_hand(0.5 - d, 0.4, 0.1, size=0.15), make_hand(0.5 + d, 0.4, 0.1, size=0.15))
                for i in range(12):
                    r.frame(make_hand(0.5 - b, 0.4, 1.0, size=0.15), make_hand(0.5 + b, 0.4, 1.0, size=0.15))
                self.assertGreaterEqual(len(r.keys), 5)
                self.assertEqual((set(r.keys), r.clicks), ({want}, []), f"{want}, lead {lead}")

    def test_an_idle_second_hand_does_not_block_clicks(self):
        r = Run()
        idle = make_hand(0.85, 0.6, size=0.15)
        for _ in range(30):
            r.frame(make_hand(0.4, 0.4), idle)
        for _ in range(5):
            for g in [0.1] * 12 + [1.0] * 10:
                r.frame(idle, make_hand(0.4, 0.4, g))     # and the order can change
        self.assertEqual((len(r.clicks), r.keys), (5, []))

    def test_fist_rests(self):
        r = Run()
        r.hold(1)
        r.hold(0.3, up="", gap=0.1)
        before, clicks = r.cursor, len(r.clicks)
        r.go(0.5, (0.5, 0.4), (0.3, 0.6), up="", gap=0.1)
        self.assertEqual((r.cursor, len(r.clicks), clicks), (before, 0, 0))

    def test_extras_can_be_turned_off(self):
        r = Run(Settings(extra_gestures=False))
        r.hold(1)
        r.go(0.5, (0.5, 0.4), (0.5, 0.6), up="im")
        r.go(0.5, (0.5, 0.4), (0.8, 0.4), up="imr")
        r.go(0.5, (0.5, 0.6), (0.5, 0.3), up="p")
        r.hold(0.5, middle_gap=0.08)
        self.assertEqual((r.scrolled, r.keys, r.rights), ([], [], []))


class Moves(unittest.TestCase):
    def test_hand_leaves_cursor_stays(self):
        r = Run()
        r.hold(1)
        before = r.cursor
        for _ in range(60):
            r.frame()
        self.assertEqual(r.cursor, before)

    def test_mirrored_and_reaches_every_corner(self):
        for x, y, want in ((0.05, 0.05, (W - 1, 0)), (0.95, 0.05, (0, 0)),
                           (0.05, 0.85, (W - 1, H - 1)), (0.95, 0.85, (0, H - 1))):
            r = Run()
            r.hold(2, x, y)
            self.assertAlmostEqual(r.cursor[0], want[0], delta=2)
            self.assertAlmostEqual(r.cursor[1], want[1], delta=2)

    def test_smoothing_calms_a_still_finger(self):
        def shake(smoothing):
            r, rng = Run(Settings(smoothing=smoothing)), random.Random(1)
            r.hold(1, noise=0.002, rng=rng)
            r.path.clear()
            r.hold(3, noise=0.002, rng=rng)
            xs = [p[0] for p in r.path]
            return sum(abs(b - a) for a, b in zip(xs, xs[1:])) / len(xs)
        self.assertLess(shake(0.5), shake(0.0) / 2)
        self.assertLess(shake(0.5), 1.7)

    def test_follows_a_fast_move_quickly(self):
        r = Run()
        r.hold(1, 0.65)
        r.hold(0.4, 0.40)
        end = Run()
        end.hold(3, 0.40)
        self.assertLess(abs(r.cursor[0] - end.cursor[0]), 70)

    def test_new_hand_and_mode_changes_glide_instead_of_jumping(self):
        r = Run()
        r.hold(1, 0.3, 0.3)
        for _ in range(30):
            r.frame()
        r.hold(1, 0.7, 0.6)
        r.hold(0.4, 0.7, 0.6, up="im")
        r.go(0.3, (0.7, 0.6), (0.5, 0.4), up="im")
        r.hold(0.6, 0.5, 0.4)
        jumps = [max(abs(b[0] - a[0]), abs(b[1] - a[1])) for a, b in zip(r.path, r.path[1:])]
        # The biggest glide here is 1,244 points; a jump would do it in one frame.
        self.assertLess(max(jumps), 1244 / 4)


class SettingsFile(unittest.TestCase):
    def test_shipped_file_matches_the_defaults(self):
        import tomllib
        text = (Path(__file__).resolve().parent.parent / "settings.toml").read_text()
        self.assertEqual(Settings.from_dict(tomllib.loads(text)), (Settings(), []))

    def test_bad_values_are_reported_and_safe(self):
        s, problems = Settings.from_dict({"speed": 99, "smoothing": "lots", "pinch_distance": 0.2, "sped": 1, "speak": "yes"})
        self.assertEqual((s.speed, s.smoothing, s.pinch_distance, s.speak), (4.0, 0.5, 0.2, True))
        self.assertEqual(len(problems), 4)


if __name__ == "__main__":
    unittest.main()
