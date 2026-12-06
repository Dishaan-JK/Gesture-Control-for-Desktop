"""Pinch-arm and directional hand-flick recognizer."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from .pinch_hold import measure_pinch_ratio


class Phase(Enum):
    WAIT_PINCH = "pinch thumb and index"
    PINCHING = "hold the pinch"
    ARMED = "flick sideways, then release"
    WAIT_RELEASE = "release hand, then try again"
    WAIT_NEUTRAL = "release pinch to rearm"


@dataclass(frozen=True)
class FlickResult:
    triggered: bool
    status: str
    pinch_ratio: float | None = None
    travel_in_palm_widths: float | None = None


@dataclass(frozen=True)
class FlickSettings:
    direction: str = "any"
    pinch_ratio: float = 0.30
    release_ratio: float = 0.55
    hold_seconds: float = 0.12
    flick_window_seconds: float = 1.5
    travel_palm_widths: float = 0.20
    cooldown_seconds: float = 1.0


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class FlickRecognizer:
    """Recognize a held thumb-index pinch followed by a lateral release.

    Coordinates are converted to camera pixels so palm scale and motion use
    the same units. ``direction`` is in the unmirrored camera image.
    """

    def __init__(self, settings: FlickSettings | None = None) -> None:
        self.settings = settings or FlickSettings()
        if self.settings.direction not in {"left", "right", "any"}:
            raise ValueError("direction must be 'left', 'right', or 'any'")
        self.reset()

    def reset(self) -> None:
        self.phase = Phase.WAIT_PINCH
        self.pinch_started: float | None = None
        self.armed_at: float | None = None
        self.start_x = 0.0
        self.start_index_relative_x = 0.0
        self.start_palm_width = 1.0
        self.movement_frames = 0
        self.movement_seen = False
        self.release_seen = False
        self.cooldown_until = 0.0
        self.neutral_since: float | None = None

    def hand_lost(self) -> None:
        """Discard partial gestures while preserving post-trigger cooldown."""
        if self.phase is Phase.WAIT_NEUTRAL:
            self.neutral_since = None
            return
        self.phase = Phase.WAIT_PINCH
        self.pinch_started = None
        self.armed_at = None

    def pinch_is_held(self, landmarks: object, frame_width: int, frame_height: int) -> bool:
        """Return whether the current frame has the thumb-index pinch pose."""
        pinch_ratio = measure_pinch_ratio(landmarks, frame_width, frame_height)
        return pinch_ratio is not None and pinch_ratio <= self.settings.pinch_ratio

    def update(self, landmarks: object, frame_width: int, frame_height: int, now: float) -> FlickResult:
        points = [(float(point.x) * frame_width, float(point.y) * frame_height) for point in landmarks]
        if len(points) < 21:
            self.reset()
            return FlickResult(False, "hand tracking lost")

        palm_width = _distance(points[5], points[17])
        if palm_width < 8.0:
            self.hand_lost()
            return FlickResult(False, "move hand closer to camera")
        pinch_ratio = _distance(points[4], points[8]) / palm_width
        pinched = pinch_ratio <= self.settings.pinch_ratio
        open_hand = pinch_ratio >= self.settings.release_ratio
        palm_center_x = (points[0][0] + points[5][0] + points[9][0] + points[13][0] + points[17][0]) / 5.0
        index_relative_x = points[8][0] - palm_center_x

        if self.phase is Phase.WAIT_NEUTRAL:
            if not pinched:
                if self.neutral_since is None:
                    self.neutral_since = now
                if now >= self.cooldown_until and now - self.neutral_since >= 0.18:
                    self.phase = Phase.WAIT_PINCH
            else:
                self.neutral_since = None
            return FlickResult(False, self.phase.value, pinch_ratio)

        if self.phase is Phase.WAIT_PINCH:
            if pinched:
                self.phase = Phase.PINCHING
                self.pinch_started = now
            return FlickResult(False, self.phase.value, pinch_ratio)

        if self.phase is Phase.PINCHING:
            if not pinched:
                self.phase = Phase.WAIT_PINCH
                self.pinch_started = None
            elif self.pinch_started is not None and now - self.pinch_started >= self.settings.hold_seconds:
                self.phase = Phase.ARMED
                self.armed_at = now
                self.start_x = palm_center_x
                self.start_index_relative_x = index_relative_x
                self.start_palm_width = palm_width
                self.movement_frames = 0
                self.movement_seen = False
                self.release_seen = False
            return FlickResult(False, self.phase.value, pinch_ratio)

        if self.phase is Phase.WAIT_RELEASE:
            if not pinched:
                self.phase = Phase.WAIT_PINCH
            return FlickResult(False, self.phase.value, pinch_ratio)

        assert self.phase is Phase.ARMED
        scale = max(self.start_palm_width, palm_width)
        palm_travel = (palm_center_x - self.start_x) / scale
        finger_travel = (index_relative_x - self.start_index_relative_x) / scale
        if self.settings.direction == "any":
            signed_travel = max(abs(palm_travel), abs(finger_travel))
        else:
            direction_sign = 1.0 if self.settings.direction == "right" else -1.0
            signed_travel = max(direction_sign * palm_travel, direction_sign * finger_travel)
        elapsed = now - (self.armed_at if self.armed_at is not None else now)
        if elapsed > self.settings.flick_window_seconds:
            self.phase = Phase.WAIT_RELEASE if pinched else Phase.WAIT_PINCH
            return FlickResult(False, self.phase.value, pinch_ratio, signed_travel)
        if signed_travel >= self.settings.travel_palm_widths:
            self.movement_frames += 1
            if self.movement_frames >= 2:
                self.movement_seen = True
        else:
            self.movement_frames = 0
        if open_hand:
            self.release_seen = True
        if self.movement_seen and self.release_seen:
            self.phase = Phase.WAIT_NEUTRAL
            self.cooldown_until = now + self.settings.cooldown_seconds
            self.neutral_since = None
            return FlickResult(True, "flick detected", pinch_ratio, signed_travel)
        if self.movement_seen and not self.release_seen:
            status = "release thumb-index pinch"
        elif self.release_seen and not self.movement_seen:
            direction = "sideways" if self.settings.direction == "any" else self.settings.direction
            status = f"move hand {direction}"
        else:
            status = f"flick {self.settings.direction}, then release"
        return FlickResult(False, status, pinch_ratio, signed_travel)
