"""Recognize isolated index or middle finger flexes for two-hand clicking."""

from __future__ import annotations

import math


class TwoHandClickRecognizer:
    """Require a straight finger before its flex can generate one click."""

    def __init__(
        self,
        *,
        straight_distance: float = 0.58,
        curled_distance: float = 0.48,
        straight_angle: float = 145.0,
        curled_angle: float = 128.0,
        straight_seconds: float = 0.08,
        flex_seconds: float = 0.06,
        hold_seconds: float = 0.05,
        cooldown_seconds: float = 0.40,
    ) -> None:
        self.straight_distance = straight_distance
        self.curled_distance = curled_distance
        self.straight_angle = straight_angle
        self.curled_angle = curled_angle
        self.straight_seconds = straight_seconds
        self.flex_seconds = flex_seconds
        self.hold_seconds = hold_seconds
        self.cooldown_seconds = cooldown_seconds
        self.reset()

    def reset(self) -> None:
        self.fingers = {
            "index": self._new_finger_state(),
            "middle": self._new_finger_state(),
        }
        self.last_click_at = float("-inf")
        self.left_held = False

    @staticmethod
    def _new_finger_state() -> dict[str, object]:
        return {
            "distances": [],
            "straight_since": None,
            "flex_since": None,
            "armed": False,
            "straight": False,
            "curled": False,
        }

    def update(self, world_landmarks: object, now: float) -> str | None:
        """Return right, left_down, or left_up for a recognized transition."""
        if len(world_landmarks) < 21:
            was_held = self.left_held
            self.reset()
            return "left_up" if was_held else None

        palm_width = _distance3(world_landmarks[5], world_landmarks[17])
        if palm_width <= 1e-5:
            was_held = self.left_held
            self.reset()
            return "left_up" if was_held else None

        metrics = {
            "index": (5, 6, 8),
            "middle": (9, 10, 12),
        }
        bent_events: set[str] = set()
        for name, (mcp, pip, tip) in metrics.items():
            state = self.fingers[name]
            distances = state["distances"]
            assert isinstance(distances, list)
            distances.append(_distance3(world_landmarks[mcp], world_landmarks[tip]) / palm_width)
            if len(distances) > 2:
                del distances[:-2]
            averaged_distance = sum(distances) / len(distances)
            angle = _joint_angle(
                world_landmarks[mcp], world_landmarks[pip], world_landmarks[tip]
            )
            straight = (
                averaged_distance >= self.straight_distance
                and angle >= self.straight_angle
            )
            curled = (
                averaged_distance <= self.curled_distance
                or angle <= self.curled_angle
            )
            state["straight"] = straight
            state["curled"] = curled

            if straight:
                state["flex_since"] = None
                if not state["armed"]:
                    if state["straight_since"] is None:
                        state["straight_since"] = now
                    elif now - float(state["straight_since"]) >= self.straight_seconds:
                        state["armed"] = True
            elif curled:
                state["straight_since"] = None
                if state["armed"]:
                    if state["flex_since"] is None:
                        state["flex_since"] = now
                    elif now - float(state["flex_since"]) >= (self.hold_seconds if name == "middle" else self.flex_seconds):
                        bent_events.add(name)
                        state["armed"] = False
                        state["flex_since"] = None
            else:
                state["straight_since"] = None
                state["flex_since"] = None

        if self.left_held:
            if self.fingers["middle"]["straight"]:
                self.left_held = False
                return "left_up"
            return None

        if "middle" in bent_events and self.fingers["index"]["straight"]:
            self.left_held = True
            return "left_down"

        if now - self.last_click_at < self.cooldown_seconds:
            return None

        isolated_events = []
        if "index" in bent_events and self.fingers["middle"]["straight"]:
            isolated_events.append("right")
        if len(isolated_events) != 1:
            return None

        self.last_click_at = now
        return isolated_events[0]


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
