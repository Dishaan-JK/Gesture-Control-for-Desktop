"""Live camera, hand landmark preview, flick recognition, and KWin action."""

from __future__ import annotations

import asyncio
import math
import time
from pathlib import Path

from .camera import camera_fourcc, parse_device
from .flick import FlickRecognizer, FlickSettings
from .hand_tracking import create_landmarker, ensure_model
from .kwin import KWinConnector, KWinUnavailable, LockState
from .pointing import PointingDetector, PointingResult
from .pinch_hold import PinchHoldRecognizer, PinchHoldResult, measure_pinch_ratio
from .scroll_gesture import ScrollGesture
from .dictation_pose import DictationPose
from .vocalinux import VocalinuxController
from .two_hand_click import TwoHandClickRecognizer
from .pointer import (
    PointerUnavailable,
    YdotoolPointer,
    screen_size,
    switch_to_previous_window,
    scroll_down,
)
from .window_switch import TwoFingerWaveRecognizer, WindowWaveResult

HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
)
NO_POINT_RESULT = PointingResult(False, False, 0.0, 0.0, 0.0, 0.0, 0.0, 0)


def _hand_identity(result, index: int) -> str:
    """Use handedness so the pointing lock survives detector ordering changes."""
    try:
        category = result.handedness[index][0]
        identity = str(category.category_name).strip().lower()
        if identity:
            return identity
    except (AttributeError, IndexError, TypeError):
        pass
    return f"hand-{index}"


async def run_live(
    *,
    device: str,
    model_path: Path | None,
    direction: str,
    dry_run: bool,
    preview: bool,
    show_keyboard: bool = False,
    cursor_control: bool = True,
    cursor_sensitivity: float = 2.0,
    screen_width: int | None = None,
    screen_height: int | None = None,
    inference_delegate: str = "auto",
    profile: bool = False,
    voice_gesture: bool = False,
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
    pinch_hold = PinchHoldRecognizer()
    pointing_detectors: dict[str, PointingDetector] = {}
    selected_point_hand: str | None = None
    two_hand_click = TwoHandClickRecognizer()
    window_switcher = TwoFingerWaveRecognizer()
    scroll_gesture = ScrollGesture()
    voice_pose = DictationPose()
    vocalinux = VocalinuxController()
    scroll_hand_id: str | None = None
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
    hold_enabled = cursor_control and (pointer is not None or dry_run)
    camera = None
    window_name = "Gesture Control"
    previous_timestamp_ms = -1
    last_lock_check = 0.0
    last_dbus_reconnect = 0.0
    last_capture_retry = 0.0
    keyboard_due: float | None = None
    keyboard_requested = False
    lock_state = LockState.UNKNOWN
    status = "waiting for unlocked KDE session"
    event_count = 0
    start_time = time.monotonic()
    frames = 0
    last_fps_time = start_time
    measured_fps = 0.0
    left_button_held = False
    left_button_pointer: YdotoolPointer | None = None
    left_hold_source: str | None = None
    control_hand_id: str | None = None
    profile_samples: dict[str, list[float]] = {name: [] for name in ("capture wait", "conversion", "inference", "gesture/actions", "preview", "loop overhead", "total")}
    profile_start = time.perf_counter()

    def release_left_button() -> str | None:
        nonlocal left_button_held, left_button_pointer, left_hold_source
        if not left_button_held:
            return None
        if left_button_pointer is None:
            left_button_held = False
            left_hold_source = None
            return None
        try:
            left_button_pointer.release_left()
        except PointerUnavailable as exc:
            return str(exc)
        left_button_held = False
        left_hold_source = None
        left_button_pointer.reset_anchor()
        left_button_pointer = None
        return None

    try:
        async with KWinConnector() as kwin:
            direction_label = "either direction" if direction == "any" else f"{direction} in the unmirrored camera image"
            print(f"Using camera {device}; gesture direction: {direction_label}.")
            print("Pinch thumb and index, flick sideways, then open the pinch within about 1.5 seconds.")
            print("Hold index and middle straight, ring and pinky curled, then move your palm clearly along one horizontal or vertical axis to switch windows.")
            print("Hold index and middle up, then bend both to scroll down.")
            if voice_gesture:
                print("Hold both hands in the curled-finger typing pose to start Vocalinux dictation.")
            if cursor_control:
                print("Point with index extended, thumb out and away from index, and other fingers curled to move the cursor.")
                print("While pointing, straighten the other hand's index and middle fingers; flex index for right-click or hold middle down for left-hold, then straighten it to release.")
                if hold_enabled:
                    print("For left-hold, start with thumb and index apart, pinch them together for over 1 second, then separate to release; move your hand to drag.")
            print("Press q or Escape in the preview to stop." if preview else "Press Ctrl+C to stop.")
            if dry_run:
                print("Dry run is on: gestures will be reported without changing the desktop or cursor.")
            if preview:
                cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

            while True:
                loop_start = time.perf_counter() if profile else 0.0
                now = time.monotonic()
                if left_button_held and left_hold_source == "pinch" and not pinch_hold.active:
                    release_error = release_left_button()
                    if release_error:
                        status = f"left-hold release failed: {release_error}"
                if left_button_held and left_hold_source == "two-hand" and not two_hand_click.left_held:
                    release_error = release_left_button()
                    if release_error:
                        status = f"left-hold release failed: {release_error}"
                if now - last_lock_check >= 0.5:
                    last_lock_check = now
                    try:
                        lock_state = await kwin.lock_state()
                    except Exception as exc:
                        lock_state = LockState.UNKNOWN
                        status = f"session bus unavailable: {exc}"

                if lock_state is not LockState.UNLOCKED:
                    keyboard_due = None
                    vocalinux.stop()
                    voice_pose.reset()
                    scroll_gesture.reset()
                    scroll_hand_id = None
                    release_error = release_left_button()
                    if camera is not None:
                        camera.release()
                        camera = None
                    recognizer.reset()
                    pinch_hold.reset()
                    for detector in pointing_detectors.values():
                        detector.reset()
                    pointing_detectors.clear()
                    selected_point_hand = None
                    two_hand_click.reset()
                    window_switcher.reset()
                    if lock_state is LockState.LOCKED:
                        status = "screen locked; camera released"
                    elif status == "waiting for unlocked KDE session":
                        status = "lock state unknown; camera paused for safety"
                    if release_error:
                        status = f"left-hold release failed: {release_error}"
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
                    buffer_accepted = camera.set(cv2.CAP_PROP_BUFFERSIZE, 4)
                    status = "show pinch to arm"
                    recognizer.reset()
                    pinch_hold.reset()
                    for detector in pointing_detectors.values():
                        detector.reset()
                    pointing_detectors.clear()
                    selected_point_hand = None
                    two_hand_click.reset()
                    window_switcher.reset()
                    print(f"Camera opened at {int(camera.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT))}.")
                    if show_keyboard and not keyboard_requested:
                        keyboard_due = time.monotonic() + 10.0
                        print("Focus the text field; the Plasma keyboard will be requested in 10 seconds.", flush=True)
                    if profile:
                        print(f"Camera format: {camera_fourcc(camera)}; driver FPS: {camera.get(cv2.CAP_PROP_FPS):.1f}; buffer count: {camera.get(cv2.CAP_PROP_BUFFERSIZE):g}; request for 4 buffers accepted: {buffer_accepted}.")

                if keyboard_due is not None and time.monotonic() >= keyboard_due:
                    keyboard_due = None
                    keyboard_requested = True
                    try:
                        if await kwin.lock_state() is LockState.UNLOCKED:
                            await kwin.show_virtual_keyboard()
                            print("Requested the Plasma keyboard for the focused text field.", flush=True)
                        else:
                            print("Keyboard request skipped: screen lock is locked or unknown.", flush=True)
                    except KWinUnavailable as exc:
                        print(f"Keyboard request failed: {exc}", flush=True)

                capture_start = time.perf_counter() if profile else 0.0
                ok, frame = camera.read()
                capture_end = time.perf_counter() if profile else 0.0
                if not ok or frame is None:
                    keyboard_due = None
                    vocalinux.stop()
                    voice_pose.reset()
                    scroll_gesture.reset()
                    scroll_hand_id = None
                    release_error = release_left_button()
                    camera.release()
                    camera = None
                    recognizer.hand_lost()
                    pinch_hold.reset()
                    for detector in pointing_detectors.values():
                        detector.reset()
                    pointing_detectors.clear()
                    selected_point_hand = None
                    two_hand_click.reset()
                    window_switcher.reset()
                    status = "camera frame lost; reconnecting"
                    if release_error:
                        status = f"left-hold release failed: {release_error}"
                    continue

                stamp_ms = max(previous_timestamp_ms + 1, time.monotonic_ns() // 1_000_000)
                previous_timestamp_ms = stamp_ms
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                conversion_end = time.perf_counter() if profile else 0.0
                result = landmarker.detect_for_video(mp_image, stamp_ms)
                inference_end = time.perf_counter() if profile else 0.0
                hands = result.hand_landmarks
                if voice_gesture and not left_button_held:
                    voice_detected = voice_pose.update(result.hand_world_landmarks, time.monotonic())
                    if voice_detected and not vocalinux.active and not left_button_held:
                        if dry_run:
                            print("Vocalinux dictation pose detected (dry run); microphone unchanged.", flush=True)
                        else:
                            try:
                                if await kwin.lock_state() is LockState.UNLOCKED:
                                    vocalinux.start()
                            except (KWinUnavailable, RuntimeError) as exc:
                                print(f"Vocalinux gesture unavailable: {exc}", flush=True)
                elif voice_gesture:
                    voice_pose.reset()
                if vocalinux.active or (voice_gesture and voice_pose.pose_since is not None):
                    recognizer.reset()
                    pinch_hold.reset()
                    scroll_gesture.reset()
                    window_switcher.reset()
                    two_hand_click.reset()
                    for detector in pointing_detectors.values():
                        detector.reset()
                    selected_point_hand = None
                    if pointer is not None:
                        pointer.reset_anchor()
                    if preview:
                        cv2.imshow(window_name, frame)
                        if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                            return 0
                    await asyncio.sleep(0)
                    continue
                if len(hands) != 1:
                    scroll_gesture.reset()
                    scroll_hand_id = None
                if len(hands) != 2 and left_hold_source == "two-hand":
                    release_error = release_left_button()
                    if release_error:
                        status = f"left-hold release failed: {release_error}"
                if len(hands) != 2:
                    control_hand_id = None
                flick = None
                pointing = None
                window_wave: WindowWaveResult | None = None
                if len(hands) == 2:
                    frame_time = time.monotonic()
                    if left_button_held and left_hold_source != "two-hand":
                        release_error = release_left_button()
                        if release_error:
                            status = f"left-hold release failed: {release_error}"
                    pinch_hold.reset()
                    recognizer.reset()
                    window_switcher.reset()
                    hand_ids = [_hand_identity(result, index) for index in range(2)]
                    if hand_ids[0] == hand_ids[1]:
                        hand_ids = [f"{hand_ids[0]}-0", f"{hand_ids[1]}-1"]
                    selected_hand_at_start = selected_point_hand
                    hand_results: dict[str, tuple[int, PointingResult]] = {}
                    for index, hand_id in enumerate(hand_ids):
                        detector = pointing_detectors.setdefault(hand_id, PointingDetector())
                        hand_results[hand_id] = (
                            index,
                            detector.update(
                                hands[index],
                                result.hand_world_landmarks[index],
                                frame_time,
                            )
                            if selected_hand_at_start is None or hand_id == selected_hand_at_start
                            else NO_POINT_RESULT,
                        )

                    point_candidates = [
                        (hand_id, index, hand_result)
                        for hand_id, (index, hand_result) in hand_results.items()
                        if hand_result.candidate
                    ]
                    selected = None
                    selected_index: int | None = None
                    if selected_hand_at_start in hand_results:
                        index, selected_result = hand_results[selected_hand_at_start]
                        selected = (selected_hand_at_start, index, selected_result)
                    elif selected_hand_at_start is not None:
                        missing_result = pointing_detectors[selected_hand_at_start].hand_missing(frame_time)
                        if missing_result is not None:
                            selected_point_hand = selected_hand_at_start
                            pointing = missing_result
                        else:
                            selected_point_hand = None
                    if selected is None and selected_point_hand is None and point_candidates:
                        selected = max(point_candidates, key=lambda item: item[2].index_advantage)
                    if selected is not None:
                        selected_point_hand, selected_index, pointing = selected
                    elif pointing is None:
                        pointing = NO_POINT_RESULT

                    locked_hand_id = selected_point_hand
                    if locked_hand_id is not None:
                        for hand_id, detector in pointing_detectors.items():
                            if hand_id != locked_hand_id:
                                detector.reset()

                    if cursor_control and selected_index is not None and pointing.active and pointing.candidate:
                        if dry_run:
                            status = "two-hand pointing detected - dry run; cursor unchanged"
                        elif pointer is None:
                            status = f"pointing detected; cursor unavailable: {pointer_error}"
                        else:
                            try:
                                delta_x, delta_y = pointer.move(pointing.x, pointing.y)
                                status = f"cursor moved {delta_x:+d}, {delta_y:+d}"
                            except PointerUnavailable as exc:
                                pointer_error = str(exc)
                                if left_hold_source == "two-hand":
                                    release_error = release_left_button()
                                    if release_error:
                                        print(f"Left-hold release failed: {release_error}")
                                    two_hand_click.reset()
                                pointer = None
                                hold_enabled = False
                                pinch_hold.reset()
                                status = f"cursor unavailable: {pointer_error}"
                                print(status)
                    elif pointer is not None:
                        pointer.reset_anchor()

                    if (
                        cursor_control
                        and selected_index is not None
                        and pointing.active
                    ):
                        control_index = 1 - selected_index
                        if control_hand_id != hand_ids[control_index]:
                            if left_hold_source == "two-hand":
                                release_error = release_left_button()
                                if release_error:
                                    print(f"Left-hold release failed: {release_error}")
                            two_hand_click.reset()
                            control_hand_id = hand_ids[control_index]
                        click_button = two_hand_click.update(
                            result.hand_world_landmarks[control_index], frame_time
                        )
                        if click_button is not None:
                            if dry_run:
                                status = f"two-hand {click_button} detected - dry run"
                                print(f"Two-hand {click_button} detected (dry run); desktop unchanged.")
                            elif click_button == "left_up":
                                release_error = release_left_button()
                                status = f"left-hold release failed: {release_error}" if release_error else "two-hand left-hold released"
                            elif pointer is None:
                                status = f"two-hand {click_button}; cursor unavailable: {pointer_error}"
                            else:
                                try:
                                    if click_button == "right":
                                        pointer.right_click()
                                    elif click_button == "left_down" and not left_button_held:
                                        left_button_pointer = pointer
                                        left_button_held = True
                                        left_hold_source = "two-hand"
                                        pointer.press_left()
                                    status = f"two-hand {click_button}"
                                    print(f"Two-hand {click_button}.")
                                except PointerUnavailable as exc:
                                    pointer_error = str(exc)
                                    if click_button == "left_down":
                                        release_error = release_left_button()
                                        if release_error:
                                            print(f"Left-hold release failed: {release_error}")
                                    pointer = None
                                    hold_enabled = False
                                    pinch_hold.reset()
                                    status = f"two-hand click unavailable: {pointer_error}"
                                    print(status)
                    else:
                        if left_hold_source == "two-hand":
                            release_error = release_left_button()
                            if release_error:
                                print(f"Left-hold release failed: {release_error}")
                        two_hand_click.reset()
                        control_hand_id = None
                        if pointing.candidate:
                            status = "pointing pose found; hold it briefly"
                        elif pointing.active:
                            status = "point released; cursor held"
                        else:
                            status = "point with one hand; flex the other hand to click"

                    window_wave = WindowWaveResult(False, False, "two-hand pointing/click")
                    if selected_point_hand is None:
                        two_hand_click.reset()
                elif len(hands) == 1:
                    frame_time = time.monotonic()
                    hand_id = _hand_identity(result, 0)
                    if scroll_hand_id != hand_id:
                        scroll_gesture.reset()
                        scroll_hand_id = hand_id
                    scroll_triggered = scroll_gesture.update(result.hand_world_landmarks[0], frame_time)
                    pointing_detector = pointing_detectors.setdefault(hand_id, PointingDetector())
                    two_hand_click.reset()
                    pinch_ratio = measure_pinch_ratio(hands[0], frame.shape[1], frame.shape[0])
                    hold_result = (
                        pinch_hold.update(pinch_ratio, frame_time)
                        if hold_enabled
                        else PinchHoldResult(False)
                    )
                    hold_gesture = hold_result.consumed or hold_result.pressed or hold_result.released
                    if hold_gesture:
                        scroll_gesture.reset()
                    if hold_result.pressed:
                        recognizer.reset()
                        selected_point_hand = None
                        pointing_detector.reset()
                        window_switcher.reset()
                        if cursor_control and not dry_run:
                            if pointer is None:
                                status = f"left-hold detected; cursor unavailable: {pointer_error}"
                            else:
                                try:
                                    pointer.press_left()
                                    left_button_pointer = pointer
                                    left_button_held = True
                                    left_hold_source = "pinch"
                                    pointer.reset_anchor()
                                    status = "left button held; move hand to drag"
                                except PointerUnavailable as exc:
                                    pointer_error = str(exc)
                                    status = f"left-hold unavailable: {pointer_error}"
                                    try:
                                        pointer.release_left()
                                    except PointerUnavailable as release_exc:
                                        left_button_pointer = pointer
                                        left_button_held = True
                                        left_hold_source = "pinch"
                                        status += f"; release retry pending: {release_exc}"
                                    pointer = None
                                    hold_enabled = False
                                    pinch_hold.reset()
                                    print(status)
                        elif dry_run:
                            status = "left-hold detected - dry run; button unchanged"

                    if hold_result.released:
                        release_error = release_left_button()
                        if release_error:
                            status = f"left-hold release failed: {release_error}"
                            print(status)
                        else:
                            status = "left button released"
                        recognizer.reset()
                        selected_point_hand = None
                        pointing_detector.reset()
                        window_switcher.reset()

                    if hold_result.active:
                        window_switcher.reset()
                        pointing_detector.reset()
                        recognizer.reset()
                        selected_point_hand = None
                        if dry_run:
                            status = "left-hold active - dry run; button unchanged"
                        elif left_button_held:
                            status = "left button held; move hand to drag"
                        elif pointer is None:
                            status = f"left-hold detected; cursor unavailable: {pointer_error}"
                        if cursor_control and not dry_run and pointer is not None and left_button_held:
                            try:
                                delta_x, delta_y = pointer.move(
                                    float(hands[0][8].x), float(hands[0][8].y)
                                )
                                status = f"left button held; dragging {delta_x:+d},{delta_y:+d}"
                            except PointerUnavailable as exc:
                                pointer_error = str(exc)
                                status = f"drag cursor unavailable: {pointer_error}"
                                print(status)
                                release_error = release_left_button()
                                if release_error:
                                    status += f"; release retry pending: {release_error}"
                                pointer = None
                                hold_enabled = False
                                pinch_hold.reset()

                    if hold_gesture:
                        flick = None
                        pointing = NO_POINT_RESULT
                        window_wave = WindowWaveResult(False, False, "left-hold")
                    else:
                        flick_pinched = (
                            pinch_ratio is not None
                            and pinch_ratio <= recognizer.settings.pinch_ratio
                        )
                        if flick_pinched:
                            scroll_gesture.reset()
                            window_switcher.reset()
                            pointing_detector.reset()
                            selected_point_hand = None
                            pointing = NO_POINT_RESULT
                            window_wave = WindowWaveResult(False, False, "flick pinch")
                            flick = recognizer.update(
                                hands[0], frame.shape[1], frame.shape[0], frame_time
                            )
                            status = flick.status
                        else:
                            window_wave = window_switcher.update(
                                hands[0], result.hand_world_landmarks[0], frame_time
                            )
                            if window_wave.triggered:
                                scroll_gesture.reset()
                            if scroll_triggered:
                                window_switcher.reset()
                                window_wave = WindowWaveResult(True, False, "scroll down")
                                if dry_run:
                                    print("Scroll down detected (dry run); desktop unchanged.")
                                else:
                                    try:
                                        if await kwin.lock_state() is LockState.UNLOCKED:
                                            scroll_down()
                                            print("Scroll down.")
                                        else:
                                            status = "scroll ignored: screen locked or unknown"
                                    except (KWinUnavailable, PointerUnavailable) as exc:
                                        status = f"scroll unavailable: {exc}"
                                        print(status)
                        if not flick_pinched and window_wave.pose:
                            pointing_detector.reset()
                            selected_point_hand = None
                            recognizer.reset()
                            pointing = NO_POINT_RESULT
                            flick = None
                            status = f"two-finger wave: {window_wave.status}"
                        elif not flick_pinched:
                            pointing = pointing_detector.update(
                                hands[0],
                                result.hand_world_landmarks[0],
                                frame_time,
                            )
                            if pointing.candidate or pointing.active:
                                selected_point_hand = hand_id
                            elif selected_point_hand == hand_id:
                                selected_point_hand = None
                            pointing_mode = cursor_control and (pointing.active or pointing.candidate)
                            if pointing_mode:
                                window_switcher.reset()
                                recognizer.reset()
                                flick = None
                                if pointing.candidate:
                                    status = (
                                        "pointing active; move index to steer cursor"
                                        if pointing.active
                                        else "pointing pose found; hold it briefly"
                                    )
                                else:
                                    status = "point released; gesture paused briefly"
                            else:
                                flick = recognizer.update(
                                    hands[0], frame.shape[1], frame.shape[0], frame_time
                                )
                                status = flick.status

                        if cursor_control:
                            if flick_pinched or window_wave.pose:
                                if pointer is not None:
                                    pointer.reset_anchor()
                            elif pointing.active and pointing.candidate:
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
                                        hold_enabled = False
                                        pinch_hold.reset()
                                        status = f"cursor unavailable: {pointer_error}"
                                        print(status)
                            elif pointing.candidate:
                                status = "pointing pose found; hold it briefly"
                            if not pointing.candidate and pointer is not None:
                                pointer.reset_anchor()
                else:
                    frame_time = time.monotonic()
                    two_hand_click.reset()
                    hold_result = (
                        pinch_hold.update(None, frame_time)
                        if hold_enabled
                        else PinchHoldResult(False)
                    )
                    if hold_result.released:
                        release_error = release_left_button()
                        status = (
                            f"left-hold release failed: {release_error}"
                            if release_error
                            else "left button released after hand tracking loss"
                        )
                    elif hold_result.active:
                        status = "left button held; move hand back into view to drag"
                    window_wave = window_switcher.hand_lost(frame_time)
                    pointing_detector = (
                        pointing_detectors.get(selected_point_hand)
                        if selected_point_hand is not None
                        else None
                    )
                    pointing = (
                        pointing_detector.hand_missing(frame_time)
                        if pointing_detector is not None
                        else None
                    )
                    if pointer is not None:
                        # Re-anchor on the next landmark frame instead of turning the gap
                        # into a large cursor movement.
                        pointer.reset_anchor()
                    if hold_result.consumed:
                        recognizer.reset()
                        pointing = NO_POINT_RESULT
                        window_wave = WindowWaveResult(False, False, "left-hold")
                    elif pointing is not None:
                        recognizer.reset()
                        status = (
                            "hand briefly lost; holding cursor position"
                            if pointing.active
                            else "hand briefly lost; keeping point candidate"
                        )
                    else:
                        recognizer.hand_lost()
                        if selected_point_hand is not None:
                            selected_point_hand = None
                        two_hand_click.reset()
                        status = "show one hand" if len(hands) > 1 else "hand not found"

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

                gesture_end = time.perf_counter() if profile else 0.0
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
                        hands if len(hands) in (1, 2) else None,
                        pointing if pointing is not None and (pointing.active or pointing.candidate) else None,
                    )
                    _put_status(cv2, annotated, status, direction, measured_fps, flick, pointing)
                    cv2.imshow(window_name, annotated)
                    key = cv2.waitKey(1) & 0xFF
                    if key in (27, ord("q")):
                        return 0
                if profile:
                    profile_end = time.perf_counter()
                    for name, duration in (
                        ("loop overhead", capture_start - loop_start),
                        ("capture wait", capture_end - capture_start),
                        ("conversion", conversion_end - capture_end),
                        ("inference", inference_end - conversion_end),
                        ("gesture/actions", gesture_end - inference_end),
                        ("preview", profile_end - gesture_end),
                        ("total", profile_end - loop_start),
                    ):
                        profile_samples[name].append(duration * 1000)
                    if profile_end - profile_start >= 5:
                        print(f"Pipeline profile: {len(profile_samples['total'])} frames; milliseconds median/p95", flush=True)
                        for name, values in profile_samples.items():
                            ordered = sorted(values)
                            median = (ordered[(len(ordered) - 1) // 2] + ordered[len(ordered) // 2]) / 2
                            print(f"  {name}: {median:.1f}/{ordered[math.ceil(len(ordered) * 0.95) - 1]:.1f}", flush=True)
                            values.clear()
                        profile_start = profile_end
                await asyncio.sleep(0)
    except KeyboardInterrupt:
        return 0
    finally:
        vocalinux.stop()
        release_error = release_left_button()
        if release_error:
            print(f"Left mouse button may still be held: {release_error}")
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
        hands = landmarks if len(landmarks) and isinstance(landmarks[0], (list, tuple)) else (landmarks,)
        for hand_landmarks in hands:
            points = [(int(point.x * width), int(point.y * height)) for point in hand_landmarks]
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
        if pointing.candidate and pointing.active:
            pose_state = "active"
        elif pointing.candidate:
            pose_state = "candidate"
        elif pointing.active:
            pose_state = "release grace"
        else:
            pose_state = "not detected"
        pose_details = (
            f"Point: {pose_state} | thumb {pointing.thumb_extension:.2f} | "
            f"index {pointing.index_extension:.2f} | "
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
