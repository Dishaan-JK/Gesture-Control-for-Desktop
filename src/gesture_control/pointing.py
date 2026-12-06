"""Debounced index-point pose detector for continuous cursor control."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class PointingResult:
    active: bool
    candidate: bool
    x: float
    y: float
    index_extension: float
    index_angle_degrees: float
    index_advantage: float
    curled_fingers: int
    thumb_extension: float = 0.0


class PointingDetector:
    """Detect a held index-point pose."""

    def __init__(
        self,
        *,
        hold_seconds: float = 0.08,
        release_seconds: float = 0.40,
        tracking_grace_seconds: float = 0.80,
        thumb_extension_min: float = 0.50,
    ) -> None:
        self.hold_seconds = hold_seconds
        self.release_seconds = release_seconds
        self.tracking_grace_seconds = tracking_grace_seconds
        self.thumb_extension_min = thumb_extension_min
        self.active = False
        self.candidate_since: float | None = None
        self.release_since: float | None = None
        self.last_seen_at: float | None = None
        self.last_result: PointingResult | None = None

    def reset(self) -> None:
        self.active = False
        self.candidate_since = None
        self.release_since = None
        self.last_seen_at = None
        self.last_result = None

    def hand_missing(self, now: float) -> PointingResult | None:
        """Keep a recent point lock through brief landmark detector dropouts."""
        if self.last_seen_at is None or self.last_result is None:
            return None
        if now - self.last_seen_at > self.tracking_grace_seconds:
            self.reset()
            return None

        previous = self.last_result
        if previous.active:
            return PointingResult(
                active=True,
                candidate=False,
                x=previous.x,
                y=previous.y,
                index_extension=previous.index_extension,
                index_angle_degrees=previous.index_angle_degrees,
                index_advantage=previous.index_advantage,
                curled_fingers=previous.curled_fingers,
                thumb_extension=previous.thumb_extension,
            )
        if previous.candidate:
            # Do not count unseen frames toward the pose hold duration.
            self.candidate_since = None
            return previous
        return None

    def update(
        self,
        image_landmarks,
        world_landmarks,
        now: float,
    ) -> PointingResult:
        if len(image_landmarks) < 21 or len(world_landmarks) < 21:
            self.reset()
            return PointingResult(False, False, 0.0, 0.0, 0.0, 0.0, 0.0, 0)

        scale = _distance3(world_landmarks[5], world_landmarks[17])
        if scale <= 1e-5:
            self.reset()
            return PointingResult(False, False, 0.0, 0.0, 0.0, 0.0, 0.0, 0)

        index_extension = _distance3(world_landmarks[5], world_landmarks[8]) / scale
        index_angle = _joint_angle(world_landmarks[5], world_landmarks[6], world_landmarks[8])
        palm_center_points = [
            world_landmarks[5],
            world_landmarks[9],
            world_landmarks[13],
            world_landmarks[17],
        ]
        thumb_palm_distance = (
            _distance_to_centroid3(world_landmarks[4], palm_center_points) / scale
        )
        other_fingers = ((9, 10, 12), (13, 14, 16), (17, 18, 20))
        other_extensions = [
            _distance3(world_landmarks[mcp], world_landmarks[tip]) / scale
            for mcp, _, tip in other_fingers
        ]
        curled_fingers = [
            _joint_angle(world_landmarks[mcp], world_landmarks[pip], world_landmarks[tip]) < 135.0
            or extension < 0.50
            for (mcp, pip, tip), extension in zip(other_fingers, other_extensions, strict=True)
        ]
        folded = sum(curled_fingers)
        index_advantage = index_extension - max(other_extensions)
        index_extended = index_extension >= 0.50 and index_angle >= 130.0
        thumb_extended = thumb_palm_distance >= self.thumb_extension_min
        is_pointing = (
            index_extended
            and thumb_extended
            and folded == len(other_fingers)
        )

        if is_pointing:
            self.release_since = None
            if self.candidate_since is None:
                self.candidate_since = now
            if now - self.candidate_since >= self.hold_seconds:
                self.active = True
        else:
            self.candidate_since = None
            if self.active:
                if self.release_since is None:
                    self.release_since = now
                if now - self.release_since >= self.release_seconds:
                    self.active = False
            else:
                self.release_since = None

        tip = image_landmarks[8]
        self.last_seen_at = now
        self.last_result = PointingResult(
            active=self.active,
            candidate=is_pointing,
            x=min(1.0, max(0.0, float(tip.x))),
            y=min(1.0, max(0.0, float(tip.y))),
            index_extension=index_extension,
            index_angle_degrees=index_angle,
            index_advantage=index_advantage,
            curled_fingers=folded,
            thumb_extension=thumb_palm_distance,
        )
        return self.last_result


def _distance3(a, b) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _distance_to_centroid3(point, landmarks) -> float:
    count = len(landmarks)
    center_x = sum(landmark.x for landmark in landmarks) / count
    center_y = sum(landmark.y for landmark in landmarks) / count
    center_z = sum(landmark.z for landmark in landmarks) / count
    return math.sqrt(
        (point.x - center_x) ** 2
        + (point.y - center_y) ** 2
        + (point.z - center_z) ** 2
    )


def _joint_angle(a, b, c) -> float:
    ab = (a.x - b.x, a.y - b.y, a.z - b.z)
    cb = (c.x - b.x, c.y - b.y, c.z - b.z)
    ab_length = math.sqrt(sum(value * value for value in ab))
    cb_length = math.sqrt(sum(value * value for value in cb))
    if ab_length <= 1e-8 or cb_length <= 1e-8:
        return 0.0
    cosine = sum(x * y for x, y in zip(ab, cb, strict=True)) / (ab_length * cb_length)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
