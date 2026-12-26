// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'package:flutter/foundation.dart';

/// Build-time and runtime configuration for the Visittray patient app.
class AppConfig {
  const AppConfig({
    required this.apiBase,
    required this.aiBase,
    required this.tlsPins,
    required this.allowCleartext,
    required this.demoMode,
    required this.aiOptIn,
    required this.idleTimeout,
  });

  final Uri apiBase;
  final Uri? aiBase;
  final List<String> tlsPins;
  final bool allowCleartext;
  final bool demoMode;
  final bool aiOptIn;
  final Duration idleTimeout;

  static const String disclaimer =
      'Non-clinical / research use only — not a medical device. Synthetic data only; do not use with real PHI or patient data.';

  factory AppConfig.fromEnvironment() {
    const api = String.fromEnvironment('VISITTRAY_API_BASE', defaultValue: 'https://127.0.0.1:8082');
    const ai = String.fromEnvironment('VISITTRAY_AI_BASE', defaultValue: '');
    const pins = String.fromEnvironment('VISITTRAY_TLS_PINS', defaultValue: '');
    const demo = bool.fromEnvironment('VISITTRAY_DEMO', defaultValue: true);
    return AppConfig(
      apiBase: Uri.parse(api),
      aiBase: ai.isEmpty ? null : Uri.parse(ai),
      tlsPins: pins.split(',').map((String s) => s.trim()).where((String s) => s.isNotEmpty).toList(),
      allowCleartext: kDebugMode,
      demoMode: demo,
      aiOptIn: false,
      idleTimeout: const Duration(minutes: 5),
    );
  }

  AppConfig copyWith({
    Uri? apiBase,
    Uri? aiBase,
    List<String>? tlsPins,
    bool? allowCleartext,
    bool? demoMode,
    bool? aiOptIn,
    Duration? idleTimeout,
    bool clearAiBase = false,
  }) {
    return AppConfig(
      apiBase: apiBase ?? this.apiBase,
      aiBase: clearAiBase ? null : (aiBase ?? this.aiBase),
      tlsPins: tlsPins ?? this.tlsPins,
      allowCleartext: allowCleartext ?? this.allowCleartext,
      demoMode: demoMode ?? this.demoMode,
      aiOptIn: aiOptIn ?? this.aiOptIn,
      idleTimeout: idleTimeout ?? this.idleTimeout,
    );
  }
}
