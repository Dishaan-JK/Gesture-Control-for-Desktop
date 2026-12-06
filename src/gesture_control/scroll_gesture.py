"""Recognize a two-finger-to-fist transition once per deliberate gesture."""

from .window_switch import _distance3, _joint_angle, _two_finger_pose


class ScrollGesture:
    def __init__(self, start_seconds: float = 0.12, end_seconds: float = 0.06):
        self.start_seconds = start_seconds
        self.end_seconds = end_seconds
        self.reset()

    def reset(self):
        self.start_at = None
        self.end_at = None
        self.armed = False
        self.armed_at = None
        self.wait_start = False

    def update(self, landmarks, now: float) -> bool:
        if len(landmarks) < 21:
            self.reset()
            return False
        scale = _distance3(landmarks[5], landmarks[17])
        if scale <= 1e-5:
            self.reset()
            return False
        start = _two_finger_pose(landmarks, scale)
        def curled(mcp, pip, tip):
            return _joint_angle(landmarks[mcp], landmarks[pip], landmarks[tip]) < 135 or _distance3(landmarks[mcp], landmarks[tip]) / scale < 0.50
        end = all(curled(*finger) for finger in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)))
        if start:
            self.end_at = None
            if self.start_at is None:
                self.start_at = now
            if now - self.start_at >= self.start_seconds:
                self.armed = True
                self.wait_start = False
                self.armed_at = now
        else:
            self.start_at = None
            if self.armed_at is not None and now - self.armed_at > 2.0:
                self.reset()
                return False
            if self.armed and end and not self.wait_start:
                if self.end_at is None:
                    self.end_at = now
                elif now - self.end_at >= self.end_seconds:
                    self.armed = False
                    self.armed_at = None
                    self.wait_start = True
                    self.end_at = None
                    return True
            else:
                self.end_at = None
        return False
