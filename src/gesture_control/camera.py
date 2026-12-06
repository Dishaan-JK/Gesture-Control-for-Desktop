"""V4L2 camera probe used to validate a webcam before tracking is added."""

from __future__ import annotations

import time
from dataclasses import dataclass

import cv2


@dataclass(frozen=True)
class CameraReport:
    device: str
    width: int
    height: int
    requested_fps: float
    reported_fps: float
    measured_fps: float
    frames: int
    elapsed_seconds: float
    fourcc: str
    buffer_size: float
    buffer_request_accepted: bool | None


def camera_fourcc(capture) -> str:
    value = int(capture.get(cv2.CAP_PROP_FOURCC))
    return "".join(chr((value >> (8 * i)) & 0xff) if 32 <= ((value >> (8 * i)) & 0xff) < 127 else "?" for i in range(4))


def parse_device(value: str) -> int | str:
    """Treat numeric camera identifiers as V4L2 indices, otherwise paths."""
    try:
        return int(value)
    except ValueError:
        return value


def probe_camera(
    device: str = "0",
    *,
    width: int = 640,
    height: int = 480,
    fps: float = 30.0,
    seconds: float = 5.0,
    buffer_size: int | None = None,
    processing_delay_ms: float = 0.0,
) -> CameraReport:
    if width <= 0 or height <= 0 or fps <= 0 or seconds <= 0 or not 0 <= processing_delay_ms <= 1000:
        raise ValueError("width, height, fps, and seconds must be positive; processing delay must be between 0 and 1000 ms")

    capture = cv2.VideoCapture(parse_device(device), cv2.CAP_V4L2)
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f"Could not open camera {device!r} with the V4L2 backend")

    try:
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        capture.set(cv2.CAP_PROP_FPS, fps)
        accepted = capture.set(cv2.CAP_PROP_BUFFERSIZE, buffer_size) if buffer_size is not None else None
        reported_fps = capture.get(cv2.CAP_PROP_FPS)

        started = time.monotonic()
        deadline = started + seconds
        frames = 0
        actual_width = actual_height = 0
        while time.monotonic() < deadline:
            ok, frame = capture.read()
            if not ok or frame is None:
                raise RuntimeError(f"Camera {device!r} stopped delivering frames")
            frames += 1
            actual_height, actual_width = frame.shape[:2]
            if processing_delay_ms:
                time.sleep(processing_delay_ms / 1000)

        elapsed = time.monotonic() - started
        return CameraReport(
            device=device,
            width=actual_width,
            height=actual_height,
            requested_fps=fps,
            reported_fps=reported_fps,
            measured_fps=frames / elapsed if elapsed else 0.0,
            frames=frames,
            elapsed_seconds=elapsed,
            fourcc=camera_fourcc(capture),
            buffer_size=capture.get(cv2.CAP_PROP_BUFFERSIZE),
            buffer_request_accepted=accepted,
        )
    finally:
        capture.release()
