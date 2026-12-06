"""Live camera, hand landmark preview, flick recognition, and KWin action."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from .camera import parse_device
from .flick import FlickRecognizer, FlickSettings
from .hand_tracking import create_landmarker, ensure_model
from .kwin import KWinConnector, KWinUnavailable, LockState
from .pointing import PointingDetector, PointingResult
from .pointer import (
    PointerUnavailable,
    YdotoolPointer,
    open_window_overview,
    screen_size,
    switch_to_previous_window,
)
from .window_switch import (
    FourFingerOverviewRecognizer,
    FourFingerOverviewResult,
    TwoFingerWaveRecognizer,
    WindowWaveResult,
)

HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
)


async def run_live(
    *,
    device: str,
    model_path: Path | None,
    direction: str,
    dry_run: bool,
    preview: bool,
    cursor_control: bool = True,
    cursor_sensitivity: float = 2.0,
    screen_width: int | None = None,
    screen_height: int | None = None,
    inference_delegate: str = "auto",
    width: int = 640,
    height: int = 480,
    fps: float = 30.0,
) -> int:
    import cv2
    import mediapipe as mp

    resolved_model = ensure_model(model_path)
    _, landmarker, selected_delegate = create_landmarker(resolved_model, inference_delegate)
    print(f"Hand landmark inference: {selected_delegate}.")
    recognizer = FlickRecognizer(FlickSettings(direction=direction))
    pointing_detector = PointingDetector()
    window_switcher = TwoFingerWaveRecognizer()
    window_overview = FourFingerOverviewRecognizer()
    pointer = None
    pointer_error = "cursor control disabled"
    if cursor_control:
        try:
            display_width, display_height = screen_size(screen_width, screen_height)
            pointer = YdotoolPointer(display_width, display_height, sensitivity=cursor_sensitivity)
            pointer_error = ""
            print(f"Cursor mapping: {display_width}x{display_height} desktop pixels via ydotool.")
        except (PointerUnavailable, ValueError) as exc:
            pointer_error = str(exc)
            print(f"Cursor control unavailable: {pointer_error}")
    camera = None
    window_name = "Gesture Control"
    previous_timestamp_ms = -1
    last_lock_check = 0.0
    last_dbus_reconnect = 0.0
    last_capture_retry = 0.0
    pointing_suppress_until = 0.0
    lock_state = LockState.UNKNOWN
    status = "waiting for unlocked KDE session"
    event_count = 0
    start_time = time.monotonic()
    frames = 0
    last_fps_time = start_time
    measured_fps = 0.0

    try:
        async with KWinConnector() as kwin:
            direction_label = "either direction" if direction == "any" else f"{direction} in the unmirrored camera image"
            print(f"Using camera {device}; gesture direction: {direction_label}.")
            print("Pinch thumb and index, flick sideways, then open the pinch within about 1.5 seconds.")
            print("Hold index and middle fingers straight, then move your hand horizontally or vertically to switch windows.")
            print("Hold all four fingers straight briefly to open KDE Overview; lower your hand and click a window to select it.")
            if cursor_control:
                print("Point with your index finger and curl the other fingers to move the desktop cursor.")
            print("Press q or Escape in the preview to stop." if preview else "Press Ctrl+C to stop.")
            if dry_run:
                print("Dry run is on: gestures will be reported without changing the desktop or cursor.")
            if preview:
                cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

            while True:
                now = time.monotonic()
                if now - last_lock_check >= 0.5:
                    last_lock_check = now
                    try:
                        lock_state = await kwin.lock_state()
                    except Exception as exc:
                        lock_state = LockState.UNKNOWN
                        status = f"session bus unavailable: {exc}"

                if lock_state is not LockState.UNLOCKED:
                    if camera is not None:
                        camera.release()
                        camera = None
                    recognizer.reset()
                    pointing_detector.reset()
                    window_switcher.reset()
                    window_overview.reset()
                    pointing_suppress_until = 0.0
                    if lock_state is LockState.LOCKED:
                        status = "screen locked; camera released"
                    elif status == "waiting for unlocked KDE session":
                        status = "lock state unknown; camera paused for safety"
                    if now - last_dbus_reconnect >= 2.0:
                        last_dbus_reconnect = now
                        await kwin.close()
                        try:
                            await kwin.connect()
                        except KWinUnavailable as exc:
                            status = f"KWin reconnecting: {exc}"
                    if preview:
                        _show_status_frame(cv2, window_name, status, direction, 0.0, None)
                        key = cv2.waitKey(1) & 0xFF
                        if key in (27, ord("q")):
                            return 0
                    await asyncio.sleep(0.1)
                    continue

                if camera is None:
                    if now - last_capture_retry < 1.0:
                        await asyncio.sleep(0.05)
                        continue
                    last_capture_retry = now
                    camera = cv2.VideoCapture(parse_device(device), cv2.CAP_V4L2)
                    if not camera.isOpened():
                        camera.release()
                        camera = None
                        status = f"cannot open camera {device}; retrying"
                        print(status, flush=True)
                        if preview:
                            _show_status_frame(cv2, window_name, status, direction, 0.0, None)
                            key = cv2.waitKey(1) & 0xFF
                            if key in (27, ord("q")):
                                return 1
                        await asyncio.sleep(0.5)
                        continue
                    camera.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                    camera.set(cv2.CAP_PROP_FPS, fps)
                    camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    status = "show pinch to arm"
                    recognizer.reset()
                    window_switcher.reset()
                    window_overview.reset()
                    print(f"Camera opened at {int(camera.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT))}.")

                ok, frame = camera.read()
                if not ok or frame is None:
                    camera.release()
                    camera = None
                    recognizer.hand_lost()
                    pointing_detector.reset()
                    window_switcher.reset()
                    window_overview.reset()
                    status = "camera frame lost; reconnecting"
                    continue

                stamp_ms = max(previous_timestamp_ms + 1, time.monotonic_ns() // 1_000_000)
                previous_timestamp_ms = stamp_ms
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                result = landmarker.detect_for_video(mp_image, stamp_ms)
                hands = result.hand_landmarks
                flick = None
                pointing = None
                window_wave: WindowWaveResult | None = None
                window_overview_result: FourFingerOverviewResult | None = None
                if len(hands) == 1:
                    frame_time = time.monotonic()
                    window_overview_result = window_overview.update(
                        hands[0], result.hand_world_landmarks[0], frame_time
                    )
                    window_wave = window_switcher.update(
                        hands[0], result.hand_world_landmarks[0], frame_time
                    )
                    pointing = pointing_detector.update(
                        hands[0],
                        result.hand_world_landmarks[0],
                        frame_time,
                        allow_click=not window_wave.pose and not window_overview_result.pose,
                    )
                    if (
                        pointing.active
                        or pointing.candidate
                        or pointing.clicked
                        or window_wave.pose
                        or window_overview_result.pose
                    ):
                        pointing_suppress_until = frame_time + 0.45
                    if window_overview_result.pose:
                        window_switcher.reset()
                        recognizer.reset()
                        flick = None
                        status = f"four-finger overview: {window_overview_result.status}"
                    elif window_wave.pose:
                        recognizer.reset()
                        flick = None
                        status = f"two-finger wave: {window_wave.status}"
                    else:
                        pointing_mode = cursor_control and (
                            pointing.active
                            or pointing.candidate
                            or frame_time < pointing_suppress_until
                        )
                        if pointing_mode:
                            recognizer.reset()
                            flick = None
                            if pointing.active:
                                status = "pointing active; move index to steer cursor"
                            elif pointing.candidate:
                                status = "pointing pose found; hold it briefly"
                            else:
                                status = "point released; gesture paused briefly"
                        else:
                            flick = recognizer.update(hands[0], frame.shape[1], frame.shape[0], frame_time)
                            status = flick.status
                    if cursor_control:
                        if window_overview_result.pose:
                            if pointer is not None:
                                pointer.reset_anchor()
                        elif window_wave.pose:
                            if pointer is not None:
                                pointer.reset_anchor()
                        elif pointing.clicked:
                            if dry_run:
                                status = "thumb inward detected - dry run; click skipped"
                            elif pointer is None:
                                status = f"thumb click detected; cursor unavailable: {pointer_error}"
                            else:
                                try:
                                    movement = pointer.move(pointing.x, pointing.y) if pointing.active else None
                                    pointer.click()
                                    status = (
                                        f"thumb click; cursor moved {movement[0]:+d}, {movement[1]:+d}"
                                        if movement is not None
                                        else "thumb click"
                                    )
                                except PointerUnavailable as exc:
                                    pointer_error = str(exc)
                                    pointer = None
                                    status = f"cursor unavailable: {pointer_error}"
                                    print(status)
                        elif pointing.active:
                            if dry_run:
                                status = "pointing detected - dry run; cursor unchanged"
                            elif pointer is None:
                                status = f"pointing detected; cursor unavailable: {pointer_error}"
                            else:
                                try:
                                    delta_x, delta_y = pointer.move(pointing.x, pointing.y)
                                    status = f"cursor moved {delta_x:+d}, {delta_y:+d}"
                                except PointerUnavailable as exc:
                                    pointer_error = str(exc)
                                    pointer = None
                                    status = f"cursor unavailable: {pointer_error}"
                                    print(status)
                        elif pointing.candidate:
                            status = "pointing pose found; hold it briefly"
                        if not pointing.active and pointer is not None:
                            pointer.reset_anchor()
                else:
                    frame_time = time.monotonic()
                    window_overview_result = window_overview.hand_lost(frame_time)
                    window_switcher.hand_lost(frame_time)
                    pointing = pointing_detector.hand_missing(frame_time)
                    if pointer is not None:
                        # Re-anchor on the next landmark frame instead of turning the gap
                        # into a large cursor movement.
                        pointer.reset_anchor()
                    if pointing is not None:
                        recognizer.reset()
                        status = (
                            "hand briefly lost; holding cursor position"
                            if pointing.active
                            else "hand briefly lost; keeping point candidate"
                        )
                    else:
                        recognizer.hand_lost()
                        status = "show one hand" if len(hands) > 1 else "hand not found"

                if window_overview_result is not None and window_overview_result.opened:
                    if dry_run:
                        status = "four-finger overview detected - dry run; desktop unchanged"
                        print("Four-finger overview detected (dry run); desktop unchanged.")
                    else:
                        try:
                            lock_state = await kwin.lock_state()
                            if lock_state is not LockState.UNLOCKED:
                                status = f"window overview ignored: screen lock {lock_state.value}"
                            else:
                                open_window_overview()
                                status = "KDE Overview opened; click a window to select it"
                                print("Four-finger pose: KDE Overview opened for window selection.")
                        except (KWinUnavailable, PointerUnavailable) as exc:
                            status = f"window overview unavailable: {exc}"
                            print(status)

                if window_wave is not None and window_wave.triggered:
                    if dry_run:
                        status = "two-finger wave detected - dry run; window unchanged"
                        print("Two-finger wave detected (dry run); window unchanged.")
                    else:
                        try:
                            lock_state = await kwin.lock_state()
                            if lock_state is not LockState.UNLOCKED:
                                status = f"window switch ignored: screen lock {lock_state.value}"
                            else:
                                switch_to_previous_window()
                                status = "previous window activated"
                                print("Two-finger wave: previous window activated.")
                        except (KWinUnavailable, PointerUnavailable) as exc:
                            status = f"window switch unavailable: {exc}"
                            print(status)

                if flick is not None and flick.triggered:
                    event_count += 1
                    if dry_run:
                        print(f"Flick #{event_count} detected ({direction}); desktop unchanged.")
                        status = "flick detected - dry run"
                    else:
                        try:
                            lock_state = await kwin.lock_state()
                            if lock_state is not LockState.UNLOCKED:
                                status = f"flick ignored: screen lock {lock_state.value}"
                                recognizer.reset()
                            else:
                                desktop_visible = await kwin.toggle_show_desktop()
                                if desktop_visible:
                                    status = "desktop shown"
                                    print(f"Flick #{event_count}: Show Desktop opened.")
                                else:
                                    status = "windows restored"
                                    print(f"Flick #{event_count}: Windows restored.")
                        except KWinUnavailable as exc:
                            status = f"flick detected; KWin unavailable: {exc}"
                            recognizer.reset()

                frames += 1
                fps_elapsed = time.monotonic() - last_fps_time
                if fps_elapsed >= 1.0:
                    measured_fps = frames / fps_elapsed
                    frames = 0
                    last_fps_time = time.monotonic()
                if preview:
                    annotated = _draw_hand(
                        cv2,
                        frame,
                        hands[0] if len(hands) == 1 else None,
                        pointing if pointing is not None and (pointing.active or pointing.candidate) else None,
                    )
                    _put_status(cv2, annotated, status, direction, measured_fps, flick, pointing)
                    cv2.imshow(window_name, annotated)
                    key = cv2.waitKey(1) & 0xFF
                    if key in (27, ord("q")):
                        return 0
                await asyncio.sleep(0)
    except KeyboardInterrupt:
        return 0
    finally:
        if camera is not None:
            camera.release()
        landmarker.close()
        if preview:
            cv2.destroyAllWindows()
        elapsed = max(0.0, time.monotonic() - start_time)
        print(f"Stopped after {elapsed:.1f}s; recognized flicks: {event_count}.")


def _draw_hand(cv2, frame, landmarks, pointing: PointingResult | None = None):
    annotated = frame.copy()
    height, width = frame.shape[:2]
    if landmarks is not None:
        points = [(int(point.x * width), int(point.y * height)) for point in landmarks]
        for start, end in HAND_CONNECTIONS:
            cv2.line(annotated, points[start], points[end], (40, 230, 120), 2, cv2.LINE_AA)
        for point in points:
            cv2.circle(annotated, point, 4, (30, 180, 255), -1, cv2.LINE_AA)
    if pointing is not None:
        cursor_tip = (int(pointing.x * width), int(pointing.y * height))
        cv2.drawMarker(annotated, cursor_tip, (255, 80, 30), cv2.MARKER_CROSS, 24, 3, cv2.LINE_AA)
    return annotated


def _put_status(
    cv2,
    frame,
    status: str,
    direction: str,
    fps: float,
    flick,
    pointing: PointingResult | None = None,
) -> None:
    cv2.rectangle(frame, (0, 0), (frame.shape[1], 102), (20, 24, 30), -1)
    status_size = 0.66
    max_status_width = max(0, frame.shape[1] - 28)
    display_status = status
    while display_status and cv2.getTextSize(
        display_status, cv2.FONT_HERSHEY_SIMPLEX, status_size, 2
    )[0][0] > max_status_width:
        display_status = display_status[:-1]
    if display_status != status and len(display_status) > 3:
        display_status = display_status[:-3] + "..."
    cv2.putText(frame, display_status, (14, 27), cv2.FONT_HERSHEY_SIMPLEX, status_size, (235, 240, 245), 2, cv2.LINE_AA)
    details = f"Dir: {direction} | FPS: {fps:.1f}"
    if flick is not None and flick.pinch_ratio is not None:
        details += f" | pinch gap: {flick.pinch_ratio:.2f}"
    if flick is not None and flick.travel_in_palm_widths is not None:
        details += f" | travel: {flick.travel_in_palm_widths:.2f} palms"
    if pointing is not None:
        pose_state = "active" if pointing.active else "candidate" if pointing.candidate else "not detected"
        pose_details = (
            f"Point: {pose_state} | index {pointing.index_extension:.2f} | "
            f"angle {pointing.index_angle_degrees:.0f}deg | lead {pointing.index_advantage:+.2f} | "
            f"curled {pointing.curled_fingers}/3"
        )
        cv2.putText(frame, pose_details, (14, 57), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (170, 205, 190), 1, cv2.LINE_AA)
        cv2.putText(frame, details, (14, 84), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (170, 185, 200), 1, cv2.LINE_AA)
    else:
        cv2.putText(frame, details, (14, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (170, 185, 200), 1, cv2.LINE_AA)


def _show_status_frame(cv2, window_name: str, status: str, direction: str, fps: float, flick) -> None:
    import numpy as np

    frame = np.zeros((240, 640, 3), dtype="uint8")
    _put_status(cv2, frame, status, direction, fps, flick)
    cv2.imshow(window_name, frame)
