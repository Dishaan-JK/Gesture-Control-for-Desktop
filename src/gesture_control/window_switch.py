"""Recognize a deliberate, axis-aligned palm swipe for window switching."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum


class Phase(Enum):
    WAIT_POSE = "show index and middle fingers"
    HOLD_POSE = "hold two fingers, then move hand"
    ARMED = "move palm clearly horizontally or vertically"
    WAIT_NEUTRAL = "lower hand to rearm"


@dataclass(frozen=True)
class WindowWaveResult:
    pose: bool
    triggered: bool
    status: str


class TwoFingerWaveRecognizer:
    """Require a held two-finger pose and coherent palm movement on one axis."""

    def __init__(
        self,
        *,
        hold_seconds: float = 0.12,
        pose_release_seconds: float = 0.16,
        wave_window_seconds: float = 0.85,
        travel_palm_widths: float = 0.65,
        axis_lock_palm_widths: float = 0.16,
        axis_dominance_ratio: float = 1.35,
        max_cross_axis_ratio: float = 0.70,
        minimum_step_palm_widths: float = 0.012,
        cooldown_seconds: float = 0.85,
        neutral_seconds: float = 0.20,
        smoothing: float = 0.45,
    ) -> None:
        self.hold_seconds = hold_seconds
        self.pose_release_seconds = pose_release_seconds
        self.wave_window_seconds = wave_window_seconds
        self.travel_palm_widths = travel_palm_widths
        self.axis_lock_palm_widths = axis_lock_palm_widths
        self.axis_dominance_ratio = axis_dominance_ratio
        self.max_cross_axis_ratio = max_cross_axis_ratio
        self.minimum_step_palm_widths = minimum_step_palm_widths
        self.cooldown_seconds = cooldown_seconds
        self.neutral_seconds = neutral_seconds
        self.smoothing = smoothing
        self.reset()

    def reset(self) -> None:
        self.phase = Phase.WAIT_POSE
        self.pose_started: float | None = None
        self.anchor_x = 0.0
        self.anchor_y = 0.0
        self.anchor_width = 1e-6
        self.anchor_at = 0.0
        self.filtered_x: float | None = None
        self.filtered_y: float | None = None
        self.axis: str | None = None
        self.axis_direction = 0
        self.candidate_axis: str | None = None
        self.candidate_direction = 0
        self.candidate_frames = 0
        self.previous_axis_travel = 0.0
        self.movement_frames = 0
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
                self.filtered_x = None
                self.filtered_y = None
                return WindowWaveResult(False, False, self.phase.value)
            return WindowWaveResult(False, False, self.phase.value)

        if not two_finger_pose:
            if self.phase in {Phase.HOLD_POSE, Phase.ARMED}:
                if self.pose_lost_since is None:
                    self.pose_lost_since = now
                if now - self.pose_lost_since <= self.pose_release_seconds:
                    return WindowWaveResult(True, False, self.phase.value)
            self.reset()
            return WindowWaveResult(False, False, self.phase.value)

        resumed_after_tracking_gap = self.pose_lost_since is not None
        self.pose_lost_since = None
        if resumed_after_tracking_gap:
            self.filtered_x = palm_x
            self.filtered_y = palm_y
            if self.phase is Phase.ARMED:
                self._rebase_motion(palm_x, palm_y, palm_width, now)
            return WindowWaveResult(True, False, self.phase.value)

        self._filter_palm(palm_x, palm_y)
        filtered_x = self.filtered_x if self.filtered_x is not None else palm_x
        filtered_y = self.filtered_y if self.filtered_y is not None else palm_y

        if self.phase is Phase.WAIT_POSE:
            self.phase = Phase.HOLD_POSE
            self.pose_started = now
            self.filtered_x = palm_x
            self.filtered_y = palm_y
            return WindowWaveResult(True, False, self.phase.value)

        if self.phase is Phase.HOLD_POSE:
            if self.pose_started is None or now - self.pose_started < self.hold_seconds:
                return WindowWaveResult(True, False, self.phase.value)
            self.phase = Phase.ARMED
            self._rebase_motion(filtered_x, filtered_y, palm_width, now)
            return WindowWaveResult(True, False, self.phase.value)

        elapsed = now - self.anchor_at
        if elapsed > self.wave_window_seconds:
            self._rebase_motion(filtered_x, filtered_y, palm_width, now)
            return WindowWaveResult(True, False, self.phase.value)

        horizontal = abs(filtered_x - self.anchor_x) / max(self.anchor_width, palm_width, 1e-6)
        vertical = abs(filtered_y - self.anchor_y) / max(self.anchor_width, palm_width, 1e-6)
        self._lock_axis(horizontal, vertical, filtered_x, filtered_y)

        travel = self._axis_travel(filtered_x, filtered_y)
        if self.axis is not None:
            cross_travel = vertical if self.axis == "horizontal" else horizontal
            cross_limit = max(
                travel * self.max_cross_axis_ratio,
                self.axis_lock_palm_widths * 0.7,
            )
            if cross_travel > cross_limit:
                self._reset_axis_tracking()
                return WindowWaveResult(True, False, self.phase.value)

            if travel - self.previous_axis_travel >= self.minimum_step_palm_widths:
                self.movement_frames += 1
                self.previous_axis_travel = travel
            elif travel < self.previous_axis_travel - 0.08:
                self._reset_axis_tracking()
                return WindowWaveResult(True, False, self.phase.value)

            if travel >= self.travel_palm_widths and self.movement_frames >= 2:
                self.phase = Phase.WAIT_NEUTRAL
                self.cooldown_until = now + self.cooldown_seconds
                self.neutral_since = None
                return WindowWaveResult(True, True, self.phase.value)

        return WindowWaveResult(True, False, self.phase.value)

    def _filter_palm(self, palm_x: float, palm_y: float) -> None:
        if self.filtered_x is None or self.filtered_y is None:
            self.filtered_x = palm_x
            self.filtered_y = palm_y
            return
        self.filtered_x += self.smoothing * (palm_x - self.filtered_x)
        self.filtered_y += self.smoothing * (palm_y - self.filtered_y)

    def _rebase_motion(self, palm_x: float, palm_y: float, palm_width: float, now: float) -> None:
        self.anchor_x = palm_x
        self.anchor_y = palm_y
        self.anchor_width = max(palm_width, 1e-6)
        self.anchor_at = now
        self._reset_axis_tracking()

    def _reset_axis_tracking(self) -> None:
        self.axis = None
        self.axis_direction = 0
        self.candidate_axis = None
        self.candidate_direction = 0
        self.candidate_frames = 0
        self.previous_axis_travel = 0.0
        self.movement_frames = 0

    def _lock_axis(
        self,
        horizontal: float,
        vertical: float,
        palm_x: float,
        palm_y: float,
    ) -> None:
        if self.axis is not None:
            return
        if horizontal >= self.axis_lock_palm_widths and horizontal >= vertical * self.axis_dominance_ratio:
            candidate_axis = "horizontal"
            candidate_direction = 1 if palm_x >= self.anchor_x else -1
        elif vertical >= self.axis_lock_palm_widths and vertical >= horizontal * self.axis_dominance_ratio:
            candidate_axis = "vertical"
            candidate_direction = 1 if palm_y >= self.anchor_y else -1
        else:
            self.candidate_axis = None
            self.candidate_direction = 0
            self.candidate_frames = 0
            return

        if (candidate_axis, candidate_direction) == (self.candidate_axis, self.candidate_direction):
            self.candidate_frames += 1
        else:
            self.candidate_axis = candidate_axis
            self.candidate_direction = candidate_direction
            self.candidate_frames = 1
        if self.candidate_frames >= 2:
            self.axis = candidate_axis
            self.axis_direction = candidate_direction
            self.previous_axis_travel = 0.0
            self.movement_frames = 0

    def _axis_travel(self, palm_x: float, palm_y: float) -> float:
        if self.axis == "horizontal":
            displacement = palm_x - self.anchor_x
        elif self.axis == "vertical":
            displacement = palm_y - self.anchor_y
        else:
            return 0.0
        return self.axis_direction * displacement / max(self.anchor_width, 1e-6)


def _two_finger_pose(landmarks, palm_scale: float) -> bool:
    def extended(mcp: int, pip: int, tip: int) -> bool:
        extension = _distance3(landmarks[mcp], landmarks[tip]) / palm_scale
        angle = _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip])
        return extension >= 0.55 and angle >= 145.0

    def curled(mcp: int, pip: int, tip: int) -> bool:
        extension = _distance3(landmarks[mcp], landmarks[tip]) / palm_scale
        angle = _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip])
        return angle < 135.0 or extension < 0.55

    return (
        extended(5, 6, 8)
        and extended(9, 10, 12)
        and curled(13, 14, 16)
        and curled(17, 18, 20)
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
