// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'package:material_ui/material_ui.dart';

class VisittrayTheme {
  static const Color ink = Color(0xFF102027);
  static const Color paper = Color(0xFFF7F4EE);
  static const Color card = Color(0xFFFFFFFF);
  static const Color primary = Color(0xFF0B4F6C);
  static const Color primaryDark = Color(0xFF08384C);
  static const Color accent = Color(0xFF1F7A4D);
  static const Color warning = Color(0xFF8A5A00);
  static const Color danger = Color(0xFF8B1E3F);
  static const Color muted = Color(0xFF3E5158);

  static ThemeData light() {
    final scheme = ColorScheme.fromSeed(
      seedColor: primary,
      brightness: Brightness.light,
      primary: primary,
      onPrimary: Colors.white,
      surface: paper,
      onSurface: ink,
      error: danger,
    );
    return ThemeData(
      useMaterial3: true,
      fontFamily: 'Roboto',
      colorScheme: scheme,
      scaffoldBackgroundColor: paper,
      appBarTheme: const AppBarTheme(
        backgroundColor: primaryDark,
        foregroundColor: Colors.white,
        elevation: 0,
      ),
      textTheme: const TextTheme(
        bodyLarge: TextStyle(fontSize: 16, height: 1.4, color: ink),
        bodyMedium: TextStyle(fontSize: 15, height: 1.4, color: ink),
        titleLarge: TextStyle(fontSize: 22, fontWeight: FontWeight.w600, color: ink),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(48, 48),
          backgroundColor: primary,
          foregroundColor: Colors.white,
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
      ),
      inputDecorationTheme: const InputDecorationTheme(
        border: OutlineInputBorder(),
        filled: true,
        fillColor: card,
      ),
    );
  }
}
