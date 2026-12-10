import 'package:flutter/services.dart';

import 'gesture_engine.dart';

class PhoneActionBridge {
  static const _channel = MethodChannel('gesture_phone/accessibility');

  Future<bool> isAccessibilityEnabled() async {
    try {
      return await _channel.invokeMethod<bool>('isEnabled') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> openAccessibilitySettings() async {
    await _channel.invokeMethod<void>('openSettings');
  }

  Future<void> setCursor(OffsetPoint point) async {
    try {
      await _channel.invokeMethod<void>('setCursor', {
        'x': point.x,
        'y': point.y,
      });
    } on PlatformException {
      // Camera tracking remains useful when Android has just disabled the service.
    } on MissingPluginException {
      // The native service is Android-only.
    }
  }

  Future<void> hideCursor() async {
    try {
      await _channel.invokeMethod<void>('hideCursor');
    } on PlatformException {
      // The service may be disconnected while the app is shutting down.
    } on MissingPluginException {
      // The native service is Android-only.
    }
  }

  Future<void> dispatch(MobileAction action) async {
    final args = <String, Object?>{
      'x': action.position.dx,
      'y': action.position.dy,
    };
    switch (action.kind) {
      case MobileActionKind.tap:
        await _sendAction('tapAt', args);
      case MobileActionKind.scrollUp:
        await _sendAction('scrollUpAt', args);
      case MobileActionKind.scrollDown:
        await _sendAction('scrollDownAt', args);
      case MobileActionKind.home:
        await _sendAction('home');
      case MobileActionKind.recents:
        await _sendAction('recents');
    }
  }

  Future<void> _sendAction(
    String method, [
    Map<String, Object?>? arguments,
  ]) async {
    final accepted = await _channel.invokeMethod<bool>(method, arguments);
    if (accepted == false) {
      throw PlatformException(code: 'action_not_accepted', message: method);
    }
  }
}

class OffsetPoint {
  const OffsetPoint(this.x, this.y);

  final double x;
  final double y;
}
