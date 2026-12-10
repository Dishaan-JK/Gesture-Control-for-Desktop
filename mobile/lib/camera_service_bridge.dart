import 'package:flutter/services.dart';

sealed class CameraServiceEvent {
  const CameraServiceEvent();
}

final class CameraServiceReady extends CameraServiceEvent {
  const CameraServiceReady();
}

final class CameraServiceStopped extends CameraServiceEvent {
  const CameraServiceStopped();
}

final class CameraServiceError extends CameraServiceEvent {
  const CameraServiceError(this.message);

  final String message;
}

final class CameraFrameEvent extends CameraServiceEvent {
  const CameraFrameEvent({
    required this.width,
    required this.height,
    required this.rotationDegrees,
    required this.timestampMilliseconds,
    required this.planes,
  });

  final int width;
  final int height;
  final int rotationDegrees;
  final int timestampMilliseconds;
  final List<CameraPlane> planes;
}

final class CameraPlane {
  const CameraPlane({
    required this.bytes,
    required this.bytesPerRow,
    required this.bytesPerPixel,
  });

  final Uint8List bytes;
  final int bytesPerRow;
  final int bytesPerPixel;
}

class CameraServiceBridge {
  static const _methodChannel = MethodChannel('gesture_phone/camera');
  static const _eventChannel = EventChannel('gesture_phone/camera_frames');

  Future<bool> requestPermission() async =>
      await _methodChannel.invokeMethod<bool>('requestPermission') ?? false;

  Future<void> start() => _methodChannel.invokeMethod<void>('start');

  Future<void> stop() => _methodChannel.invokeMethod<void>('stop');

  Future<bool> isRunning() async =>
      await _methodChannel.invokeMethod<bool>('isRunning') ?? false;

  Stream<CameraServiceEvent> get events =>
      _eventChannel.receiveBroadcastStream().map(_decodeEvent);

  CameraServiceEvent _decodeEvent(Object? rawEvent) {
    if (rawEvent is! Map) {
      throw const FormatException('Camera service sent an invalid event.');
    }
    final type = rawEvent['type'];
    if (type == 'ready') return const CameraServiceReady();
    if (type == 'stopped') return const CameraServiceStopped();
    if (type == 'error') {
      return CameraServiceError(
        rawEvent['message']?.toString() ?? 'Camera error.',
      );
    }
    if (type != 'frame') {
      throw FormatException('Unknown camera service event: $type');
    }

    final rawPlanes = rawEvent['planes'];
    if (rawPlanes is! List || rawPlanes.length != 3) {
      throw const FormatException(
        'Camera frame must contain three YUV planes.',
      );
    }
    final planes = rawPlanes
        .map((rawPlane) {
          if (rawPlane is! Map || rawPlane['bytes'] is! Uint8List) {
            throw const FormatException(
              'Camera frame contains an invalid YUV plane.',
            );
          }
          return CameraPlane(
            bytes: rawPlane['bytes'] as Uint8List,
            bytesPerRow: _readInt(rawPlane, 'bytesPerRow'),
            bytesPerPixel: _readInt(rawPlane, 'bytesPerPixel'),
          );
        })
        .toList(growable: false);

    return CameraFrameEvent(
      width: _readInt(rawEvent, 'width'),
      height: _readInt(rawEvent, 'height'),
      rotationDegrees: _readInt(rawEvent, 'rotationDegrees'),
      timestampMilliseconds: _readInt(rawEvent, 'timestampMilliseconds'),
      planes: planes,
    );
  }

  int _readInt(Map<dynamic, dynamic> event, String key) {
    final value = event[key];
    if (value is! int) {
      throw FormatException('Camera event field "$key" is invalid.');
    }
    return value;
  }
}
