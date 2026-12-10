# Gesture Phone

Android phone gesture controls built with Flutter, Riverpod, and MediaPipe Hand Landmarker. The front camera tracks up to two hands at 640×480 through an Android camera foreground service. One visible hand is enough for all supported gestures. Frames stay on the device and are processed locally; they are not recorded or sent over the network.

## Requirements

- Flutter 3.44 or newer and Dart 3.12 or newer
- JDK 17 or newer
- Android 9 (API 28) or newer
- A front camera

## Run

From this directory:

```bash
flutter pub get
dart run mediapipe_core:bundle_models --check
flutter run
```

The pinned Hand Landmarker Full model is bundled under its verified hash in `assets/mediapipe/`; nothing is downloaded while the app runs. Camera permission is requested when tracking starts. Android displays an ongoing tracking notification while the camera service is active. Tracking continues when you switch apps, and stops when you press **Stop Tracking**, stop it from the notification, or close Gesture Phone from Recents. Enable **Gesture Phone** in Android Accessibility settings to dispatch phone actions; the service can perform gestures and show a cursor overlay but cannot read screen contents.

## Gestures with one or two hands

With one hand visible, that hand can point, bend its index to tap or scroll, pinch for Home, or wave two raised fingers for Recent apps. If both hands are visible, extend one index finger to point and use the other hand for every action: bend its index to tap or scroll, pinch for Home, or wave two fingers for Recent apps. The pointing hand only steers the cursor in two-hand mode.

| Gesture | Phone action |
| --- | --- |
| Index extended with middle, ring, and little fingers curled | Move the cursor. |
| Bend and release the other hand's index while its palm stays still | Tap at the pointing cursor. The app measures index bend from 3D hand landmarks. |
| Bend the other hand's index while moving its palm vertically | Scroll the page. Hand up scrolls content down; hand down scrolls content up. |
| Thumb-index pinch | Open Android Home. |
| Raise index and middle, hold briefly, then wave clearly on one axis | Open Android Recent apps. The Android system controls which recent app cards it shows. |

The app recognizes actions with either one or two hands in view. Drag, long-press, keyboard, and dictation controls are not included. The camera notification keeps capture visible while Gesture Phone is in the background; dismissing its app task from Recents stops the service.

## Stack

- Flutter / Dart with `flutter_riverpod`
- `mediapipe_vision` for local hand landmarks and 3D world points
- Android Camera2 foreground service for background camera frames
- Android `AccessibilityService` for taps, scrolls, Home, and Recent apps

No account, backend, audio permission, keyboard integration, or network request is used by the running app.
