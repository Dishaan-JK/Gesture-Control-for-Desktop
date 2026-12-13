import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'gesture_session.dart';

class GestureHomeScreen extends ConsumerStatefulWidget {
  const GestureHomeScreen({super.key});

  @override
  ConsumerState<GestureHomeScreen> createState() => _GestureHomeScreenState();
}

class _GestureHomeScreenState extends ConsumerState<GestureHomeScreen>
    with WidgetsBindingObserver {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(ref.read(gestureSessionProvider.notifier).refreshAccessibility());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(
        ref.read(gestureSessionProvider.notifier).refreshAccessibility(),
      );
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(gestureSessionProvider);
    final controller = ref.read(gestureSessionProvider.notifier);

    return Scaffold(
      appBar: AppBar(
        title: const Row(
          children: [
            Icon(Icons.gesture_rounded, size: 23, color: Color(0xFF80F2CF)),
            SizedBox(width: 10),
            Text(
              'GESTURE PHONE',
              style: TextStyle(
                letterSpacing: 1.3,
                fontSize: 14,
                fontWeight: FontWeight.w800,
              ),
            ),
          ],
        ),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 18),
            child: _LiveDot(isRunning: session.isRunning),
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 6, 18, 30),
          children: [
            const Text(
              'A lighter way to\nmove through your phone.',
              style: TextStyle(
                fontSize: 29,
                height: 1.12,
                fontWeight: FontWeight.w700,
                letterSpacing: -0.6,
              ),
            ),
            const SizedBox(height: 9),
            Text(
              'One hand works on its own. With two hands, point with one index finger and use the other hand for tap, scroll, Home, and Recent apps.',
              style: TextStyle(
                color: Colors.white.withValues(alpha: 0.68),
                height: 1.45,
              ),
            ),
            const SizedBox(height: 20),
            _TrackingCard(session: session, controller: controller),
            if (session.isRunning && session.preview != null) ...[
              const SizedBox(height: 12),
              _HandPreview(session: session),
            ],
            const SizedBox(height: 12),
            _SessionCard(session: session),
            if (!session.accessibilityEnabled) ...[
              const SizedBox(height: 12),
              _AccessibilityCard(
                onEnable: () async {
                  await controller.stop(
                    status: 'Enable Android control, then start the camera',
                  );
                  await controller.openAccessibilitySettings();
                },
              ),
            ],
            if (session.error != null) ...[
              const SizedBox(height: 12),
              _ErrorCard(message: session.error!),
            ],
            const SizedBox(height: 26),
            const _GestureGuide(),
            const SizedBox(height: 18),
            Text(
              'A persistent Android notification appears while the camera is active. Tracking stops when you stop it or close Gesture Phone from Recents.',
              style: TextStyle(
                color: Colors.white.withValues(alpha: 0.48),
                fontSize: 12,
                height: 1.5,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _HandPreview extends StatelessWidget {
  const _HandPreview({required this.session});
  final GestureSessionState session;

  @override
  Widget build(BuildContext context) {
    final image = session.preview!;
    final rotated = session.previewRotation % 180 != 0;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          AspectRatio(
            aspectRatio: rotated
                ? image.height / image.width
                : image.width / image.height,
            child: CustomPaint(painter: _HandPainter(session)),
          ),
          const Padding(
            padding: EdgeInsets.all(10),
            child: Text(
              'LIVE HAND LANDMARKS',
              style: TextStyle(fontSize: 11, letterSpacing: 1),
            ),
          ),
        ],
      ),
    );
  }
}

class _HandPainter extends CustomPainter {
  _HandPainter(this.session);
  final GestureSessionState session;
  static const edges = <(int, int)>[
    (0, 1),
    (1, 2),
    (2, 3),
    (3, 4),
    (0, 5),
    (5, 6),
    (6, 7),
    (7, 8),
    (5, 9),
    (9, 10),
    (10, 11),
    (11, 12),
    (9, 13),
    (13, 14),
    (14, 15),
    (15, 16),
    (13, 17),
    (0, 17),
    (17, 18),
    (18, 19),
    (19, 20),
  ];

  @override
  void paint(Canvas canvas, Size size) {
    final image = session.preview!;
    final quarterTurns = ((session.previewRotation ~/ 90) % 4 + 4) % 4;
    canvas.save();
    canvas.translate(size.width, 0);
    canvas.scale(-1, 1);
    canvas.translate(size.width / 2, size.height / 2);
    canvas.rotate(quarterTurns * math.pi / 2);
    final rotated = quarterTurns.isOdd;
    final width = rotated ? size.height : size.width;
    final height = rotated ? size.width : size.height;
    canvas.drawImageRect(
      image,
      Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble()),
      Rect.fromCenter(center: Offset.zero, width: width, height: height),
      Paint(),
    );
    canvas.restore();

    final line = Paint()
      ..color = const Color(0xFF80F2CF)
      ..strokeWidth = 2.5
      ..strokeCap = StrokeCap.round;
    final point = Paint()..color = Colors.white;
    for (final hand in session.hands) {
      Offset at(int index) => Offset(
        (1 - hand.landmarks[index].dx) * size.width,
        hand.landmarks[index].dy * size.height,
      );
      for (final (a, b) in edges) {
        canvas.drawLine(at(a), at(b), line);
      }
      for (var i = 0; i < 21; i++) {
        canvas.drawCircle(at(i), 3, point);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _HandPainter oldDelegate) => true;
}

class _LiveDot extends StatelessWidget {
  const _LiveDot({required this.isRunning});

  final bool isRunning;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Container(
        width: 7,
        height: 7,
        decoration: BoxDecoration(
          color: isRunning ? const Color(0xFF80F2CF) : Colors.white38,
          shape: BoxShape.circle,
        ),
      ),
      const SizedBox(width: 7),
      Text(
        isRunning ? 'LIVE' : 'IDLE',
        style: TextStyle(
          color: isRunning ? const Color(0xFF80F2CF) : Colors.white54,
          fontSize: 10,
          letterSpacing: 1,
          fontWeight: FontWeight.w800,
        ),
      ),
    ],
  );
}

class _TrackingCard extends StatelessWidget {
  const _TrackingCard({required this.session, required this.controller});

  final GestureSessionState session;
  final GestureSessionController controller;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            height: 112,
            child: DecoratedBox(
              decoration: const BoxDecoration(
                gradient: LinearGradient(
                  colors: [Color(0xFF111D29), Color(0xFF0D151E)],
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                ),
              ),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Row(
                  children: [
                    Container(
                      width: 46,
                      height: 46,
                      decoration: BoxDecoration(
                        color: const Color(0xFF80F2CF).withValues(alpha: 0.1),
                        borderRadius: BorderRadius.circular(14),
                      ),
                      child: Icon(
                        session.isRunning
                            ? Icons.camera_alt_rounded
                            : Icons.camera_alt_outlined,
                        color: const Color(0xFF80F2CF),
                      ),
                    ),
                    const SizedBox(width: 13),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Text(
                            session.isRunning
                                ? 'BACKGROUND TRACKING ON'
                                : 'TRACK ONE OR TWO HANDS',
                            style: const TextStyle(
                              fontSize: 11,
                              letterSpacing: 1,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            session.isRunning
                                ? session.handCount == 0
                                      ? 'Waiting for a hand'
                                      : session.handCount == 1
                                      ? '1 hand detected'
                                      : '${session.handCount} hands detected'
                                : 'Front camera · on-device tracking',
                            style: const TextStyle(
                              color: Colors.white70,
                              fontSize: 12,
                            ),
                          ),
                        ],
                      ),
                    ),
                    _LiveDot(isRunning: session.isRunning),
                  ],
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(14),
            child: FilledButton.icon(
              onPressed: session.isStarting
                  ? null
                  : () => session.isRunning
                        ? controller.stop()
                        : controller.start(),
              icon: session.isStarting
                  ? const SizedBox.square(
                      dimension: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Icon(
                      session.isRunning
                          ? Icons.stop_rounded
                          : Icons.play_arrow_rounded,
                    ),
              label: Text(
                session.isStarting
                    ? 'STARTING'
                    : session.isRunning
                    ? 'STOP TRACKING'
                    : 'START CAMERA',
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _SessionCard extends StatelessWidget {
  const _SessionCard({required this.session});

  final GestureSessionState session;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _Eyebrow('CURRENT STATUS'),
          const SizedBox(height: 8),
          Text(
            session.status,
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              const Icon(
                Icons.bolt_rounded,
                size: 17,
                color: Color(0xFF80F2CF),
              ),
              const SizedBox(width: 7),
              Expanded(
                child: Text(
                  'Last action  ·  ${session.lastAction}',
                  style: const TextStyle(color: Colors.white70, fontSize: 12),
                ),
              ),
            ],
          ),
        ],
      ),
    ),
  );
}

class _AccessibilityCard extends StatelessWidget {
  const _AccessibilityCard({required this.onEnable});

  final VoidCallback onEnable;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.accessibility_new_rounded, color: Color(0xFF80F2CF)),
              SizedBox(width: 9),
              Expanded(
                child: Text(
                  'Enable phone actions',
                  style: TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            'Android Accessibility lets Gesture Phone tap, scroll, open Home, and show Recent apps. It does not read screen contents.',
            style: TextStyle(
              color: Colors.white.withValues(alpha: 0.65),
              fontSize: 12,
              height: 1.45,
            ),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: onEnable,
            icon: const Icon(Icons.settings_outlined),
            label: const Text('OPEN ACCESSIBILITY SETTINGS'),
            style: OutlinedButton.styleFrom(
              minimumSize: const Size(double.infinity, 48),
            ),
          ),
        ],
      ),
    ),
  );
}

class _ErrorCard extends StatelessWidget {
  const _ErrorCard({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) => Card(
    color: const Color(0xFF301D24),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Text(
        message,
        style: const TextStyle(color: Color(0xFFFFB0B0), fontSize: 12),
      ),
    ),
  );
}

class _GestureGuide extends StatelessWidget {
  const _GestureGuide();

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Text(
        'GESTURES',
        style: TextStyle(
          fontSize: 11,
          letterSpacing: 1.4,
          fontWeight: FontWeight.w800,
          color: Color(0xFF80F2CF),
        ),
      ),
      const SizedBox(height: 12),
      const _GestureTile(
        icon: Icons.ads_click_rounded,
        title: 'Point with one index finger',
        pose:
            'Extend the index with the middle, ring, and little fingers curled. With two hands, keep this hand for pointing.',
        result: 'Moves the phone cursor.',
      ),
      const _GestureTile(
        icon: Icons.touch_app_rounded,
        title: 'Tap with a stationary bend',
        pose:
            'Bend and release the index on the other hand while keeping the pointing hand still.',
        result: 'A measured index flex becomes one tap.',
      ),
      const _GestureTile(
        icon: Icons.swap_vert_rounded,
        title: 'Scroll while bending',
        pose:
            'Bend the index on the other hand while moving that palm up or down.',
        result: 'Hand up scrolls the page down; hand down scrolls the page up.',
      ),
      const _GestureTile(
        icon: Icons.pinch_rounded,
        title: 'Pinch for Home',
        pose:
            'With one hand visible, pinch thumb and index together. With two, use the control hand.',
        result: 'Opens Android Home.',
      ),
      const _GestureTile(
        icon: Icons.flip_rounded,
        title: 'Wave two fingers for Recents',
        pose:
            'Raise index and middle, then wave clearly on one axis. With two hands, use the control hand.',
        result:
            'Opens Android Recent apps, where you can choose the previous apps.',
      ),
    ],
  );
}

class _GestureTile extends StatelessWidget {
  const _GestureTile({
    required this.icon,
    required this.title,
    required this.pose,
    required this.result,
  });

  final IconData icon;
  final String title;
  final String pose;
  final String result;

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(bottom: 9),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              color: const Color(0xFF80F2CF).withValues(alpha: 0.1),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(icon, size: 18, color: const Color(0xFF80F2CF)),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(
                    fontWeight: FontWeight.w700,
                    fontSize: 13,
                  ),
                ),
                const SizedBox(height: 5),
                Text(
                  pose,
                  style: const TextStyle(
                    color: Colors.white70,
                    fontSize: 11,
                    height: 1.4,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  result,
                  style: const TextStyle(
                    color: Color(0xFF80F2CF),
                    fontSize: 11,
                    height: 1.4,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );
}

class _Eyebrow extends StatelessWidget {
  const _Eyebrow(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: TextStyle(
      color: Colors.white.withValues(alpha: 0.48),
      fontSize: 9,
      letterSpacing: 1.2,
      fontWeight: FontWeight.w800,
    ),
  );
}
