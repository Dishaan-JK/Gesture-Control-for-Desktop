"""Recognize a thumb-index pinch held long enough to drag with the mouse."""

from __future__ import annotations

import math
from dataclasses import dataclass


def measure_pinch_ratio(landmarks: object, frame_width: int, frame_height: int) -> float | None:
    """Return thumb-index fingertip distance as a fraction of palm width."""
    if len(landmarks) < 21:
        return None
    points = {}
    for index in (4, 5, 8, 17):
        point = landmarks[index]
        points[index] = (float(point.x) * frame_width, float(point.y) * frame_height)
    palm_width = math.hypot(
        points[5][0] - points[17][0],
        points[5][1] - points[17][1],
    )
    if palm_width < 8.0:
        return None
    return math.hypot(
        points[4][0] - points[8][0],
        points[4][1] - points[8][1],
    ) / palm_width


@dataclass(frozen=True)
class PinchHoldResult:
    active: bool
    pressed: bool = False
    released: bool = False
    consumed: bool = False


class PinchHoldRecognizer:
    """Require an open thumb-index gap before a one-second hold can start."""

    def __init__(
        self,
        *,
        pinch_ratio: float = 0.30,
        release_ratio: float = 0.55,
        hold_seconds: float = 1.0,
        tracking_grace_seconds: float = 0.16,
        release_confirm_seconds: float = 0.06,
    ) -> None:
        self.pinch_ratio = pinch_ratio
        self.release_ratio = release_ratio
        self.hold_seconds = hold_seconds
        self.tracking_grace_seconds = tracking_grace_seconds
        self.release_confirm_seconds = release_confirm_seconds
        self.reset()

    def reset(self) -> None:
        self.armed = False
        self.pinch_started: float | None = None
        self.active = False
        self.lost_since: float | None = None
        self.release_started: float | None = None

    def update(self, ratio: float | None, now: float) -> PinchHoldResult:
        if ratio is None:
            if not self.active:
                self.reset()
                return PinchHoldResult(False)
            if self.lost_since is None:
                self.lost_since = now
            if now - self.lost_since >= self.tracking_grace_seconds:
                self.reset()
                return PinchHoldResult(False, released=True, consumed=True)
            return PinchHoldResult(True, consumed=True)

        self.lost_since = None
        if self.active:
            if ratio >= self.release_ratio:
                if self.release_started is None:
                    self.release_started = now
                if now - self.release_started >= self.release_confirm_seconds:
                    self.reset()
                    return PinchHoldResult(False, released=True, consumed=True)
            else:
                self.release_started = None
            return PinchHoldResult(True, consumed=True)

        if ratio >= self.release_ratio:
            held_long_enough = (
                self.armed
                and self.pinch_started is not None
                and now - self.pinch_started >= self.hold_seconds
            )
            self.armed = True
            self.pinch_started = None
            return PinchHoldResult(
                False,
                pressed=held_long_enough,
                released=held_long_enough,
                consumed=held_long_enough,
            )

        if not self.armed:
            return PinchHoldResult(False)

        if ratio > self.pinch_ratio:
            self.pinch_started = None
            return PinchHoldResult(False)

        if self.pinch_started is None:
            self.pinch_started = now
        if now - self.pinch_started >= self.hold_seconds:
            self.active = True
            self.release_started = None
            return PinchHoldResult(True, pressed=True, consumed=True)
        return PinchHoldResult(False)
