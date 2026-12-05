# Webcam gesture control for KDE Plasma

**First release:** An intentional hand flick reveals the desktop. A successful gesture sets the desktop to visible. A second flick leaves it visible, and the normal Plasma controls can bring windows back. Pointing with the index finger provides a second mode: the fingertip steers the desktop pointer while the point pose is held. A finger snap is a follow-up once the camera can reliably capture the finger movement.

**Target machine:** CachyOS x86-64, KDE Plasma 6.8.3 on Wayland, Intel Core Ultra 5 235U, Arrow Lake-U Intel Graphics (`8086:7d41`), and an integrated webcam using `uvcvideo`. The device and CPU were identified on this machine. The execution environment could read the installed KWin interface and camera information in `/sys`, but could not access the webcam device nodes or the KDE session bus. Live capture, desktop activation, and performance need an in-session check.

## Recommended stack

| Layer | Software | Role |
| --- | --- | --- |
| Host | CachyOS, KDE Plasma 6, Wayland | Run under the signed-in user. |
| Camera | Linux UVC/V4L2, `v4l2-ctl`, OpenCV `VideoCapture` with `CAP_V4L2` | Enumerate formats and open the RGB capture node. Start at 640×480 and request 30 fps. |
| Hand model | Google MediaPipe Hand Landmarker, official `hand_landmarker.task` FP16 bundle | A palm detector and a 21-point hand-landmark model. Run with `num_hands=1`. |
| Inference | MediaPipe Tasks Python on the CPU, explicit `Delegate.CPU`, `VIDEO` mode | Run one long-lived tracker with monotonic frame timestamps. MediaPipe reuses the tracked region and reruns palm detection when it needs to reacquire the hand. |
| Gesture recognition | Python state machine | Detect an armed pose, a short directional stroke, and a clean release using hand landmarks and elapsed time. |
| Desktop connector | `dbus-fast` on the user session bus | Read KWin's `showingDesktop` property and send `showDesktop(true)` over a persistent connection. |
| Pointer connector | `ydotool` client plus persistent `ydotoold` | Send smoothed relative cursor motion while the index-point pose is held. The daemon needs access to `/dev/uinput`; keep this permission setup explicit and opt-in on the host. |
| Setup and operation | `uv`, Python 3.12, `uv.lock`, TOML config, XDG autostart | Keep the project independent of system Python and start it with the graphical login after validation. |

The runtime is one user process with a camera reader, one inference worker, and a small asynchronous D-Bus client. Capture stays local and ephemeral. The preview is optional. Cursor injection uses the host's persistent `ydotoold` service and is active only while the pointing pose is recognized.

## Camera → gesture → desktop

1. **Capture.** Run `v4l2-ctl --list-devices`, then `v4l2-ctl -d /dev/videoX --list-formats-ext` using the chosen RGB capture node. Several nodes can belong to the same webcam. Prefer a `/dev/v4l/by-id/…` symlink when available. Choose MJPEG or YUYV based on supported modes and measured CPU use. Verify the negotiated resolution and actual frame arrival rate. Convert BGR to RGB immediately before inference.
2. **Track.** The capture reader keeps only the newest unprocessed frame and records a monotonic timestamp as each frame arrives. One worker passes frames in order to `detect_for_video`. Use the timestamps for velocity and reject stale results. Significant frame gaps, loss of the hand, and an apparent hand switch reset a gesture in progress. Log effective inference fps and dropped frames so camera fps and tracking fps can be diagnosed separately.
3. **Recognize a flick.** Start with a thumb–index pinch held roughly 100–200 ms to arm. Then use a quick lateral movement with the relevant finger opening, sustained in the configured direction across consecutive samples. Compare the fingertip with the palm center or wrist and scale distances by palm size in pixel coordinates. Use separate pinch and release thresholds, elapsed-time velocity, and mild smoothing. Calibrate handedness and direction from the unmirrored tracking coordinates. Emit once, apply about a 1-second cooldown, and require a neutral pose before rearming. Treat these timings as calibration defaults.
4. **Reveal the desktop.** Use service `org.kde.KWin`, object `/KWin`, interface `org.kde.KWin`. Read `showingDesktop` via `org.freedesktop.DBus.Properties`. If false, send the Boolean `true` to `showDesktop` as a no-reply call, then observe the property or `showingDesktopChanged`. Keep the D-Bus connection alive for the process lifetime because KWin can clear Show Desktop when the caller disappears. Use `busctl` for introspection and property checks. Skip actions while locked or while lock status is unknown, and clear pending gestures across lock, resume, and reconnect.
5. **Steer the pointer.** Detect a held index-point pose using 3D hand landmarks. Map smoothed fingertip deltas to relative desktop pointer deltas through `ydotool mousemove -- dx dy`, so negative deltas are parsed as coordinates. Do not issue an absolute move on every frame. Reset the motion anchor when the pose ends or tracking is reacquired, cap per-frame movement, and hold the last cursor point briefly through camera landmark dropouts. Suppress flick recognition while pointer mode is active and briefly after it drops. Release the camera and clear gesture state when locked or lock status is unknown. The user-level daemon needs `/dev/uinput` access; never auto-start a privileged daemon from the gesture process.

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

Use the CPU build first to establish the accuracy, power and latency baseline. The integrated GPU can be evaluated separately with **OpenVINO Runtime on `GPU`** and Arch's `intel-compute-runtime` plus an OpenCL ICD loader. The optional GPU implementation can use the OpenCV Zoo ONNX pair `palm_detection_mediapipe_2023feb.onnx` and `handpose_estimation_mediapipe_2023feb.onnx`, including their documented crop and coordinate transforms. The MediaPipe `.task` bundle stays with the CPU build. Validate `clinfo -l`, confirm an Intel GPU in `openvino.Core().available_devices`, compile and warm both models, and compare whole-pipeline timings and power with the same camera modes and test clips. Preserve MediaPipe CPU as the default and fallback if the GPU check fails. OpenVINO's published validation matrix includes selected Linux distributions, so verify this GPU path on CachyOS before relying on it.

## Build order and acceptance

| Stage | Deliverable | Check on the laptop |
| --- | --- | --- |
| 1. Camera and action | Camera probe and persistent KWin connector | Confirm live camera FPS and verify Show Desktop stays on while connected. Repeating the action while visible should leave it visible. |
| 2. Hand tracking | One-hand inference plus an optional calibration view | Measure tracking fps, frame gaps, CPU, resident memory, and webcam-on battery impact. Verify left and right hands and different camera distances. |
| 3. Flick | State machine with dry-run and repeatable landmark replay | Initial targets: at least 45 of 50 deliberate flicks, at most one false trigger in an hour of normal desk use, and P95 at most 250 ms from the end of the flick to KWin state confirmation. These are acceptance targets, not measured results. |
| 4. Desktop operation | Config, login startup, pause and recovery | Test logout/login, lock/unlock, camera contention, suspend/resume, and camera disconnect/reconnect. Verify recovery without stale activation. |
| 5. Pointer control | Index-point pose and smoothed relative pointer movement | Verify continuous movement across the full screen, stable stationary pointing, and no Show Desktop activation while pointer mode is held. Confirm `ydotoold` and `/dev/uinput` permissions on the laptop. |

## References

- [Google MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker?tab=Python) and [versioned FP16 model download](https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task)
- [MediaPipe 0.10.35 Linux wheel](https://pypi.org/project/mediapipe/0.10.35/#files)
- [OpenCV video capture backends](https://docs.opencv.org/4.x/d4/d15/group__videoio__flags__base.html)
- [KDE Show Desktop API](https://api.kde.org/kwindowsystem.html) and [KWin caller lifecycle implementation](https://zeroxoneafour.github.io/kwin_tiling/kwin_doxygen/dbusinterface_8cpp_source.html)
- [uv lock and sync](https://docs.astral.sh/uv/concepts/projects/sync/) and [XDG autostart](https://specifications.freedesktop.org/autostart-spec/latest/)
- [OpenVINO Intel GPU setup](https://docs.openvino.ai/2026/get-started/install-openvino/configurations/configurations-intel-gpu.html) and [OpenCV Zoo models](https://huggingface.co/opencv/opencv_zoo/tree/main/models)
