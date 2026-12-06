# Gesture Control

A local webcam gesture controller for KDE Plasma, based on the [stack plan](gesture_control_stack_plan.md). It recognizes a pinch flick for Show Desktop, an index-point pose for cursor movement, two-hand finger-flex clicks, a sustained thumb-index pinch for left-hold and drag, and a two-finger wave for the previous window. Flick thresholds still need calibration on the target webcam.

## Setup

Install Python 3.12 and [uv](https://docs.astral.sh/uv/), then from this directory run:

```bash
uv sync --locked
```

The camera and D-Bus checks must run in the signed-in KDE graphical session. They cannot be validated from a shell without camera and session-bus access.

## Try it

List camera nodes and formats:

```bash
v4l2-ctl --list-devices
v4l2-ctl -d /dev/video0 --list-formats-ext
```

Capture a short camera sample (the camera is released when the command ends):

```bash
uv run gesture-control camera probe --device /dev/video0 --width 640 --height 480 --fps 30 --seconds 5
```

Check KWin and screen-lock status, then run a no-side-effect action check:

```bash
uv run gesture-control doctor
uv run gesture-control desktop show
```

Start live recognition with the annotated camera preview:

```bash
uv run gesture-control run --device /dev/video0
```

The official hand-landmarker model is bundled with the package and its SHA-256 is verified before use. If the bundled file is missing from a source checkout, the app downloads it into the local cache. Press `q` or Escape in the preview to stop.

Try recognition without changing the desktop first:

```bash
uv run gesture-control run --device /dev/video0 --dry-run
```

To investigate latency in your desktop session, run:

```bash
uv run gesture-control run --device /dev/video0 --inference-delegate gpu --dry-run --profile
```

Every five seconds, the profile prints median and 95th percentile time for camera read, image conversion, inference, gesture processing and actions, preview, other loop work, and the whole loop. Camera read time includes waiting for a frame; it does not measure how old a buffered frame is. Preview time ends after OpenCV submits the image, not when the display presents it. Compare with `--no-preview` to assess preview cost. Use Ctrl+C to stop.

## Gesture reference

See [GESTURES.md](GESTURES.md) for the complete pose and action guide.

These are the gestures currently recognized by the live `run` command. Finger positions are evaluated from the webcam hand landmarks, so keep your hand visible and within the camera frame.

| Gesture | Activation posture and motion | Action |
| --- | --- | --- |
| **Pinch flick** | Bring thumb and index fingertips close and hold for about 120 ms. Move the hand sideways by at least about 0.2 palm widths, then open the pinch within 1.5 seconds. Either direction is accepted by default; use `--direction left` or `--direction right` to require one side. Those direction names refer to the unmirrored camera image. | Toggles Show Desktop: shows the desktop, then restores windows on the next flick. |
| **Thumb-index left-hold / drag** | With one hand, first show thumb and index visibly apart. Bring them together and keep them pinched for more than 1 second; the left button stays down until the thumb and index separate. Move the hand while held to drag. | Holds the desktop left mouse button, then releases it when the pinch opens. Requires cursor control. |
| **Index point** | Extend the index finger, hold the thumb visibly out from the palm and away from the index, and curl the middle, ring, and pinky fingers. Hold the pose for about 80 ms. The thumb tip must remain at least 0.50 palm widths from the palm center. | Moves the desktop cursor with the index fingertip. Horizontal movement is reversed relative to the mirrored preview; vertical movement follows it. |
| **Two-hand finger control** | Keep one hand in the index-point pose to steer. On the other hand, straighten index and middle, then flex index for a right click or keep middle flexed for at least 50 ms to hold the left button. Keep the other finger straight to initiate the action. | Straighten the middle finger fully to release the left button; move the pointing hand while holding to drag. A short hold and release produces a left click. |
| **Scroll down** | With one hand, hold index and middle up with ring and pinky curled, then curl both raised fingers into the palm. Return to the starting pose before repeating. | Sends five downward mouse-wheel steps to the target under the cursor, approximately half a page depending on application settings. |
| **Two-finger wave** | Extend index and middle clearly, curl ring and pinky; thumb position does not matter. Hold for about 120 ms, then move the palm at least 0.65 palm widths in one clearly dominant horizontal or vertical direction within about 0.85 seconds. The recognizer smooths palm position and confirms movement across multiple frames, so finger twitches alone do not count. | Activates the previous window with Alt+Tab. This pose takes priority over pointing and clicking until it ends. |

**Notes:** The four-finger Overview gesture is disabled. Desktop and window actions are skipped while the screen is locked or its lock state cannot be determined. With two hands visible, one must hold the pointing pose and the other controls clicks; this mode suppresses flick, one-hand pinch hold, and window-wave actions. In one-hand mode, a short thumb-index pinch remains the flick gesture, and a pinch held longer than 1 second becomes left-hold and suppresses other gestures until release. The left button is released on tracking loss, camera failure, screen lock, or application exit. Finger snapping is not implemented. Inference tries the GPU delegate first and falls back to CPU when it cannot initialize; use `--inference-delegate cpu` to force CPU or `--inference-delegate gpu` to require GPU. Use `--no-preview` to run without an OpenCV window. Cursor movement is smoothed with a default sensitivity of `2.0`; adjust it with `--cursor-sensitivity` (range `0.05` to `5.0`). Cursor injection uses `ydotool`; on systems with its packaged user service, start it with `systemctl --user enable --now ydotool.service`. The daemon also needs access to `/dev/uinput`. If the app cannot read the desktop dimensions through `xrandr`, pass them with `--screen-size 1920x1080`. Use `--no-cursor` to disable cursor movement, two-hand clicks, and left-hold. `--dry-run` detects gestures without changing the desktop or cursor.

The bundled MediaPipe hand-landmarker model is a third-party asset distributed under Apache-2.0. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt).

You can also exercise the connector directly. This command keeps its D-Bus connection open until Ctrl+C, following KWin's caller-lifetime behavior:

```bash
uv run gesture-control desktop show --apply
```

Camera frames are processed locally in memory and are not saved or transmitted.
