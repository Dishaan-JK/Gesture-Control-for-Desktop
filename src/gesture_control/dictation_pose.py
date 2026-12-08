"""Detect a stable two-handed, curled-finger typing pose."""

from __future__ import annotations

from .window_switch import _distance3, _joint_angle


class DictationPose:
    """Fire once after a stable pose; require the hand to leave before rearming."""

    def __init__(self, hold_seconds: float = 0.8, rearm_seconds: float = 0.4):
        self.hold_seconds = hold_seconds
        self.rearm_seconds = rearm_seconds
        self.reset()

    def reset(self) -> None:
        self.pose_since: float | None = None
        self.absent_since: float | None = None
        self.armed = True

    def update(self, hands, now: float) -> bool:
        fingers = ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))

        def typing_hand(landmarks) -> bool:
            if len(landmarks) < 21:
                return False
            width = _distance3(landmarks[5], landmarks[17])
            if width <= 1e-5:
                return False
            curled = sum(
                _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip]) < 155
                or _distance3(landmarks[mcp], landmarks[tip]) / width < 0.65
                for mcp, pip, tip in fingers
            )
            return curled >= 3

        if len(hands) == 2 and all(typing_hand(hand) for hand in hands):
            self.absent_since = None
            if self.pose_since is None:
                self.pose_since = now
            if self.armed and now - self.pose_since >= self.hold_seconds:
                self.armed = False
                return True
        else:
            self.pose_since = None
            if self.absent_since is None:
                self.absent_since = now
            if now - self.absent_since >= self.rearm_seconds:
                self.armed = True
        return False
