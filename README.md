# Gesture Control

An early, local-only implementation of the [stack plan](gesture_control_stack_plan.md) for KDE Plasma. This version provides live webcam capture, MediaPipe hand landmarks, pinch-arm plus lateral-flick recognition, and KWin Show Desktop. Flick thresholds still need calibration on the target webcam.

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

The official hand-landmarker model is bundled with the package and its SHA-256 is verified before use. If the bundled file is missing from a source checkout, the app downloads it into the local cache. The gesture is: pinch thumb and index, hold briefly, move your hand laterally, then open the pinch within about 1.5 seconds. Either direction is accepted by default; pass `--direction left` or `--direction right` to require one side. Press `q` or Escape in the preview to stop.

Try recognition without changing the desktop first:

```bash
uv run gesture-control run --device /dev/video0 --dry-run
```

The normal `run` command toggles Show Desktop on each recognized flick: it shows the desktop when windows are visible and restores the windows on the next flick. Hold your index and middle fingers straight with the other fingers curled, then move your hand horizontally or vertically to activate the previous window with Alt+Tab. Hold all four fingers straight briefly to open KDE Plasma's clickable Overview. Lower your hand, then point and use the thumb-inward gesture to click a window, or use a physical mouse; the overview stays open when you lower the four-finger pose. Window actions are skipped if the screen is locked or the lock state cannot be determined. Inference tries the GPU delegate first and falls back to CPU when it cannot initialize; use `--inference-delegate cpu` to force CPU or `--inference-delegate gpu` to require GPU. Use `--no-preview` to run without an OpenCV window.

Point with your index finger while curling the other fingers to control the system cursor. Cursor movement is smoothed, with a default speed multiplier of `2.0`. Because the camera preview is mirrored, horizontal cursor motion is opposite the hand's apparent left/right movement in the preview; vertical motion follows the preview. Move your thumb inward toward the palm to click the left mouse button, whether or not the index-point pose is active. The thumb must move farther when the cursor is not in pointing mode. The point lock tolerates short pose changes and tracking gaps. Adjust speed with `--cursor-sensitivity` (range `0.05` to `5.0`). The preview adds a crosshair at the tracked fingertip. Cursor injection uses `ydotool`; on systems with its packaged user service, start it with `systemctl --user enable --now ydotool.service`. The daemon also needs access to `/dev/uinput`. If the app cannot read the desktop dimensions through `xrandr`, pass them explicitly with `--screen-size 1920x1080`. Use `--no-cursor` to keep flick control while disabling cursor movement. `--dry-run` leaves the desktop and cursor unchanged. A detected pointing pose takes priority over flick detection.

The bundled MediaPipe hand-landmarker model is a third-party asset distributed under Apache-2.0. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt).

You can also exercise the connector directly. This command keeps its D-Bus connection open until Ctrl+C, following KWin's caller-lifetime behavior:

```bash
uv run gesture-control desktop show --apply
```

Camera frames are processed locally in memory and are not saved or transmitted.
