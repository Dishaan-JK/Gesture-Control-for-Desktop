# Webcam gesture control for KDE Plasma

**Current gestures:** An intentional short thumb-index pinch flick toggles Show Desktop: the first flick reveals the desktop and the next restores the windows. In one-hand mode, a thumb-index pinch held for more than one second, after first showing the fingers apart, holds the left mouse button until release; moving the hand during the hold drags. Pointing requires an extended index, a thumb held away from the palm and index, and the other three fingers curled; the index steers the cursor. With both hands visible, flexing the index on the other hand right-clicks and holding its middle finger flexed for 50 ms holds the left button until it straightens. A two-finger wave switches to the previous window. The four-finger Overview gesture is disabled. A finger snap remains unimplemented.

**Target machine:** CachyOS x86-64, KDE Plasma 6.8.3 on Wayland, Intel Core Ultra 5 235U, Arrow Lake-U Intel Graphics (`8086:7d41`), and an integrated webcam using `uvcvideo`. The device and CPU were identified on this machine. The execution environment could read the installed KWin interface and camera information in `/sys`, but could not access the webcam device nodes or the KDE session bus. Live capture, desktop activation, and performance need an in-session check.

## Recommended stack

| Layer | Software | Role |
| --- | --- | --- |
| Host | CachyOS, KDE Plasma 6, Wayland | Run under the signed-in user. |
| Camera | Linux UVC/V4L2, `v4l2-ctl`, OpenCV `VideoCapture` with `CAP_V4L2` | Enumerate formats and open the RGB capture node. Start at 640×480 and request 30 fps. |
| Hand model | Google MediaPipe Hand Landmarker, official `hand_landmarker.task` FP16 bundle | A palm detector and a 21-point hand-landmark model. Run with `num_hands=2` for pointer and click-control hands. |
| Inference | MediaPipe Tasks Python on the CPU, explicit `Delegate.CPU`, `VIDEO` mode | Run one long-lived tracker with monotonic frame timestamps. MediaPipe reuses the tracked region and reruns palm detection when it needs to reacquire the hand. |
| Gesture recognition | Python state machines | Detect the short pinch flick for Show Desktop, a separated-then-held thumb-index pinch for left mouse hold and drag, index-plus-extended-thumb point pose for cursor movement, two-hand index-flex right click and middle-flex left hold, and two-finger horizontal or vertical wave for the previous window. Arbitrate these poses so one gesture suppresses conflicting actions. |
| Desktop connector | `dbus-fast` on the user session bus | Read KWin's `showingDesktop` property and send `showDesktop(true)` over a persistent connection. |
| Pointer connector | `ydotool` client plus persistent `ydotoold` | Send smoothed relative cursor motion while the index-point pose is held and left/right clicks from the other hand's finger flex. The daemon needs access to `/dev/uinput`; keep this permission setup explicit and opt-in on the host. |
| Setup and operation | `uv`, Python 3.12, `uv.lock`, TOML config, XDG autostart | Keep the project independent of system Python and start it with the graphical login after validation. |

The runtime is one user process with a camera reader, one inference worker, and a small asynchronous D-Bus client. Capture stays local and ephemeral. The preview is optional. Cursor injection uses the host's persistent `ydotoold` service and is active during index pointing and thumb-index left-hold; the held button is released when the fingers separate or the camera/session is interrupted. The other hand's flexed index sends right click, and its flexed middle finger holds the left button until straightened while the pointing hand is locked.

## Camera → gesture → desktop

1. **Capture.** Run `v4l2-ctl --list-devices`, then `v4l2-ctl -d /dev/videoX --list-formats-ext` using the chosen RGB capture node. Several nodes can belong to the same webcam. Prefer a `/dev/v4l/by-id/…` symlink when available. Choose MJPEG or YUYV based on supported modes and measured CPU use. Verify the negotiated resolution and actual frame arrival rate. Convert BGR to RGB immediately before inference.
2. **Track.** The capture reader keeps only the newest unprocessed frame and records a monotonic timestamp as each frame arrives. One worker passes frames in order to `detect_for_video`. Use the timestamps for velocity and reject stale results. Significant frame gaps, loss of the hand, and an apparent hand switch reset a gesture in progress. Log effective inference fps and dropped frames so camera fps and tracking fps can be diagnosed separately.
3. **Recognize a flick.** Start with a thumb–index pinch held roughly 100–200 ms to arm. Then use a quick lateral movement with the relevant finger opening, sustained in the configured direction across consecutive samples. Compare the fingertip with the palm center or wrist and scale distances by palm size in pixel coordinates. Use separate pinch and release thresholds, elapsed-time velocity, and mild smoothing. Calibrate handedness and direction from the unmirrored tracking coordinates. Emit once, apply about a 1-second cooldown, and require a neutral pose before rearming. Treat these timings as calibration defaults.
4. **Toggle Show Desktop.** Use service `org.kde.KWin`, object `/KWin`, interface `org.kde.KWin`. Read `showingDesktop` via `org.freedesktop.DBus.Properties`, then pass the inverse Boolean to `showDesktop`; a flick while the desktop is shown restores windows. Keep the D-Bus connection alive for the process lifetime because KWin can clear Show Desktop when the caller disappears. Use `busctl` for introspection and property checks. Skip actions while locked or while lock status is unknown, and clear pending gestures across lock, resume, and reconnect.
5. **Steer, click, and drag.** Require an extended index, thumb held away from the palm, and the middle, ring, and pinky curled. Map smoothed fingertip deltas to relative desktop pointer deltas through `ydotool mousemove -- dx dy`. With the second hand present, first hold its index and middle straight; flex only the index to right-click or hold the middle flexed for 50 ms to press and hold left, then straighten it to release. To drag, begin with thumb and index visibly separated, pinch them together for more than one second to hold the left button, move the hand, then separate them to release. A short thumb-index pinch remains available for flick; a sustained pinch is claimed by left-hold and suppresses the other gestures. The two-finger window pose suppresses pointer and click actions. Reset the motion anchor on pose changes or tracking gaps, cap per-frame movement, and retain the point lock briefly through pose dropouts. Release the button and camera on tracking failure, lock, or shutdown. The user-level daemon needs `/dev/uinput` access; never auto-start a privileged daemon from the gesture process.
6. **Switch windows.** Require a stable index-and-middle extended pose with ring and pinky curled. Rebase the palm anchor after the pose hold, smooth palm position, lock onto a clearly dominant horizontal or vertical axis, and require at least 0.65 palm widths of coherent travel over multiple frames within 0.85 seconds. Finger motion alone must not trigger the prior-window action. This pose suppresses point and click actions through the wave and remains available during flick cooldown. The four-finger Overview gesture is disabled. Skip actions while locked or if lock state is unknown.

```bash
busctl --user introspect org.kde.KWin /KWin org.kde.KWin
busctl --user get-property org.kde.KWin /KWin org.kde.KWin showingDesktop
```

A classic snap can complete between two 30 fps frames and can obscure the thumb or middle finger. A later visual snap detector can look for thumb–middle contact followed by a rapid, palm-relative middle-finger release. Test it at 60 fps if the webcam exposes that mode, with enough light to limit motion blur. Enable it only if its measured false triggers and misses pass the same acceptance checks as the flick.

## Reproducible setup and recovery

- Start with Python 3.12 managed by `uv`, a project-local `.venv`, and the prebuilt x86-64 wheel for `mediapipe==0.10.35` as the first version to validate. Its Linux wheel is 12.4 MB compressed. Resolve one OpenCV distribution in the environment. MediaPipe 0.10.35 declares `opencv-contrib-python`, so use its `cv2` for the first build. OpenCV wheel variants share the `cv2` namespace. Add `dbus-fast`; use the standard library for config, CLI and logging.
- Commit `.python-version`, `pyproject.toml` and `uv.lock` after testing clean installation. Use `uv sync --locked --no-build` with the project configured as a non-packaged script app to catch missing wheels. Bundle the pinned official hand model under its Apache-2.0 license and verify its SHA-256 before use. Launch using the absolute `.venv/bin/python` path. Camera use and gesture detection work offline after setup.
- Provide `doctor` to check model load on CPU, camera capabilities and live fps, session D-Bus, KWin interface, and lock-state availability. Provide `calibrate` or `run --dry-run` for gesture events without changing desktop state, and `run` for normal operation. Store the camera path, direction, thresholds, and FPS in `~/.config/gesture-control/config.toml`.
- Start manually for calibration, then optionally install one KDE/XDG autostart entry using the venv path. Release the camera on pause or lock. On busy camera, unplug, or suspend, close and reopen with bounded backoff. Reconnect to D-Bus after a session interruption and clear stale gesture state. Report model or API failures explicitly. Log event counts and timing rather than frames. Keep preview and landmark export opt-in.

## Intel GPU option

The Python runner now requests MediaPipe's GPU delegate first and falls back to CPU if initialization fails. The Intel GPU initialized successfully on CachyOS with Mesa OpenGL ES 3.2. On a synthetic 640x480 no-hand frame, warm inference measured 11.7 ms median / 14.0 ms P95 on GPU and 30.9 ms median / 38.9 ms P95 on CPU; this measures model inference only, not camera-to-preview FPS. Keep the CPU fallback available. OpenVINO Runtime on `GPU` with Arch's `intel-compute-runtime` remains an alternative experiment using the OpenCV Zoo ONNX pair `palm_detection_mediapipe_2023feb.onnx` and `handpose_estimation_mediapipe_2023feb.onnx`; verify its crop and coordinate transforms and full camera-pipeline timing before switching models.

## Build order and acceptance

| Stage | Deliverable | Check on the laptop |
| --- | --- | --- |
| 1. Camera and action | Camera probe and persistent KWin connector | Confirm live camera FPS and verify Show Desktop stays on while connected. Repeating the action while visible should restore windows. |
| 2. Hand tracking | One-hand inference plus an optional calibration view | Measure tracking fps, frame gaps, CPU, resident memory, and webcam-on battery impact. Verify left and right hands and different camera distances. |
| 3. Flick | State machine with dry-run and repeatable landmark replay | Initial targets: at least 45 of 50 deliberate flicks, at most one false trigger in an hour of normal desk use, and P95 at most 250 ms from the end of the flick to KWin state confirmation. These are acceptance targets, not measured results. |
| 4. Desktop operation | Config, login startup, pause and recovery | Test logout/login, lock/unlock, camera contention, suspend/resume, and camera disconnect/reconnect. Verify recovery without stale activation. |
| 5. Pointer control | Index-point pose and smoothed relative pointer movement | Verify continuous movement across the full screen, stable stationary pointing, and no Show Desktop activation while pointer mode is held. Confirm `ydotoold` and `/dev/uinput` permissions on the laptop. |
| 6. Window switching | Two-finger horizontal or vertical wave and one Alt+Tab action | Verify the previously active window becomes active, motion below threshold does not switch windows, and the gesture does not trigger flick or click actions. |

## References

- [Google MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker?tab=Python) and [versioned FP16 model download](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task)
- [MediaPipe 0.10.35 Linux wheel](https://pypi.org/project/mediapipe/0.10.35/#files)
- [OpenCV video capture backends](https://docs.opencv.org/4.x/d4/d15/group__videoio__flags__base.html)
- [KDE Show Desktop API](https://api.kde.org/kwindowsystem.html) and [KWin caller lifecycle implementation](https://zeroxoneafour.github.io/kwin_tiling/kwin_doxygen/dbusinterface_8cpp_source.html)
- [uv lock and sync](https://docs.astral.sh/uv/concepts/projects/sync/) and [XDG autostart](https://specifications.freedesktop.org/autostart-spec/latest/)
- [OpenVINO Intel GPU setup](https://docs.openvino.ai/2026/get-started/install-openvino/configurations/configurations-intel-gpu.html) and [OpenCV Zoo models](https://huggingface.co/opencv/opencv_zoo/tree/main/models)
