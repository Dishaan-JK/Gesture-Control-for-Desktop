import 'package:flutter/material.dart';

import 'home_screen.dart';

class GesturePhoneApp extends StatelessWidget {
  const GesturePhoneApp({super.key});

  @override
  Widget build(BuildContext context) {
    const background = Color(0xFF0A1018);
    const panel = Color(0xFF121C28);
    const accent = Color(0xFF80F2CF);

    return MaterialApp(
      title: 'Gesture Phone',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        brightness: Brightness.dark,
        scaffoldBackgroundColor: background,
        colorScheme: const ColorScheme.dark(
          primary: accent,
          secondary: Color(0xFF73B7FF),
          surface: panel,
          error: Color(0xFFFF8585),
        ),
        cardTheme: const CardThemeData(
          color: panel,
          margin: EdgeInsets.zero,
          elevation: 0,
        ),
        appBarTheme: const AppBarTheme(
          backgroundColor: background,
          surfaceTintColor: Colors.transparent,
          elevation: 0,
          centerTitle: false,
        ),
        filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(
            backgroundColor: accent,
            foregroundColor: background,
            minimumSize: const Size(0, 52),
            textStyle: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
        useMaterial3: true,
      ),
      home: const GestureHomeScreen(),
    );
  }
}
