import 'dart:math' as math;

import 'package:flutter/widgets.dart';

enum MobileActionKind { tap, scrollUp, scrollDown, home, recents }

class MobileAction {
  const MobileAction(this.kind, this.position);

  final MobileActionKind kind;
  final Offset position;
}

class GestureFrame {
  const GestureFrame({
    required this.handCount,
    required this.status,
    this.cursor,
    this.action,
  });

  final int handCount;
  final String status;
  final Offset? cursor;
  final MobileAction? action;
}

class HandVector3 {
  const HandVector3(this.x, this.y, this.z);

  final double x;
  final double y;
  final double z;
}

class HandPose {
  const HandPose({
    required this.landmarks,
    this.worldLandmarks,
    this.handedness,
    this.handednessScore,
    this.trackingId,
  });

  final List<Offset> landmarks;
  final List<HandVector3>? worldLandmarks;
  final String? handedness;
  final double? handednessScore;
  final String? trackingId;
}

/// In two-hand mode one hand points and the other handles actions; one-hand
/// gesture control remains available when only one hand is visible.
class GestureEngine {
  static const _pinchEnter = 0.25;
  static const _pinchExit = 0.46;
  static const _flexStraight = 0.20;
  static const _flexBent = 0.34;
  static const _flexActionDelta = 0.12;
  static const _scrollTravel = 0.48;
  static const _tapTravel = 0.20;
  static const _waveTravel = 0.58;

  String? _pointerId;
  String? _controlId;
  String? _singleHandPointerId;
  int? _modeHandCount;
  Offset? _smoothedCursor;

  double? _pinchStartedAt;
  bool _waitingForPinchRelease = false;
  double? _pinchReleaseAt;

  double? _wavePoseStartedAt;
  Offset? _waveAnchor;
  Offset? _filteredWavePalm;
  double _wavePalmWidth = 1;
  double? _waveArmedAt;
  String? _waveAxis;
  String? _waveCandidateAxis;
  int _waveCandidateDirection = 0;
  int _waveCandidateFrames = 0;
  int _waveTravelFrames = 0;
  double _wavePreviousTravel = 0;
  bool _waitingForWaveNeutral = false;
  double? _waveNeutralAt;

  double? _filteredIndexFlex;
  double? _extendedAt;
  double? _baselineFlex;
  bool _indexGestureActive = false;
  double _indexStartFlex = 0;
  double _indexMaxFlexDelta = 0;
  Offset? _indexStartPalm;
  Offset? _indexStartCursor;
  bool _waitingForIndexNeutral = false;
  double? _indexNeutralAt;

  GestureFrame update(List<HandPose> hands, double nowSeconds) {
    if (hands.isEmpty) {
      _resetAll();
      return GestureFrame(handCount: 0, status: 'Show a hand to start');
    }

    if (hands.length == 1) {
      if (_modeHandCount != 1) {
        _resetAll();
        _modeHandCount = 1;
      }
      return _updateSingleHand(hands.single, nowSeconds);
    }

    if (_modeHandCount != 2) {
      _resetAll();
      _modeHandCount = 2;
    }
    final activeHands = hands.take(2).toList(growable: false);
    final roles = _resolveRoles(activeHands);
    if (roles == null) {
      HandPose? controlHand;
      for (final hand in activeHands) {
        if (_isControlGesturePose(hand)) {
          controlHand = hand;
          break;
        }
      }
      if (controlHand != null) {
        final controlFrame = _updateControlHand(
          controlHand,
          const Offset(0.5, 0.5),
          nowSeconds,
        );
        if (controlFrame != null) {
          return GestureFrame(
            handCount: activeHands.length,
            status: controlFrame.$1,
            action: controlFrame.$2,
          );
        }
      }
      return GestureFrame(
        handCount: activeHands.length,
        status: 'Point with one index finger; use the other hand for actions',
      );
    }
    final (pointer, control) = roles;
    final cursor = _cursorFor(pointer);

    final controlFrame = _updateControlHand(control, cursor, nowSeconds);
    if (controlFrame != null) {
      _resetIndexGesture();
      return GestureFrame(
        handCount: activeHands.length,
        status: controlFrame.$1,
        cursor: cursor,
        action: controlFrame.$2,
      );
    }

    final indexFrame = _updatePointingIndex(
      control,
      cursor,
      nowSeconds,
      cursorHand: false,
    );
    return GestureFrame(
      handCount: activeHands.length,
      status: indexFrame.$1,
      cursor: cursor,
      action: indexFrame.$2,
    );
  }

  GestureFrame _updateSingleHand(HandPose hand, double now) {
    final handId = _idFor(hand, 0);
    if (_singleHandPointerId != null && _singleHandPointerId != handId) {
      _singleHandPointerId = null;
      _resetGestureStates();
    }
    if (_singleHandPointerId == null && _isPointing(hand)) {
      _singleHandPointerId = handId;
      _resetGestureStates();
    }

    final isPointingHand = _singleHandPointerId == handId;
    final cursor = isPointingHand ? _cursorFor(hand) : null;
    final actionPosition = cursor ?? const Offset(0.5, 0.5);
    final controlFrame = _updateControlHand(hand, actionPosition, now);
    if (controlFrame != null) {
      _resetIndexGesture();
      return GestureFrame(
        handCount: 1,
        status: controlFrame.$1,
        cursor: cursor,
        action: controlFrame.$2,
      );
    }

    if (!isPointingHand) {
      return const GestureFrame(
        handCount: 1,
        status:
            'Point and bend to tap or scroll; pinch Home or wave for Recents',
      );
    }
    final indexFrame = _updatePointingIndex(hand, cursor!, now);
    return GestureFrame(
      handCount: 1,
      status: indexFrame.$1,
      cursor: cursor,
      action: indexFrame.$2,
    );
  }

  (HandPose, HandPose)? _resolveRoles(List<HandPose> hands) {
    if (_pointerId != null && _controlId != null) {
      HandPose? pointer;
      HandPose? control;
      for (var index = 0; index < hands.length; index++) {
        final id = _idFor(hands[index], index);
        if (id == _pointerId) pointer = hands[index];
        if (id == _controlId) control = hands[index];
      }
      if (pointer != null && control != null) return (pointer, control);
      _resetRoles();
    }

    final pointing = <int>[];
    for (var index = 0; index < hands.length; index++) {
      if (_isPointing(hands[index])) pointing.add(index);
    }
    if (pointing.length != 1) return null;
    final pointerIndex = pointing.single;
    final controlIndex = pointerIndex == 0 ? 1 : 0;
    _pointerId = _idFor(hands[pointerIndex], pointerIndex);
    _controlId = _idFor(hands[controlIndex], controlIndex);
    _resetGestureStates();
    return (hands[pointerIndex], hands[controlIndex]);
  }

  String _idFor(HandPose hand, int index) {
    final label = hand.handedness;
    if (label != null &&
        label.isNotEmpty &&
        (hand.handednessScore ?? 1) >= 0.35) {
      return label;
    }
    return hand.trackingId ?? 'hand-$index';
  }

  bool _isControlGesturePose(HandPose hand) {
    final width = _palmWidth(hand);
    if (width <= 0) return false;
    final pinchRatio = _distance(hand.landmarks[4], hand.landmarks[8]) / width;
    return pinchRatio <= _pinchExit || _isTwoFingerPose(hand);
  }

  (String, MobileAction?)? _updateControlHand(
    HandPose hand,
    Offset cursor,
    double now,
  ) {
    final pinch = _updateHomePinch(hand, cursor, now);
    if (pinch != null) return pinch;
    return _updateRecentsWave(hand, cursor, now);
  }

  (String, MobileAction?)? _updateHomePinch(
    HandPose hand,
    Offset cursor,
    double now,
  ) {
    final width = _palmWidth(hand);
    if (width <= 0) return null;
    final pinchRatio = _distance(hand.landmarks[4], hand.landmarks[8]) / width;

    if (_waitingForPinchRelease) {
      if (pinchRatio >= _pinchExit) {
        _pinchReleaseAt ??= now;
        if (now - _pinchReleaseAt! >= 0.14) {
          _waitingForPinchRelease = false;
          _pinchStartedAt = null;
          _pinchReleaseAt = null;
        }
      } else {
        _pinchReleaseAt = null;
      }
      return ('Open hand to rearm Home', null);
    }

    if (pinchRatio <= _pinchEnter) {
      _pinchStartedAt ??= now;
      if (now - _pinchStartedAt! >= 0.14) {
        _waitingForPinchRelease = true;
        _pinchReleaseAt = null;
        _resetWave();
        return ('Home', MobileAction(MobileActionKind.home, cursor));
      }
      return ('Pinch to open Home', null);
    }

    if (pinchRatio >= _pinchExit) _pinchStartedAt = null;
    return null;
  }

  (String, MobileAction?)? _updateRecentsWave(
    HandPose hand,
    Offset cursor,
    double now,
  ) {
    final twoFingersUp = _isTwoFingerPose(hand);
    if (_waitingForWaveNeutral) {
      if (!twoFingersUp) {
        _waveNeutralAt ??= now;
        if (now - _waveNeutralAt! >= 0.18) {
          _waitingForWaveNeutral = false;
          _waveNeutralAt = null;
          _resetWave();
        }
      } else {
        _waveNeutralAt = null;
      }
      return ('Relax your hand to rearm Recents', null);
    }

    if (!twoFingersUp) {
      _resetWave();
      return null;
    }

    final palm = _palmCenter(hand);
    final width = _palmWidth(hand);
    if (_wavePoseStartedAt == null) {
      _wavePoseStartedAt = now;
      _filteredWavePalm = palm;
      return ('Raise index and middle to open Recents', null);
    }
    if (_waveArmedAt == null) {
      if (now - _wavePoseStartedAt! >= 0.16) {
        _rebaseWave(palm, width, now);
      }
      return ('Hold two fingers still, then wave', null);
    }

    _filteredWavePalm = Offset.lerp(_filteredWavePalm ?? palm, palm, 0.42);
    final filtered = _filteredWavePalm ?? palm;
    final anchor = _waveAnchor ?? filtered;
    final scale = math.max(width, _wavePalmWidth);
    final delta = filtered - anchor;
    final horizontal = delta.dx.abs() / scale;
    final vertical = delta.dy.abs() / scale;
    final candidateAxis = horizontal >= vertical * 1.35
        ? 'horizontal'
        : vertical >= horizontal * 1.35
        ? 'vertical'
        : null;
    final candidateTravel = candidateAxis == 'horizontal'
        ? horizontal
        : candidateAxis == 'vertical'
        ? vertical
        : 0.0;
    final candidateDirection = candidateAxis == null
        ? 0
        : candidateAxis == 'horizontal'
        ? (delta.dx < 0 ? -1 : 1)
        : (delta.dy < 0 ? -1 : 1);

    if (_waveAxis == null && candidateTravel >= 0.18) {
      if (candidateAxis == _waveCandidateAxis &&
          candidateDirection == _waveCandidateDirection) {
        _waveCandidateFrames++;
      } else {
        _waveCandidateAxis = candidateAxis;
        _waveCandidateDirection = candidateDirection;
        _waveCandidateFrames = 1;
      }
      if (_waveCandidateFrames >= 2) _waveAxis = candidateAxis;
    }

    final axisTravel = _waveAxis == 'horizontal' ? horizontal : vertical;
    final crossTravel = _waveAxis == 'horizontal' ? vertical : horizontal;
    if (_waveAxis != null && crossTravel > math.max(axisTravel * 0.7, 0.14)) {
      _clearWaveAxis();
    } else if (_waveAxis != null && axisTravel - _wavePreviousTravel >= 0.012) {
      _waveTravelFrames++;
      _wavePreviousTravel = axisTravel;
    }

    if (_waveAxis != null &&
        axisTravel >= _waveTravel &&
        _waveTravelFrames >= 2) {
      _waitingForWaveNeutral = true;
      _waveNeutralAt = null;
      return ('Recent apps', MobileAction(MobileActionKind.recents, cursor));
    }

    return ('Wave with two raised fingers to open Recent apps', null);
  }

  void _rebaseWave(Offset palm, double width, double now) {
    _filteredWavePalm = palm;
    _waveAnchor = palm;
    _wavePalmWidth = math.max(width, 1e-6).toDouble();
    _waveArmedAt = now;
    _clearWaveAxis();
  }

  void _clearWaveAxis() {
    _waveAxis = null;
    _waveCandidateAxis = null;
    _waveCandidateDirection = 0;
    _waveCandidateFrames = 0;
    _waveTravelFrames = 0;
    _wavePreviousTravel = 0;
  }

  void _resetWave() {
    _wavePoseStartedAt = null;
    _waveAnchor = null;
    _filteredWavePalm = null;
    _wavePalmWidth = 1;
    _waveArmedAt = null;
    _clearWaveAxis();
  }

  (String, MobileAction?) _updatePointingIndex(
    HandPose hand,
    Offset cursor,
    double now, {
    bool cursorHand = true,
  }) {
    final rawFlex = _indexFlex(hand);
    _filteredIndexFlex = _filteredIndexFlex == null
        ? rawFlex
        : _filteredIndexFlex! + (rawFlex - _filteredIndexFlex!) * 0.45;
    final flex = _filteredIndexFlex!;
    final palm = _palmCenter(hand);
    final width = math.max(_palmWidth(hand), 1e-6);

    if (_waitingForIndexNeutral) {
      if (flex <= _flexStraight) {
        _indexNeutralAt ??= now;
        if (now - _indexNeutralAt! >= 0.12) {
          _waitingForIndexNeutral = false;
          _indexNeutralAt = null;
          _extendedAt = now;
          _baselineFlex = flex;
        }
      } else {
        _indexNeutralAt = null;
      }
      return (
        cursorHand
            ? 'Extend index to rearm, bend to tap or scroll'
            : 'Straighten control index to rearm tap or scroll',
        null,
      );
    }

    if (!_indexGestureActive) {
      if (flex <= _flexStraight) {
        // Keep the bend window anchored to the latest straight frame. If this
        // is only set once, pointing for more than 700 ms disables later bends.
        _extendedAt = now;
        _baselineFlex = _baselineFlex == null
            ? flex
            : _baselineFlex! + (flex - _baselineFlex!) * 0.18;
        return (
          cursorHand
              ? 'Point to move; bend index to tap or scroll'
              : 'Control hand ready; bend index to tap or scroll',
          null,
        );
      }
      if (flex >= _flexBent &&
          _extendedAt != null &&
          now - _extendedAt! <= 0.70) {
        _indexGestureActive = true;
        _indexStartFlex = _baselineFlex ?? _flexStraight;
        _indexMaxFlexDelta = math.max(0, flex - _indexStartFlex);
        _indexStartPalm = palm;
        _indexStartCursor = cursor;
        _extendedAt = null;
      }
      return ('Index bending ${(flex * 100).round()}%', null);
    }

    final startPalm = _indexStartPalm ?? palm;
    final startCursor = _indexStartCursor ?? cursor;
    final deltaPalm = palm - startPalm;
    final verticalTravel = deltaPalm.dy / width;
    final horizontalTravel = deltaPalm.dx.abs() / width;
    final totalTravel = deltaPalm.distance / width;
    final flexDelta = flex - _indexStartFlex;
    _indexMaxFlexDelta = math.max(_indexMaxFlexDelta, flexDelta);

    if (_indexMaxFlexDelta >= _flexActionDelta &&
        verticalTravel <= -_scrollTravel) {
      _indexGestureActive = false;
      _waitingForIndexNeutral = true;
      _indexNeutralAt = null;
      return (
        'Scroll down',
        MobileAction(MobileActionKind.scrollDown, startCursor),
      );
    }
    if (_indexMaxFlexDelta >= _flexActionDelta &&
        verticalTravel >= _scrollTravel) {
      _indexGestureActive = false;
      _waitingForIndexNeutral = true;
      _indexNeutralAt = null;
      return (
        'Scroll up',
        MobileAction(MobileActionKind.scrollUp, startCursor),
      );
    }

    if (flex <= _flexStraight) {
      final shouldTap =
          _indexMaxFlexDelta >= _flexActionDelta &&
          totalTravel <= _tapTravel &&
          horizontalTravel <= _tapTravel;
      _indexGestureActive = false;
      _waitingForIndexNeutral = true;
      _indexNeutralAt = now;
      _extendedAt = null;
      if (shouldTap) {
        return ('Tap', MobileAction(MobileActionKind.tap, startCursor));
      }
      return (
        cursorHand
            ? 'Point to move; bend index to tap or scroll'
            : 'Control hand ready; bend index to tap or scroll',
        null,
      );
    }

    final percent = (flex * 100).round();
    if (totalTravel <= _tapTravel) {
      return ('Index bent $percent% — release for tap', null);
    }
    return ('Index bent $percent% — move vertically to scroll', null);
  }

  double _indexFlex(HandPose hand) {
    final world = hand.worldLandmarks;
    final wrist = world != null && world.length >= 9
        ? world[0]
        : HandVector3(hand.landmarks[0].dx, hand.landmarks[0].dy, 0);
    final mcp = world != null && world.length >= 9
        ? world[5]
        : HandVector3(hand.landmarks[5].dx, hand.landmarks[5].dy, 0);
    final pip = world != null && world.length >= 9
        ? world[6]
        : HandVector3(hand.landmarks[6].dx, hand.landmarks[6].dy, 0);
    final dip = world != null && world.length >= 9
        ? world[7]
        : HandVector3(hand.landmarks[7].dx, hand.landmarks[7].dy, 0);
    final tip = world != null && world.length >= 9
        ? world[8]
        : HandVector3(hand.landmarks[8].dx, hand.landmarks[8].dy, 0);
    final angle = _angleAt(pip, mcp, tip);
    final distalAngle = _angleAt(dip, pip, tip);
    final combinedBend = (180 - angle) + (180 - distalAngle) * 0.30;
    final wristDistance = _distance3(wrist, tip);
    final pipDistance = _distance3(wrist, pip);
    final extensionBend = pipDistance <= 1e-6
        ? 0.0
        : ((1.10 - wristDistance / pipDistance).clamp(0.0, 1.0)) * 35;
    return ((combinedBend + extensionBend).clamp(0.0, 180.0) / 110).clamp(
      0.0,
      1.0,
    );
  }

  double _angleAt(HandVector3 joint, HandVector3 first, HandVector3 second) {
    final a = HandVector3(
      first.x - joint.x,
      first.y - joint.y,
      first.z - joint.z,
    );
    final b = HandVector3(
      second.x - joint.x,
      second.y - joint.y,
      second.z - joint.z,
    );
    final aLength = _distance3(a, const HandVector3(0, 0, 0));
    final bLength = _distance3(b, const HandVector3(0, 0, 0));
    if (aLength <= 1e-6 || bLength <= 1e-6) return 180;
    final dot = a.x * b.x + a.y * b.y + a.z * b.z;
    final cosine = (dot / (aLength * bLength)).clamp(-1.0, 1.0);
    return math.acos(cosine) * 180 / math.pi;
  }

  double _distance3(HandVector3 a, HandVector3 b) => math.sqrt(
    math.pow(a.x - b.x, 2) + math.pow(a.y - b.y, 2) + math.pow(a.z - b.z, 2),
  );

  Offset _cursorFor(HandPose hand) {
    final tip = hand.landmarks[8];
    final raw = Offset(
      (1 - tip.dx).clamp(0.0, 1.0).toDouble(),
      tip.dy.clamp(0.0, 1.0).toDouble(),
    );
    _smoothedCursor = _smoothedCursor == null
        ? raw
        : Offset.lerp(_smoothedCursor!, raw, 0.42)!;
    return _smoothedCursor!;
  }

  bool _isPointing(HandPose hand) =>
      _isExtended(hand, 8, 6) &&
      _isBent(hand, 12, 10) &&
      _isBent(hand, 16, 14) &&
      _isBent(hand, 20, 18);

  bool _isTwoFingerPose(HandPose hand) =>
      _isExtended(hand, 8, 6) &&
      _isExtended(hand, 12, 10) &&
      _isBent(hand, 16, 14) &&
      _isBent(hand, 20, 18);

  bool _isExtended(HandPose hand, int tip, int pip) {
    final points = hand.landmarks;
    return _distance(points[0], points[tip]) >
        _distance(points[0], points[pip]) * 1.08;
  }

  bool _isBent(HandPose hand, int tip, int pip) {
    final points = hand.landmarks;
    return _distance(points[0], points[tip]) <=
        _distance(points[0], points[pip]) * 1.08;
  }

  Offset _palmCenter(HandPose hand) {
    final points = hand.landmarks;
    const indices = [0, 5, 9, 13, 17];
    return Offset(
      indices.fold<double>(0, (sum, index) => sum + points[index].dx) /
          indices.length,
      indices.fold<double>(0, (sum, index) => sum + points[index].dy) /
          indices.length,
    );
  }

  double _palmWidth(HandPose hand) =>
      _distance(hand.landmarks[5], hand.landmarks[17]);

  double _distance(Offset a, Offset b) => (a - b).distance;

  void _resetIndexGesture() {
    _filteredIndexFlex = null;
    _extendedAt = null;
    _baselineFlex = null;
    _indexGestureActive = false;
    _indexStartFlex = 0;
    _indexMaxFlexDelta = 0;
    _indexStartPalm = null;
    _indexStartCursor = null;
    _waitingForIndexNeutral = false;
    _indexNeutralAt = null;
  }

  void _resetControlGestures() {
    _pinchStartedAt = null;
    _waitingForPinchRelease = false;
    _pinchReleaseAt = null;
    _waitingForWaveNeutral = false;
    _waveNeutralAt = null;
    _resetWave();
  }

  void _resetGestureStates() {
    _resetControlGestures();
    _resetIndexGesture();
    _smoothedCursor = null;
  }

  void _resetRoles() {
    _pointerId = null;
    _controlId = null;
    _singleHandPointerId = null;
    _resetGestureStates();
  }

  void _resetAll() {
    _modeHandCount = null;
    _resetRoles();
  }
}
