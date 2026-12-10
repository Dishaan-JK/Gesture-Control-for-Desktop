# Gesture Control

Gesture Control is a local webcam controller for KDE Plasma. It turns hand movements into desktop actions: steer the pointer, right click, hold and drag, scroll down, toggle Show Desktop, and switch to the previous window. It supports one-hand gestures and two-hand control, where one hand points while the other operates mouse buttons. See [GESTURES.md](GESTURES.md) for the exact poses.

The application captures frames with OpenCV, uses MediaPipe Hand Landmarker to estimate up to two hands, and applies gesture state machines to those landmarks. KWin receives Show Desktop requests over the session D-Bus; `ydotool` sends mouse and keyboard input for the other actions. Camera frames are processed locally in memory and are not saved or transmitted.

This is a prototype for Linux and KDE Plasma, developed on CachyOS with an Intel integrated GPU. Gesture accuracy, scrolling distance, and responsiveness depend on the camera, lighting, hand position, and target app. Some newer gestures still need live calibration and verification.

## Android phone app

The Flutter phone app is in [mobile/](mobile/). It tracks up to two hands with MediaPipe; one visible hand is enough for its gestures. With two hands, one index finger points while the other hand handles tap, scroll, Home, and Recent apps. The Android foreground service keeps the camera active while you switch apps, and Accessibility dispatches phone actions. See [mobile/README.md](mobile/README.md) for setup and gesture details.

## Setup

These steps target CachyOS and other Arch-based systems. Run desktop commands in a terminal inside your signed-in KDE Plasma session, with a working webcam attached.

### 1. Install system packages

```bash
sudo pacman -S --needed uv v4l-utils ydotool xorg-xrandr mesa
```

`uv` manages Python and the project environment; `v4l-utils` provides camera diagnostics; `ydotool` sends pointer and keyboard input; `xorg-xrandr` helps detect screen size; and Mesa provides the graphics libraries used by the GPU delegate. A working KDE Plasma session and camera driver are also required. On another Linux distribution, install the equivalent packages and consult its `ydotool` service instructions.

### 2. Enable virtual input

The Arch `ydotool` package provides a user service and a udev rule for `/dev/uinput`. Check access in your desktop session:

```bash
sudo modprobe uinput
ls -l /dev/uinput
test -w /dev/uinput && echo 'uinput is writable' || echo 'uinput access is needed'
```

If it is not writable, one option is to grant the active local desktop session access with a udev rule:

```bash
echo 'KERNEL=="uinput", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-gesture-control-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --name-match=uinput
```

Log out and back in, then repeat the access check. Access to `uinput` allows programs in your session to generate input events. Start and enable the user service:

```bash
systemctl --user enable --now ydotool.service
systemctl --user status ydotool.service
```

If the device is unavailable after reboot, load `uinput` again with `sudo modprobe uinput`; for automatic loading, add `uinput` to a file under `/etc/modules-load.d/`. If the service fails, inspect `journalctl --user -u ydotool.service` and check device and socket permissions. Desktop input requires the daemon; dry-run recognition can be used without sending input.

### 3. Install Python dependencies

Open a terminal in the project root: the directory containing `pyproject.toml` and `uv.lock`. If necessary, change to the checkout, for example:

```bash
cd '/run/media/dishaanjk/DevCode/Gesture control'
```

The path above is specific to this machine. From the project root run:

```bash
uv python install 3.12
uv sync --locked
```

This creates `.venv` and installs the locked dependencies, including MediaPipe, OpenCV, and `dbus-fast`. The bundled hand model is checksum-verified; if it is absent, the app downloads it to the local cache. The Python packages and optional model download need internet access during setup.

### 4. Start the application

From the project root, start with a dry run:

```bash
uv run gesture-control run --device /dev/video0 --dry-run
```

Replace `/dev/video0` with the camera node found below if necessary. To control the desktop, run:

```bash
uv run gesture-control run --device /dev/video0
```

The default tries GPU inference and falls back to CPU. To require the GPU and avoid preview overhead:

```bash
uv run gesture-control run --device /dev/video0 --inference-delegate gpu --no-preview
```

The GPU command fails if the delegate cannot initialize. GPU execution needs a compatible GPU and graphics stack; MediaPipe uses OpenGL ES on Linux. The app prints its selected delegate on startup. Stop with `q` or Escape in the preview, or Ctrl+C in the terminal. If screen size detection fails, append `--screen-size 1920x1080` using your actual desktop dimensions.

### Try gesture typing with Plasma Keyboard

Install `plasma-keyboard` and select **Plasma Keyboard** in KDE System Settings → Keyboard → Virtual Keyboard. Then, from the project root, run:

```bash
uv run gesture-control run --device /dev/video0 --inference-delegate gpu --no-preview --show-keyboard
```

After the camera opens, you have 10 seconds to focus a text field. The app then asks KWin to show the keyboard for that field. Point with one hand, and use a short middle-finger hold and release on the other hand as a left click on a key. See [GESTURES.md](GESTURES.md) for the poses. If the keyboard does not appear, confirm the selected field supports the Plasma input method; the command reports the request, not proof that a key was typed. This trial uses your existing cursor and click behavior, which still requires live validation.

For the experimental Vocalinux gesture, install and start Vocalinux separately, configure its shortcut as Right Shift in push-to-talk mode, and select the default microphone. The `parec` tool (provided by `libpulse` on Arch) and `ydotool` must be available. Focus the text field and run:

```bash
uv run gesture-control run --device /dev/video0 --inference-delegate gpu --no-preview --voice-gesture
```

Hold both hands in the curled-finger typing pose to request dictation. A separate sound-level monitor releases the shortcut after speech and a pause; Vocalinux transcribes into the application with focus. See [the gesture guide](GESTURES.md#start-vocalinux-dictation-experimental) for limitations and dry-run instructions. This integration requires live testing on your system.

## Camera and session diagnostics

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
