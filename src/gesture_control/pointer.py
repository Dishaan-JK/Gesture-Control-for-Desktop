"""Map normalized camera coordinates to the desktop through ydotool."""

from __future__ import annotations

import re
import shutil
import subprocess
import time


class PointerUnavailable(RuntimeError):
    pass


def _send_ydotool_keys(action: str, *events: str) -> None:
    command = shutil.which("ydotool")
    if command is None:
        raise PointerUnavailable("ydotool is not installed")
    try:
        result = subprocess.run(
            [command, "key", *events],
            check=False,
            capture_output=True,
            text=True,
            timeout=0.3,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PointerUnavailable(f"ydotool could not {action}: {exc}") from exc
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise PointerUnavailable(f"ydotool could not {action}: {details}")


def switch_to_previous_window() -> None:
    """Send the desktop's standard Alt+Tab shortcut through ydotool."""
    _send_ydotool_keys("switch windows", "56:1", "15:1", "15:0", "56:0")


def scroll_down() -> None:
    """Send five downward wheel steps; distance depends on the target app."""
    command = shutil.which("ydotool")
    if command is None:
        raise PointerUnavailable("ydotool is not installed")
    try:
        result = subprocess.run([command, "mousemove", "--wheel", "--", "0", "-5"], check=False, capture_output=True, text=True, timeout=0.3)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PointerUnavailable(f"ydotool could not scroll: {exc}") from exc
    if result.returncode != 0:
        raise PointerUnavailable(f"ydotool could not scroll: {result.stderr.strip() or result.stdout.strip() or result.returncode}")


def screen_size(width: int | None = None, height: int | None = None) -> tuple[int, int]:
    if (width is None) != (height is None):
        raise ValueError("screen width and height must be supplied together")
    if width is not None and height is not None:
        if width <= 0 or height <= 0:
            raise ValueError("screen width and height must be positive")
        return width, height

    xrandr = shutil.which("xrandr")
    if xrandr is None:
        raise PointerUnavailable("xrandr is unavailable; supply --screen-size WIDTHxHEIGHT")
    try:
        result = subprocess.run(
            [xrandr, "--current"], check=False, capture_output=True, text=True, timeout=3
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PointerUnavailable(f"could not read display size with xrandr: {exc}") from exc
    match = re.search(r"current\s+(\d+)\s+x\s+(\d+)", result.stdout)
    if result.returncode != 0 or match is None:
        details = result.stderr.strip() or "no screen dimensions reported"
        raise PointerUnavailable(f"could not determine Wayland display size: {details}; supply --screen-size")
    return int(match.group(1)), int(match.group(2))


class YdotoolPointer:
    """Translate smoothed fingertip deltas into relative desktop pointer motion."""

    def __init__(
        self,
        width: int,
        height: int,
        *,
        sensitivity: float = 2.0,
        smoothing: float = 0.48,
        max_step: int = 80,
    ) -> None:
        self.command = shutil.which("ydotool")
        if self.command is None:
            raise PointerUnavailable("ydotool is not installed")
        if not 0.05 <= sensitivity <= 5.0:
            raise ValueError("cursor sensitivity must be between 0.05 and 5.0")
        self.width = width
        self.height = height
        self.sensitivity = sensitivity
        self.smoothing = smoothing
        self.max_step = max_step
        self.filtered_x: float | None = None
        self.filtered_y: float | None = None
        self.last_sent_at = 0.0

    def reset_anchor(self) -> None:
        self.filtered_x = None
        self.filtered_y = None

    def move(self, x: float, y: float) -> tuple[int, int]:
        if self.filtered_x is None or self.filtered_y is None:
            self.filtered_x = x
            self.filtered_y = y
            return 0, 0

        smoothed_x = self.filtered_x + self.smoothing * (x - self.filtered_x)
        smoothed_y = self.filtered_y + self.smoothing * (y - self.filtered_y)
        # The preview is mirrored, so reverse horizontal image motion to make
        # the desktop cursor follow the hand's physical left/right movement.
        delta_x = round((self.filtered_x - smoothed_x) * self.width * self.sensitivity)
        delta_y = round((smoothed_y - self.filtered_y) * self.height * self.sensitivity)
        self.filtered_x = smoothed_x
        self.filtered_y = smoothed_y
        delta_x = max(-self.max_step, min(self.max_step, delta_x))
        delta_y = max(-self.max_step, min(self.max_step, delta_y))
        if delta_x == 0 and delta_y == 0:
            return 0, 0

        now = time.monotonic()
        if now - self.last_sent_at >= 0.025:
            try:
                result = subprocess.run(
                    [self.command, "mousemove", "--", str(delta_x), str(delta_y)],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=0.3,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise PointerUnavailable(f"ydotool could not move the pointer: {exc}") from exc
            if result.returncode != 0:
                details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
                raise PointerUnavailable(f"ydotool failed: {details}")
            self.last_sent_at = now
        return delta_x, delta_y

    def click(self) -> None:
        """Send a left-button click through the ydotool daemon."""
        self._click("0xC0", "click")

    def right_click(self) -> None:
        """Send a right-button click through the ydotool daemon."""
        self._click("0xC1", "right click")

    def press_left(self) -> None:
        """Press and hold the left mouse button through ydotool."""
        self._click("0x40", "press left mouse button")

    def release_left(self) -> None:
        """Release the held left mouse button through ydotool."""
        self._click("0x80", "release left mouse button")

    def _click(self, button: str, action: str) -> None:
        try:
            result = subprocess.run(
                [self.command, "click", button],
                check=False,
                capture_output=True,
                text=True,
                timeout=0.3,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PointerUnavailable(f"ydotool could not {action}: {exc}") from exc
        if result.returncode != 0:
            details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
            raise PointerUnavailable(f"ydotool could not {action}: {details}")
