# Gesture reference

Keep your hands visible to the webcam. Times below are recognition thresholds: the action occurs after the camera has captured enough clear frames. Start with dry run to see what is recognized without controlling the desktop:

```bash
uv run gesture-control run --device /dev/video0 --inference-delegate gpu --dry-run
```

## Move the cursor

**Hands:** One pointing hand; also used as the pointing hand in two-hand mode.

**Pose:** Extend your index finger, hold your thumb out from the palm, and curl your middle, ring, and little fingers. Keep the pose for about 80 ms, then move your index fingertip.

**Effect:** Moves the cursor relative to its current position. The first detected position sets an anchor; movement is smoothed. Horizontal movement is opposite to the apparent movement in the mirrored preview. Adjust speed with `--cursor-sensitivity`.

## Right click

**Hands:** Two. Hold the cursor-pointing pose with one hand. Use the other as the control hand.

**Pose:** On the control hand, straighten the index and middle fingers for about 80 ms. Keep the middle finger straight and bend the index finger for about 60 ms. Straighten the index again before the next click.

**Effect:** Sends one right click at the cursor. The pointing hand must retain its pointing lock; a brief pose change is tolerated. Right clicks have a 400 ms cooldown.

## Left click, hold, and drag

**Hands:** Two. Point with one hand and use the other as the control hand.

**Pose:** On the control hand, straighten index and middle for about 80 ms. Keep the index straight and bend the middle finger for at least 50 ms. Straighten the middle finger fully to release.

**Effect:** Presses and holds the left mouse button while the middle finger stays bent. A press followed by release produces a click; move the pointing hand before release to drag. The button is also released if the required tracking or pointing lock is lost.

## One-hand pinch hold and drag

**Hands:** One.

**Pose:** First show the thumb and index finger apart. Bring their tips together and keep them pinched for more than one second. Move the hand while holding, then separate the fingertips.

**Effect:** Holds the left mouse button and moves the cursor for dragging. Separating the fingers releases the button. This hold takes priority over other one-hand gestures while active.

## Show or restore the desktop

**Hands:** One.

**Pose:** Pinch thumb and index together for about 120 ms. Flick sideways, then open the pinch within about 1.5 seconds. The movement must be deliberate, at least about 0.2 palm widths.

**Effect:** Toggles KWin Show Desktop: hides windows to reveal the desktop, or restores them. Either flick direction is accepted by default; `--direction left` or `--direction right` restricts it using the unmirrored camera image. A pinch held longer than one second can instead become the pinch hold.

## Scroll down

**Hands:** One.

**Start pose:** Raise and straighten index and middle, with ring and little fingers curled. Hold for about 120 ms.

**End pose:** Bend both raised fingers into the palm, keeping ring and little fingers curled. Hold the end pose for about 60 ms, within two seconds of leaving the start pose. Avoid touching the thumb and index tips together.

**Effect:** Sends five downward mouse-wheel steps to the target under the cursor. This is an approximation of half a page; the actual distance depends on the application and its scroll settings. The action fires once per transition. Return to the start pose to rearm.

## Start Vocalinux dictation (experimental)

**Hands:** Two. Enable this gesture with `--voice-gesture` and keep Vocalinux running in push-to-talk mode with Right Shift as its shortcut. Select the default microphone in Vocalinux and place focus in the text field before starting; use `--no-preview` so the preview does not take focus.

**Pose:** Hold both hands in front of the camera like you are resting them on a keyboard, with the fingers curled. Hold the pose for about 0.8 seconds. Move out of the pose for at least 0.4 seconds to rearm it. The recognizer requires at least three curled fingers on each detected hand and does not require a particular thumb position.

**Effect:** The app holds Vocalinux's Right Shift shortcut and independently monitors the default microphone for speech. It releases the shortcut after approximately 1.5 seconds of silence, allowing Vocalinux to transcribe and type into the currently focused application. It also releases after 12 seconds without detected speech or after two minutes. Gesture actions are suspended while recording. `--dry-run` reports the pose without opening the microphone or sending the shortcut.

The monitor uses sound level rather than speech understanding, so background noise can delay stopping and quiet speech may be missed. Vocalinux and the monitor both need access to the same default microphone. Recognition, shortcut delivery, typing, and camera pose have not yet been verified together in a live session. Avoid using this gesture while a separate Vocalinux recording is already active.

## Switch to the previous window

**Hands:** One.

**Pose:** Raise and straighten index and middle, with ring and little fingers curled; thumb position does not matter. Hold for about 120 ms, then move the palm clearly horizontally or vertically by at least about 0.65 palm widths within about 0.85 seconds.

**Effect:** Sends Alt+Tab to activate the previous window. Lower the hand to rearm. This shares the starting pose with scroll: keep the hand still and bend both fingers for scrolling, or move the palm for window switching.

## Operating notes

- With two hands visible, one hand must hold the pointing lock and the other controls right click and left hold. One-hand flick, pinch hold, scrolling, and window switching are suppressed in this mode.
- Cursor control and mouse-button gestures require `ydotool` and access to its daemon and `/dev/uinput`. Scrolling and window switching also use `ydotool`.
- `--no-cursor` disables cursor movement and mouse-button gestures. `--dry-run` reports recognized gestures without sending desktop actions. Use Ctrl+C to stop without a preview, or `q` or Escape in the preview.
- Desktop actions are skipped while the screen is locked or its lock state is unknown. The app attempts to release a held left button on tracking loss, camera failure, screen lock, and exit.
- Thumb-inward clicking, finger snapping, and the four-finger Overview gesture are not active gestures.
- These descriptions reflect the current implementation. Live recognition, scroll distance, and response can vary with camera position, lighting, and the target application.
