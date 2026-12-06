"""Recognize two-finger window switching and four-finger Overview poses."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum


class Phase(Enum):
    WAIT_POSE = "show index and middle fingers"
    HOLD_POSE = "hold two fingers, then move hand"
    ARMED = "move hand horizontally or vertically"
    WAIT_NEUTRAL = "lower hand to rearm"


@dataclass(frozen=True)
class WindowWaveResult:
    pose: bool
    triggered: bool
    status: str


@dataclass(frozen=True)
class FourFingerOverviewResult:
    pose: bool
    opened: bool
    status: str


class TwoFingerWaveRecognizer:
    """Detect palm movement while index and middle fingers are extended."""

    def __init__(
        self,
        *,
        hold_seconds: float = 0.10,
        pose_release_seconds: float = 0.16,
        wave_window_seconds: float = 0.75,
        travel_palm_widths: float = 0.55,
        cooldown_seconds: float = 0.85,
        neutral_seconds: float = 0.20,
    ) -> None:
        self.hold_seconds = hold_seconds
        self.pose_release_seconds = pose_release_seconds
        self.wave_window_seconds = wave_window_seconds
        self.travel_palm_widths = travel_palm_widths
        self.cooldown_seconds = cooldown_seconds
        self.neutral_seconds = neutral_seconds
        self.reset()

    def reset(self) -> None:
        self.phase = Phase.WAIT_POSE
        self.pose_started: float | None = None
        self.anchor_x = 0.0
        self.anchor_y = 0.0
        self.anchor_width = 1e-6
        self.anchor_at = 0.0
        self.cooldown_until = 0.0
        self.neutral_since: float | None = None
        self.pose_lost_since: float | None = None

    def hand_lost(self, now: float) -> WindowWaveResult:
        if self.phase is Phase.WAIT_NEUTRAL:
            self.neutral_since = None
            return WindowWaveResult(False, False, self.phase.value)
        if self.phase in {Phase.HOLD_POSE, Phase.ARMED}:
            if self.pose_lost_since is None:
                self.pose_lost_since = now
            if now - self.pose_lost_since <= self.pose_release_seconds:
                return WindowWaveResult(True, False, self.phase.value)
        self.reset()
        return WindowWaveResult(False, False, self.phase.value)

    def update(self, image_landmarks, world_landmarks, now: float) -> WindowWaveResult:
        if len(image_landmarks) < 21 or len(world_landmarks) < 21:
            return self.hand_lost(now)

        palm_scale = _distance3(world_landmarks[5], world_landmarks[17])
        if palm_scale <= 1e-5:
            return self.hand_lost(now)

        two_finger_pose = _two_finger_pose(world_landmarks, palm_scale)
        palm_x = sum(float(image_landmarks[index].x) for index in (0, 5, 9, 13, 17)) / 5.0
        palm_y = sum(float(image_landmarks[index].y) for index in (0, 5, 9, 13, 17)) / 5.0
        palm_width = math.hypot(
            float(image_landmarks[5].x) - float(image_landmarks[17].x),
            float(image_landmarks[5].y) - float(image_landmarks[17].y),
        )

        if self.phase is Phase.WAIT_NEUTRAL:
            if two_finger_pose:
                self.neutral_since = None
                self.pose_lost_since = None
                return WindowWaveResult(True, False, self.phase.value)
            if self.neutral_since is None:
                self.neutral_since = now
            if now >= self.cooldown_until and now - self.neutral_since >= self.neutral_seconds:
                self.phase = Phase.WAIT_POSE
                self.pose_started = None
                return WindowWaveResult(False, False, self.phase.value)
            return WindowWaveResult(True, False, self.phase.value)

        if two_finger_pose:
            self.pose_lost_since = None
        elif self.phase in {Phase.HOLD_POSE, Phase.ARMED}:
            if self.pose_lost_since is None:
                self.pose_lost_since = now
            if now - self.pose_lost_since <= self.pose_release_seconds:
                return WindowWaveResult(True, False, self.phase.value)
            self.reset()
            return WindowWaveResult(False, False, self.phase.value)
        else:
            return WindowWaveResult(False, False, self.phase.value)

        if self.phase is Phase.WAIT_POSE:
            self.phase = Phase.HOLD_POSE
            self.pose_started = now
            self.anchor_x = palm_x
            self.anchor_y = palm_y
            self.anchor_width = max(palm_width, 1e-6)
            self.anchor_at = now
            return WindowWaveResult(True, False, self.phase.value)

        if self.phase is Phase.HOLD_POSE:
            if self.pose_started is not None and now - self.pose_started >= self.hold_seconds:
                self.phase = Phase.ARMED

        elapsed = now - self.anchor_at
        if elapsed > self.wave_window_seconds:
            self.anchor_x = palm_x
            self.anchor_y = palm_y
            self.anchor_width = max(palm_width, 1e-6)
            self.anchor_at = now
            elapsed = 0.0

        image_palm_scale = max(self.anchor_width, palm_width, 1e-6)
        horizontal_travel = abs(palm_x - self.anchor_x) / image_palm_scale
        vertical_travel = abs(palm_y - self.anchor_y) / image_palm_scale
        travel = max(horizontal_travel, vertical_travel)
        if self.phase is Phase.ARMED and elapsed > 0.0 and travel >= self.travel_palm_widths:
            self.phase = Phase.WAIT_NEUTRAL
            self.cooldown_until = now + self.cooldown_seconds
            self.neutral_since = None
            return WindowWaveResult(True, True, self.phase.value)

        return WindowWaveResult(True, False, self.phase.value)


class FourFingerOverviewRecognizer:
    """Open a clickable window overview while a four-finger pose is held."""

    def __init__(
        self,
        *,
        hold_seconds: float = 0.10,
        pose_release_seconds: float = 0.16,
    ) -> None:
        self.hold_seconds = hold_seconds
        self.pose_release_seconds = pose_release_seconds
        self.reset()

    def reset(self) -> None:
        self.active = False
        self.pose_started: float | None = None
        self.pose_lost_since: float | None = None

    def hand_lost(self, now: float) -> FourFingerOverviewResult:
        if self.pose_started is not None:
            if self.pose_lost_since is None:
                self.pose_lost_since = now
            if now - self.pose_lost_since <= self.pose_release_seconds:
                return FourFingerOverviewResult(
                    True,
                    False,
                    "overview open; click a window" if self.active else "hold four fingers briefly",
                )
        self.reset()
        return FourFingerOverviewResult(False, False, "show four fingers")

    def update(self, image_landmarks, world_landmarks, now: float) -> FourFingerOverviewResult:
        if len(image_landmarks) < 21 or len(world_landmarks) < 21:
            return self.hand_lost(now)

        world_palm_width = _distance3(world_landmarks[5], world_landmarks[17])
        if world_palm_width <= 1e-5:
            return self.hand_lost(now)

        if not _four_finger_pose(world_landmarks, world_palm_width):
            if self.pose_started is not None:
                if self.pose_lost_since is None:
                    self.pose_lost_since = now
                if now - self.pose_lost_since <= self.pose_release_seconds:
                    return FourFingerOverviewResult(
                        True,
                        False,
                        "overview open; click a window" if self.active else "hold four fingers briefly",
                    )
            self.reset()
            return FourFingerOverviewResult(False, False, "show four fingers")

        self.pose_lost_since = None
        if not self.active:
            if self.pose_started is None:
                self.pose_started = now
                return FourFingerOverviewResult(True, False, "hold four fingers briefly")
            if now - self.pose_started < self.hold_seconds:
                return FourFingerOverviewResult(True, False, "hold four fingers briefly")
            self.active = True
            return FourFingerOverviewResult(True, True, "overview open; click a window")

        return FourFingerOverviewResult(True, False, "overview open; click a window")


def _two_finger_pose(landmarks, palm_scale: float) -> bool:
    def extended(mcp: int, pip: int, tip: int) -> bool:
        extension = _distance3(landmarks[mcp], landmarks[tip]) / palm_scale
        angle = _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip])
        return extension >= 0.50 and angle >= 135.0

    def curled(mcp: int, pip: int, tip: int) -> bool:
        extension = _distance3(landmarks[mcp], landmarks[tip]) / palm_scale
        angle = _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip])
        return angle < 150.0 or extension < 0.78

    return (
        extended(5, 6, 8)
        and extended(9, 10, 12)
        and curled(13, 14, 16)
        and curled(17, 18, 20)
    )


def _four_finger_pose(landmarks, palm_scale: float) -> bool:
    def extended(mcp: int, pip: int, tip: int) -> bool:
        extension = _distance3(landmarks[mcp], landmarks[tip]) / palm_scale
        angle = _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip])
        return extension >= 0.50 and angle >= 135.0

    return all(
        extended(mcp, pip, tip)
        for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))
    )


def _distance3(a, b) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _joint_angle(a, b, c) -> float:
    ab = (a.x - b.x, a.y - b.y, a.z - b.z)
    cb = (c.x - b.x, c.y - b.y, c.z - b.z)
    ab_length = math.sqrt(sum(value * value for value in ab))
    cb_length = math.sqrt(sum(value * value for value in cb))
    if ab_length <= 1e-8 or cb_length <= 1e-8:
        return 0.0
    cosine = sum(x * y for x, y in zip(ab, cb, strict=True)) / (ab_length * cb_length)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
