import 'dart:async';
import 'dart:ui' as ui;
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/widgets.dart';
import 'package:mediapipe_vision/mediapipe_vision.dart';

import 'camera_service_bridge.dart';
import 'gesture_engine.dart';
import 'phone_action_bridge.dart';

final gestureSessionProvider =
    NotifierProvider<GestureSessionController, GestureSessionState>(
      GestureSessionController.new,
    );

@immutable
class GestureSessionState {
  const GestureSessionState({
    this.isStarting = false,
    this.isRunning = false,
    this.accessibilityEnabled = false,
    this.handCount = 0,
    this.status = 'Camera is off',
    this.lastAction = 'No action yet',
    this.cursor,
    this.preview,
    this.previewRotation = 0,
    this.hands = const [],
    this.error,
  });

  final bool isStarting;
  final bool isRunning;
  final bool accessibilityEnabled;
  final int handCount;
  final String status;
  final String lastAction;
  final Offset? cursor;
  final ui.Image? preview;
  final int previewRotation;
  final List<HandPose> hands;
  final String? error;

  GestureSessionState copyWith({
    bool? isStarting,
    bool? isRunning,
    bool? accessibilityEnabled,
    int? handCount,
    String? status,
    String? lastAction,
    Offset? cursor,
    bool clearCursor = false,
    ui.Image? preview,
    bool clearPreview = false,
    int? previewRotation,
    List<HandPose>? hands,
    String? error,
    bool clearError = false,
  }) => GestureSessionState(
    isStarting: isStarting ?? this.isStarting,
    isRunning: isRunning ?? this.isRunning,
    accessibilityEnabled: accessibilityEnabled ?? this.accessibilityEnabled,
    handCount: handCount ?? this.handCount,
    status: status ?? this.status,
    lastAction: lastAction ?? this.lastAction,
    cursor: clearCursor ? null : cursor ?? this.cursor,
    preview: clearPreview ? null : preview ?? this.preview,
    previewRotation: previewRotation ?? this.previewRotation,
    hands: hands ?? this.hands,
    error: clearError ? null : error ?? this.error,
  );
}

class GestureSessionController extends Notifier<GestureSessionState> {
  final _cameraBridge = CameraServiceBridge();
  final _bridge = PhoneActionBridge();
  final _engine = GestureEngine();

  HandLandmarker? _landmarker;
  StreamSubscription<CameraServiceEvent>? _cameraSubscription;
  Completer<void>? _cameraReady;
  bool _processingFrame = false;
  int _lastTimestamp = -1;
  int _lastUiUpdateMs = -1000;
  int _lastCursorUpdateMs = -1000;
  int? _lastRotationDegrees;
  int _startGeneration = 0;
  bool _reportedFrameError = false;

  @override
  GestureSessionState build() {
    ref.onDispose(() => unawaited(_releaseResources()));
    return const GestureSessionState();
  }

  Future<void> refreshAccessibility() async {
    final enabled = await _bridge.isAccessibilityEnabled();
    state = state.copyWith(accessibilityEnabled: enabled);
  }

  Future<void> openAccessibilitySettings() =>
      _bridge.openAccessibilitySettings();

  Future<void> start() async {
    if (state.isStarting || state.isRunning) return;
    final generation = ++_startGeneration;
    state = state.copyWith(
      isStarting: true,
      status: 'Starting camera and hand tracking',
      clearError: true,
    );
    await refreshAccessibility();
    if (generation != _startGeneration) {
      return;
    }

    try {
      final cameraGranted = await _cameraBridge.requestPermission();
      if (generation != _startGeneration) {
        return;
      }
      if (!cameraGranted) {
        throw StateError('Camera permission was not granted.');
      }

      _landmarker = await HandLandmarker.create(
        HandLandmarkerOptions(
          model: VisionModels.handLandmarker,
          numHands: 2,
          runningMode: RunningMode.video,
          minHandDetectionConfidence: 0.65,
          minHandPresenceConfidence: 0.65,
          minTrackingConfidence: 0.65,
        ),
      );
      if (generation != _startGeneration) {
        await _releaseResources();
        return;
      }

      _cameraReady = Completer<void>();
      _cameraSubscription = _cameraBridge.events.listen(
        _onCameraEvent,
        onError: _onCameraStreamError,
      );
      final cameraReady = _cameraReady!.future.timeout(
        const Duration(seconds: 12),
      );
      _lastTimestamp = -1;
      _lastRotationDegrees = null;
      _lastUiUpdateMs = -1000;
      _lastCursorUpdateMs = -1000;
      _reportedFrameError = false;
      await _cameraBridge.start();
      await cameraReady;
      if (generation != _startGeneration) {
        await _releaseResources();
        return;
      }
      state = state.copyWith(
        isStarting: false,
        isRunning: true,
        status: state.accessibilityEnabled
            ? 'Point with one index; use the other hand when available'
            : 'Hand tracking is active; enable Android control below',
      );
    } catch (error) {
      await _releaseResources();
      if (generation != _startGeneration) return;
      state = state.copyWith(
        isStarting: false,
        isRunning: false,
        status: 'Could not start tracking',
        error: error.toString(),
      );
    }
  }

  Future<void> stop({String status = 'Camera is off'}) async {
    _startGeneration++;
    await _releaseResources();
    final oldPreview = state.preview;
    state = state.copyWith(
      isStarting: false,
      isRunning: false,
      handCount: 0,
      status: status,
      clearCursor: true,
      clearPreview: true,
      hands: const [],
    );
    if (oldPreview != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) => oldPreview.dispose());
    }
  }

  Future<void> _releaseResources() async {
    await _cameraSubscription?.cancel();
    _cameraSubscription = null;
    _cameraReady = null;
    try {
      await _cameraBridge.stop();
    } catch (_) {
      // The service may already be stopped after task removal or permission loss.
    }
    final landmarker = _landmarker;
    _landmarker = null;
    if (landmarker != null) await landmarker.dispose();
    await _bridge.hideCursor();
  }

  void _onCameraEvent(CameraServiceEvent event) {
    switch (event) {
      case CameraServiceReady():
        final ready = _cameraReady;
        if (ready != null && !ready.isCompleted) ready.complete();
      case CameraServiceStopped():
        final ready = _cameraReady;
        if (ready != null && !ready.isCompleted) {
          ready.completeError(
            StateError('Camera service stopped before capture started.'),
          );
        } else if (state.isRunning) {
          unawaited(stop(status: 'Camera stopped from its notification'));
        }
      case CameraServiceError(:final message):
        final ready = _cameraReady;
        if (ready != null && !ready.isCompleted) {
          ready.completeError(StateError(message));
        } else {
          state = state.copyWith(
            status: 'Camera service stopped',
            error: message,
          );
          unawaited(stop(status: 'Camera service stopped'));
        }
      case CameraFrameEvent():
        _onCameraFrame(event);
    }
  }

  void _onCameraStreamError(Object error, StackTrace stackTrace) {
    final ready = _cameraReady;
    if (ready != null && !ready.isCompleted) {
      ready.completeError(error, stackTrace);
      return;
    }
    state = state.copyWith(error: 'Camera stream failed: $error');
    unawaited(stop(status: 'Camera stream failed'));
  }

  void _onCameraFrame(CameraFrameEvent frame) {
    if (_processingFrame ||
        _landmarker == null ||
        !state.isRunning && !state.isStarting) {
      return;
    }
    _processingFrame = true;
    unawaited(_processFrame(frame));
  }

  Future<void> _processFrame(CameraFrameEvent frame) async {
    try {
      final landmarker = _landmarker;
      if (landmarker == null) return;
      final rgba = _yuv420ToRgba(frame);
      _lastTimestamp = frame.timestampMilliseconds > _lastTimestamp
          ? frame.timestampMilliseconds
          : _lastTimestamp + 1;
      final result = await landmarker.detectForVideo(
        VisionImage.fromPixels(
          pixels: rgba,
          width: frame.width,
          height: frame.height,
          format: VisionPixelFormat.rgba,
          bytesPerRow: frame.width * 4,
        ),
        timestampMilliseconds: _lastTimestamp,
        rotationDegrees: frame.rotationDegrees,
      );
      if (!state.isRunning && !state.isStarting) return;
      final hands = <HandPose>[];
      for (var index = 0; index < result.handLandmarks.length; index++) {
        final landmarks = result.handLandmarks[index];
        if (landmarks.length < 21) continue;
        final handedness =
            index < result.handedness.length &&
                result.handedness[index].isNotEmpty
            ? result.handedness[index].first
            : null;
        final worldLandmarks = index < result.handWorldLandmarks.length
            ? result.handWorldLandmarks[index]
            : const [];
        hands.add(
          HandPose(
            landmarks: landmarks
                .map(
                  (point) => _rotateLandmark(
                    Offset(point.x, point.y),
                    frame.rotationDegrees,
                  ),
                )
                .toList(growable: false),
            handedness: handedness?.categoryName,
            handednessScore: handedness?.score,
            worldLandmarks: worldLandmarks.length >= 21
                ? worldLandmarks
                      .map((point) => HandVector3(point.x, point.y, point.z))
                      .toList(growable: false)
                : null,
          ),
        );
      }
      final nowMilliseconds = _lastTimestamp;
      if (_lastRotationDegrees != null &&
          _lastRotationDegrees != frame.rotationDegrees) {
        _engine.update(const [], nowMilliseconds / 1000);
      }
      _lastRotationDegrees = frame.rotationDegrees;
      final frameResult = _engine.update(hands, nowMilliseconds / 1000);
      final frameCursor = frameResult.cursor;
      if (frameCursor != null && state.accessibilityEnabled) {
        if (nowMilliseconds - _lastCursorUpdateMs >= 33) {
          _lastCursorUpdateMs = nowMilliseconds;
          unawaited(
            _bridge.setCursor(OffsetPoint(frameCursor.dx, frameCursor.dy)),
          );
        }
      }
      var lastAction = state.lastAction;
      if (frameResult.action != null) {
        lastAction = _actionLabel(frameResult.action!.kind);
        if (state.accessibilityEnabled) {
          try {
            await _bridge.dispatch(frameResult.action!);
          } catch (error) {
            state = state.copyWith(error: 'Phone action failed: $error');
          }
        }
      }
      if (nowMilliseconds - _lastUiUpdateMs >= 80 ||
          frameResult.action != null) {
        _lastUiUpdateMs = nowMilliseconds;
        final preview = await _decodePreview(rgba, frame.width, frame.height);
        if (!state.isRunning && !state.isStarting) {
          preview.dispose();
          return;
        }
        final oldPreview = state.preview;
        state = state.copyWith(
          handCount: frameResult.handCount,
          status: frameResult.status,
          lastAction: lastAction,
          cursor: frameCursor,
          preview: preview,
          previewRotation: frame.rotationDegrees,
          hands: hands,
        );
        if (oldPreview != null) {
          WidgetsBinding.instance.addPostFrameCallback(
            (_) => oldPreview.dispose(),
          );
        }
      }
    } catch (error) {
      if (!_reportedFrameError) {
        _reportedFrameError = true;
        state = state.copyWith(
          status: 'Hand tracking stopped after a camera error',
          error: error.toString(),
        );
        unawaited(stop(status: 'Hand tracking stopped after a camera error'));
      }
    } finally {
      _processingFrame = false;
    }
  }

  Future<ui.Image> _decodePreview(Uint8List rgba, int width, int height) {
    final completer = Completer<ui.Image>();
    ui.decodeImageFromPixels(
      rgba,
      width,
      height,
      ui.PixelFormat.rgba8888,
      completer.complete,
    );
    return completer.future;
  }

  // MediaPipe returns coordinates in the unrotated input image. Match the
  // clockwise rotation used by the camera preview and gesture engine.
  Offset _rotateLandmark(Offset point, int degrees) =>
      switch (((degrees ~/ 90) % 4 + 4) % 4) {
        1 => Offset(1 - point.dy, point.dx),
        2 => Offset(1 - point.dx, 1 - point.dy),
        3 => Offset(point.dy, 1 - point.dx),
        _ => point,
      };

  String _actionLabel(MobileActionKind kind) => switch (kind) {
    MobileActionKind.tap => 'Tap',
    MobileActionKind.scrollUp => 'Scroll up',
    MobileActionKind.scrollDown => 'Scroll down',
    MobileActionKind.home => 'Home',
    MobileActionKind.recents => 'Recents',
  };

  Uint8List _yuv420ToRgba(CameraFrameEvent frame) {
    if (frame.planes.length < 3) {
      throw StateError('The camera did not provide a three-plane YUV frame.');
    }
    final yPlane = frame.planes[0];
    final uPlane = frame.planes[1];
    final vPlane = frame.planes[2];
    final rgba = Uint8List(frame.width * frame.height * 4);

    for (var row = 0; row < frame.height; row++) {
      final yRow = row * yPlane.bytesPerRow;
      final uvRow = (row >> 1);
      for (var column = 0; column < frame.width; column++) {
        final y = yPlane.bytes[yRow + column * yPlane.bytesPerPixel];
        final uvColumn = column >> 1;
        final u =
            uPlane.bytes[uvRow * uPlane.bytesPerRow +
                uvColumn * uPlane.bytesPerPixel] -
            128;
        final v =
            vPlane.bytes[uvRow * vPlane.bytesPerRow +
                uvColumn * vPlane.bytesPerPixel] -
            128;
        final luminance = (y - 16).clamp(0, 255).toInt();
        final base = (row * frame.width + column) * 4;
        rgba[base] = ((298 * luminance + 409 * v + 128) >> 8)
            .clamp(0, 255)
            .toInt();
        rgba[base + 1] = ((298 * luminance - 100 * u - 208 * v + 128) >> 8)
            .clamp(0, 255)
            .toInt();
        rgba[base + 2] = ((298 * luminance + 516 * u + 128) >> 8)
            .clamp(0, 255)
            .toInt();
        rgba[base + 3] = 255;
      }
    }
    return rgba;
  }
}
