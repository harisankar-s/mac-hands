"""Turns hand points into mouse and gesture actions. No camera, no mouse, no files.

Times are in seconds. Hand points are (x, y) in 0..1 of the camera picture,
numbered the way MediaPipe numbers them (0 = wrist, 4 = thumb tip, 8 = index tip).

  point                          move the cursor
  thumb + index pinch            click; twice quickly = double-click
  hold that pinch and move       drag
  thumb + middle pinch           right-click (ring and little finger open)
  two fingers up, move           scroll
  three fingers up, move         left/right = switch app, up = Mission Control
  little finger up, move         volume
  both hands pinch, pull apart   zoom in; together = zoom out
  fist                           rest: nothing moves
"""

import math
from collections import deque
from dataclasses import dataclass, fields

WRIST, THUMB_TIP = 0, 4
KNUCKLES = (5, 9, 13, 17)   # index, middle, ring, little; the next three points lead to the tip
INDEX_TIP, MIDDLE_TIP = 8, 12

# Where in the picture the pointing area sits. Slightly above the middle, so
# the rest of the hand is still visible when you point at the bottom edge.
AREA_CENTER = (0.5, 0.42)

OPEN_FACTOR = 1.45     # fingers this much wider than a pinch are open
REOPEN = 0.12          # quick double pinches barely open in between, so this much
PART_OPEN = 0.85       # wider than the tightest point, and near the limit, also counts
RECLOSE = 0.08         # and the next pinch must close by at least this much again
# Two clicks this close together are a double-click. macOS wants half a second,
# which is hard in the air; 1 second is what github.com/qualixar/touchless-mac uses.
DOUBLE_TIME, DOUBLE_REACH = 1.0, 70
CONFIRM_FRAMES = 2     # frames in a row before a pinch or an opening counts
FIST_FRAMES = 4        # more when the other fingers are curled: it may become a fist
AIM_LOOKBACK = 0.12    # click where you pointed this long before the pinch began
GLIDE = 0.25           # time to ease back to the finger instead of jumping
LOST_RESET = 0.35      # hand gone longer than this = treat the next one as new
SETTLE = 0.3           # a hand that just arrived cannot click this soon
EDGE = 0.02            # fingertips this close to the picture's edge cannot click

DRAG_AFTER = 0.25      # a pinch held this long can become a drag
DRAG_START = 70        # screen points the hand must then travel to start one
DRAG_EARLY = 110       # or this far since the pinch began, for quick movers
# Fingers loosen while the hand moves, up to 1.5 times the limit on a real hand.
LET_GO = 1.8           # so a moving hand only lets go when they are this far open
DROP_FRAMES = 3        # for this many frames,
STILL, STILL_TIME = 25, 0.35   # or half open while the palm moves less than this
ZOOM_TOGETHER = 0.6    # both hands must close within this time to start a zoom
STRAIGHT = 0.86        # finger length tip-to-knuckle, compared with fully stretched
POSE_FRAMES = 4        # frames a hand shape must hold before it takes over
SWIPE_FRAMES = 12      # longer for three fingers: a relaxed hand can look like it
BACK_FRAMES = 6        # frames before going back to pointing
APP_STEP = 0.06        # part of the picture width per app
SWIPE_UP = 0.10        # part of the picture height for Mission Control
VOLUME_STEP = 0.02     # part of the picture height per volume step
ZOOM_STEP = 1.12       # hands this much further apart = one zoom step


@dataclass
class Settings:
    speed: float = 1.8
    smoothing: float = 0.5
    pinch_distance: float = 0.28
    hand_confidence: float = 0.5
    scroll_speed: float = 1.0
    extra_gestures: bool = True
    show_hand: bool = True
    speak: bool = True

    LIMITS = {
        "speed": (1.0, 4.0),
        "smoothing": (0.0, 1.0),
        "pinch_distance": (0.10, 0.60),
        "hand_confidence": (0.1, 0.9),
        "scroll_speed": (0.2, 5.0),
    }

    @classmethod
    def from_dict(cls, values):
        """Returns (settings, problems). Bad values fall back or are limited."""
        out, problems = cls(), []
        known = {f.name for f in fields(cls)}
        for name, value in values.items():
            if name not in known:
                problems.append(f"{name} is not a setting")
            elif name not in cls.LIMITS:
                if isinstance(value, bool):
                    setattr(out, name, value)
                else:
                    problems.append(f"{name} must be true or false")
            elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                problems.append(f"{name} must be a number")
            else:
                low, high = cls.LIMITS[name]
                if not low <= value <= high:
                    problems.append(f"{name} must be {low} to {high}")
                setattr(out, name, float(min(high, max(low, value))))
        return out, problems


class OneEuro:
    """Smooths hard when the finger is still and lightly when it moves fast."""

    def __init__(self, min_cutoff, beta, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.value = self.speed = self.time = None

    @staticmethod
    def _alpha(cutoff, dt):
        r = 2 * math.pi * cutoff * dt
        return r / (r + 1)

    def __call__(self, x, t):
        if self.value is None:
            self.value, self.speed, self.time = x, 0.0, t
            return x
        dt = max(1e-3, t - self.time)
        self.speed += self._alpha(self.d_cutoff, dt) * ((x - self.value) / dt - self.speed)
        cutoff = self.min_cutoff + self.beta * abs(self.speed)
        self.value += self._alpha(cutoff, dt) * (x - self.value)
        self.time = t
        return self.value


def gap(points, a, b, aspect):
    return math.hypot((points[a][0] - points[b][0]) * aspect, points[a][1] - points[b][1])


def hand_size(points, aspect):
    return max(gap(points, WRIST, 9, aspect), 1.4 * gap(points, 5, 17, aspect), 1e-6)


def pinch_ratio(points, aspect, finger=INDEX_TIP):
    """Thumb-to-finger gap divided by hand size, so distance to the camera
    does not matter. `aspect` is picture width / height."""
    return gap(points, THUMB_TIP, finger, aspect) / hand_size(points, aspect)


def flat(points, aspect):
    """Picture points as 3D points, for when there is no real 3D hand."""
    return [(x * aspect, y, 0.0) for x, y in points]


class Shape:
    """How each finger is held, from a 3D hand. 3D matters: a finger pointing
    at the camera looks short in the picture but is still straight."""

    def __init__(self, hand):
        d = lambda a, b: math.dist(hand[a], hand[b])  # noqa: E731
        self.straight = [d(k, k + 3) / max(1e-6, d(k, k + 1) + d(k + 1, k + 2) + d(k + 2, k + 3)) for k in KNUCKLES]
        # Fingertip distance from the wrist, compared with its knuckle.
        self.reach = [d(k + 3, WRIST) / max(1e-6, d(k, WRIST)) for k in KNUCKLES]
        self.pinch_cm = 100 * d(THUMB_TIP, INDEX_TIP)   # only for the log so far

    @property
    def closing(self):
        """A hand folding shut, or leaving only the little finger up, brings
        the index to the thumb too. In a real pinch the index stays out."""
        folded = self.straight[1] < 0.62 and self.reach[1] < 1.15
        return folded and (self.reach[0] < 1.2 or self.reach[3] > self.reach[0])

    @property
    def curled(self):
        """Middle, ring and little finger all bent, like a hand on its way to a fist."""
        return max(self.straight[1:]) < 0.8

    def name(self, mode="point"):
        """point, scroll, swipe, volume or rest"""
        index, middle, ring, little = self.straight
        if max(self.reach) < 1.15:
            return "rest"
        if index > STRAIGHT and middle > STRAIGHT:
            # Few people can fold the little finger fully, so compare it
            # with its neighbour instead of asking for a closed one. On a real
            # hand: open 0 to 0.06 less, relaxed 0.07 to 0.12, held down more.
            if ring > STRAIGHT:
                return "swipe" if little < ring - (0.06 if mode == "swipe" else 0.105) else "point"
            return "scroll" if ring < 0.80 and little < 0.90 else "point"
        # The ring finger follows the little finger up, so it does not count.
        if little > STRAIGHT and index < 0.80 and middle < 0.80:
            return "volume"
        return "point"


class HandMouse:
    """Feed it the hands in each frame; it answers with what to do."""

    def __init__(self, settings, width, height, aspect):
        self.s, self.w, self.h, self.aspect = settings, width, height, aspect
        # smoothing 0 → 6 Hz (loose), 0.5 → ~1.3 Hz, 1 → 0.3 Hz (very steady)
        cutoff = 6.0 * (0.05 ** settings.smoothing)
        self.fx, self.fy = OneEuro(cutoff, 0.006), OneEuro(cutoff, 0.006)   # fingertip
        self.gx, self.gy = OneEuro(cutoff, 0.012), OneEuro(cutoff, 0.012)   # palm
        self.last_seen = self.wrist = None
        self.down = False        # is the mouse button held?
        self.switching = False   # is the app switcher open?
        self.last_click = (-9.0, 0.0, 0.0, 1)   # time, x, y, count
        self.pos = (0.0, 0.0)    # where we last put the cursor
        self._new_hand()

    def _new_hand(self):
        for f in (self.fx, self.fy, self.gx, self.gy):
            f.reset()
        self.mode = "point"
        self.next_mode, self.next_frames = "point", 0
        self.history = deque()   # recent (time, x, y) while pointing freely
        self.armed = False       # a hand that appears already pinched never clicks
        self.right_armed = False
        self.frozen = None       # where the cursor is held during a pinch
        self.dragging = False
        self.closed_frames = self.open_frames = self.right_frames = 0
        self.tightest = 9.0      # smallest gap in this pinch
        self.loosest = 9.0       # widest gap since the last one
        self.waiting = 0         # frames of a pinch we have not pressed for yet
        self.fist = False        # the hand folded shut in this pinch
        self.went_up = False     # Mission Control opened in this swipe
        self.offset = None       # (dx, dy, start time) for gliding
        self.arrived = None
        self.ratio = self.middle_ratio = None   # thumb-to-finger gaps
        self.zoom_frames = self.zoom_lost = 0
        self.spread = None
        self.was_open = [-9.0, -9.0]   # when this hand and the other one were last open
        self.palms = deque()     # recent (time, x, y) of the palm while pressed

    # Hands

    def _choose(self, hands, solid):
        """The hand in charge (the one we were following) and the other one,
        each as (picture points, shape)."""
        solid = solid or [flat(p, self.aspect) for p in hands]
        pairs = [(p, Shape(s)) for p, s in zip(hands, solid)]
        if self.wrist and len(pairs) > 1:
            pairs.sort(key=lambda h: math.dist(h[0][WRIST], self.wrist))
        if len(pairs) > 1 and math.dist(pairs[0][0][9], pairs[1][0][9]) < 0.06:
            pairs = pairs[:1]    # the same hand seen twice
        return (pairs + [(None, None)] * 2)[:2]

    def _target(self, tip):
        """Finger position in the picture → screen position (mirrored)."""
        nx = ((1 - tip[0]) - AREA_CENTER[0]) * self.s.speed + 0.5
        ny = (tip[1] - AREA_CENTER[1]) * self.s.speed + 0.5
        return min(1.0, max(0.0, nx)) * (self.w - 1), min(1.0, max(0.0, ny)) * (self.h - 1)

    def _clamp(self, x, y):
        return min(self.w - 1, max(0.0, x)), min(self.h - 1, max(0.0, y))

    def release(self):
        """Let go of the mouse button and the app switcher, if we hold them."""
        actions = [("up", *self.pos)] if self.down else []
        if self.switching:
            actions.append(("key", "app_done"))
        self.down = self.dragging = self.switching = False
        return actions

    def update(self, hands, t, cursor, solid=None):
        """`solid` holds the same hands in 3D, if known. Returns a list of
        actions, such as ("move", x, y) or ("scroll", 12)."""
        (hand, self.shape), (other, other_shape) = self._choose(hands, solid)
        if hand is None:
            if self.last_seen is not None and t - self.last_seen > LOST_RESET:
                self.last_seen = self.wrist = None
                self.mode = "point"
                return self.release()
            return []   # cursor stays exactly where it is

        actions = []
        fresh = self.last_seen is None or t - self.last_seen > LOST_RESET
        if fresh:
            actions += self.release()
            self._new_hand()
            self.arrived, self.pos = t, tuple(cursor)
        self.last_seen, self.wrist = t, hand[WRIST]

        tx, ty = self._target(hand[INDEX_TIP])
        x, y = self.fx(tx, t), self.fy(ty, t)
        palm = [sum(hand[i][k] for i in (0, 5, 9, 17)) / 4 for k in (0, 1)]
        gx, gy = self.gx((1 - palm[0]) * self.w, t), self.gy(palm[1] * self.h, t)
        if fresh:
            self._glide_from(x, y, t)
        self.ratio = pinch_ratio(hand, self.aspect)

        shape = "point"
        if self.s.extra_gestures:
            self.middle_ratio = pinch_ratio(hand, self.aspect, MIDDLE_TIP)
            for i, points in enumerate((hand, other)):
                if points and pinch_ratio(points, self.aspect) > self.s.pinch_distance * OPEN_FACTOR:
                    self.was_open[i] = t
            if self._zooming(hand, other, other_shape):
                return actions + self.release() + self._zoom(hand, other)
            shape = self.shape.name(self.mode)
            if shape in ("scroll", "swipe") and self.ratio < 0.45 and self.mode in ("point", "swipe"):
                shape = "point"    # thumb and index together: a pinch, whatever the rest looks like
            actions += self._switch(shape, x, y, gx, gy, t)

        if self.mode == "point":
            return actions + self._point(hand, other, shape, x, y, gx, gy, t)
        if shape != self.mode:       # the hand is changing shape: that movement is not meant
            if self.mode != "swipe":
                self.anchor = (gx, gy)
            return actions
        return actions + getattr(self, "_" + self.mode)(gx, gy, t)

    def _switch(self, shape, x, y, gx, gy, t):
        """Change mode once a hand shape has held for a few frames."""
        if shape == self.mode or (self.down and shape not in ("volume", "rest")):
            self.next_frames = 0
            return []
        self.next_frames = self.next_frames + 1 if shape == self.next_mode else 1
        self.next_mode = shape
        # A pinch out of an unused swipe was a relaxed hand all along: let it click.
        mistaken = (self.mode, shape) == ("swipe", "point") and self.ratio < self.s.pinch_distance \
            and not (self.switching or self.went_up)
        need = 1 if mistaken else BACK_FRAMES if shape == "point" else SWIPE_FRAMES if shape == "swipe" else POSE_FRAMES
        if self.next_frames < need:
            return []
        actions = self.release()
        self._enter(shape, x, y, t)
        self.armed = mistaken
        self.anchor, self.went_up = (gx, gy), False
        return actions

    def _enter(self, mode, x, y, t):
        self.mode, self.next_frames = mode, 0
        self.frozen = None
        self.armed = self.right_armed = False
        self.closed_frames = self.open_frames = self.right_frames = self.waiting = 0
        self.fist = False
        self.history.clear()
        if mode == "point":
            self._glide_from(x, y, t)

    # Pointing, clicking, dragging

    def _point(self, hand, other, shape, x, y, gx, gy, t):
        limit = self.s.pinch_distance
        opened = self.ratio > limit * OPEN_FACTOR
        closed = self.ratio < limit and shape == "point" and not (self.s.extra_gestures and self.shape.closing)
        if not self.down:
            self.loosest = max(self.loosest, self.ratio)
            closed = closed and self.ratio < self.loosest - RECLOSE
            if self.s.extra_gestures and self.ratio < limit and (self.shape.closing or shape in ("rest", "volume")):
                self.fist = True
            if self.waiting:
                self.tightest = min(self.tightest, self.ratio)
                if opened or self.ratio > max(self.tightest + REOPEN, limit * PART_OPEN):
                    # A quick pinch that ended while we waited to see if it was
                    # a fist or a zoom. It was neither, so click now.
                    quick = self.waiting >= CONFIRM_FRAMES and self.armed and not self.fist
                    self.waiting = 0
                    if quick:
                        return self._press(t)
        else:
            self.tightest = min(self.tightest, self.ratio)
            part = opened or not self.dragging and self.ratio > max(self.tightest + REOPEN, limit * PART_OPEN)
            opened = self.ratio > limit * LET_GO or part and self._palm_still(gx, gy, t)
        if self.s.extra_gestures and not self.down:
            right = self._right_click(t)
            if right is not None:
                self.closed_frames = 0
                return right
        # Fingers half out of the picture are guesses, and often look pinched.
        in_view = all(EDGE < v < 1 - EDGE for i in (THUMB_TIP, INDEX_TIP) for v in hand[i])
        if closed and not in_view:
            self.armed = False
        self.closed_frames = self.closed_frames + 1 if closed else 0
        if closed and self.armed and not self.down:
            self.tightest = min(self.tightest, self.ratio) if self.waiting else self.ratio
            self.waiting += 1
        self.open_frames = self.open_frames + 1 if opened else 0

        if not opened:
            # If a second, open hand is up, wait a moment: it may be a zoom.
            maybe_zoom = other is not None and t - self.was_open[1] < ZOOM_TOGETHER
            maybe_fist = self.s.extra_gestures and self.shape.curled
            wait = CONFIRM_FRAMES + max(6 if maybe_zoom else 0, FIST_FRAMES if maybe_fist else 0)
            return self._pinching(x, y, gx, gy, t, wait)

        actions = []
        self.fist = False
        if self.frozen is not None:
            if self.open_frames < (DROP_FRAMES if self.dragging else CONFIRM_FRAMES):
                return []    # opening nudges the palm: drop it where it was held
            if self.dragging:
                self.last_click = (-9.0, 0.0, 0.0, 1)   # a drop is not half a double-click
            if self.down:
                self.armed, self.loosest = True, self.ratio   # let go, so the next pinch counts
            actions += self.release()
            self.frozen = None
            self._glide_from(x, y, t)
            self.history.clear()
        ready = self.open_frames >= CONFIRM_FRAMES and in_view and t - self.arrived >= SETTLE
        self.armed = self.armed or ready
        if ready and self.s.extra_gestures and self.middle_ratio > limit * OPEN_FACTOR:
            self.right_armed = True

        x, y = self._apply_glide(x, y, t)
        self.history.append((t, x, y))
        while t - self.history[0][0] > 0.5:
            self.history.popleft()
        self.pos = (x, y)
        actions.append(("move", x, y))
        return actions

    def _palm_still(self, gx, gy, t):
        """Is the hand resting, not on its way somewhere with something held?"""
        if not self.dragging:
            return self.palms and self._travel(self.palms[0], gx, gy) < DRAG_START
        recent = [p for p in self.palms if t - p[0] <= STILL_TIME]
        return t - self.palms[0][0] >= STILL_TIME and all(self._travel(p, gx, gy) < STILL for p in recent)

    def _travel(self, start, gx, gy):
        return math.hypot(gx - start[1], gy - start[2]) * self.s.speed

    def _aim(self, t):
        """Where you pointed just before the pinch, which drags the fingertip."""
        aim = None
        for when, x, y in self.history:
            if when <= t - AIM_LOOKBACK or aim is None:
                aim = (x, y)
        return aim

    def _pinching(self, x, y, gx, gy, t, confirm):
        """Fingers are close or closing: hold the cursor, press once."""
        actions = []
        if self.frozen is None:
            self.frozen = self.pos = self._aim(t) or self._apply_glide(x, y, t)
            actions.append(("move", *self.pos))
        if self.armed and self.closed_frames >= confirm and not self.fist:
            actions += self._press(t)
        return actions + self._drag(gx, gy, t)

    def _press(self, t):
        self.armed, self.waiting = False, 0
        self.down, self.down_time, self.grab, self.tightest = True, t, None, self.ratio
        self.palms = deque([(t, self.gx.value, self.gy.value)])
        when, px, py, count = self.last_click
        if count == 1 and t - when < DOUBLE_TIME and math.dist(self.pos, (px, py)) < DOUBLE_REACH:
            self.frozen = self.pos = (px, py)   # the same spot, or macOS sees two single clicks
            count = 2
        else:
            count = 1
        self.last_click = (t, *self.pos, count)
        return [("down", *self.pos, count)]

    def _drag(self, gx, gy, t):
        """The palm steers a drag, because pinching does not move the palm."""
        if not self.down:
            return []
        self.palms.append((t, gx, gy))
        if t - self.down_time < DRAG_AFTER:
            return []
        if self.grab is None:
            self.grab = (gx, gy)
            if self._travel(self.palms[0], gx, gy) > DRAG_EARLY:
                self.dragging, self.grab = True, self.palms[0][1:]    # catch up with the hand
        dx, dy = (gx - self.grab[0]) * self.s.speed, (gy - self.grab[1]) * self.s.speed
        if not self.dragging:
            if math.hypot(dx, dy) < DRAG_START:
                return []
            self.dragging, self.grab = True, (gx, gy)
            return []
        self.pos = self._clamp(self.frozen[0] + dx, self.frozen[1] + dy)
        return [("drag", *self.pos)]

    def _right_click(self, t):
        """Thumb and middle finger. The index comes along a little, so the
        middle one only has to be clearly closer. A thumb resting on a curled
        middle finger is how people point: there the tip stays near the palm.
        Returns None when this is not a right-click."""
        touching = (self.middle_ratio < self.s.pinch_distance and self.middle_ratio < self.ratio - 0.08
                    and self.shape.reach[1] > 1.2 and max(self.shape.straight[2:]) > 0.8)
        if not touching:
            self.right_frames = 0
            return None
        self.right_frames += 1
        if self.right_armed and self.right_frames >= CONFIRM_FRAMES + 1:
            self.armed = self.right_armed = False
            return [("right", *(self._aim(t) or self.pos))]
        return []

    def _glide_from(self, x, y, t):
        self.offset = (self.pos[0] - x, self.pos[1] - y, t)

    def _apply_glide(self, x, y, t):
        if self.offset is not None:
            dx, dy, start = self.offset
            left = 1 - (t - start) / GLIDE
            if left <= 0:
                self.offset = None
            else:
                left = left * left * (3 - 2 * left)
                x, y = x + dx * left, y + dy * left
        return self._clamp(x, y)

    # Hand shapes: the cursor holds still in all of these

    def _rest(self, gx, gy, t):
        return []

    def _scroll(self, gx, gy, t):
        """The page follows the hand, like a finger on a phone."""
        step = (gy - self.anchor[1]) * 3 * self.s.scroll_speed
        if abs(step) < 1.5:
            return []
        self.anchor = (gx, gy)
        return [("scroll", round(step))]

    def _swipe(self, gx, gy, t):
        """Sideways opens the app switcher and steps through it; dropping the
        three fingers picks the app. Up opens Mission Control, once."""
        dx, dy = (gx - self.anchor[0]) / self.w, (gy - self.anchor[1]) / self.h
        if not self.switching and not self.went_up and -dy > SWIPE_UP and -dy > abs(dx):
            self.went_up = True
            return [("key", "mission_control")]
        steps = 0 if self.went_up else int(dx / APP_STEP)
        if not steps:
            return []
        self.switching = True
        self.anchor = (self.anchor[0] + steps * APP_STEP * self.w, self.anchor[1])
        return [("key", "app_next" if steps > 0 else "app_previous")] * abs(steps)

    def _volume(self, gx, gy, t):
        steps = int((self.anchor[1] - gy) / (VOLUME_STEP * self.h))
        self.anchor = (gx, self.anchor[1] - steps * VOLUME_STEP * self.h)
        return [("key", "volume_up" if steps > 0 else "volume_down")] * abs(steps)

    # Two hands

    def _zooming(self, hand, other, other_shape):
        """Both hands closing together for a few frames starts it; opening ends
        it. A second hand that just rests in view, half closed, does not."""
        limit = self.s.pinch_distance * (1.8 if self.mode == "zoom" else 1.25)
        both = other is not None and not self.dragging and "rest" not in (self.shape.name, other_shape.name) and all(
            pinch_ratio(p, self.aspect) < limit for p in (hand, other))
        if self.mode == "zoom":
            self.zoom_lost = 0 if both else self.zoom_lost + 1
            if self.zoom_lost < 8:
                return True
            self._enter("point", self.fx.value, self.fy.value, self.last_seen)
            self.zoom_frames, self.spread = 0, None
            return False
        together = self.last_seen - min(self.was_open) < ZOOM_TOGETHER
        self.zoom_frames = self.zoom_frames + 1 if both and (together or self.zoom_frames) else 0
        if self.zoom_frames >= 3:
            self._enter("zoom", 0, 0, self.last_seen)
            self.zoom_lost, self.spread = 0, None
        return self.mode == "zoom"

    def _zoom(self, hand, other):
        if other is None:
            return []
        a, b = hand[INDEX_TIP], other[INDEX_TIP]
        spread = max(0.02, math.hypot((a[0] - b[0]) * self.aspect, a[1] - b[1]))
        if self.spread is None:
            self.spread = spread
        actions = []
        while spread >= self.spread * ZOOM_STEP:
            self.spread *= ZOOM_STEP
            actions.append(("key", "zoom_in"))
        while spread <= self.spread / ZOOM_STEP:
            self.spread /= ZOOM_STEP
            actions.append(("key", "zoom_out"))
        return actions
