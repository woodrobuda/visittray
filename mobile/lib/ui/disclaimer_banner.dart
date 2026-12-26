// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import '../config/app_config.dart';
import '../theme/visittray_theme.dart';

class DisclaimerBanner extends StatelessWidget {
  const DisclaimerBanner({super.key});

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: AppConfig.disclaimer,
      child: Container(
        width: double.infinity,
        color: const Color(0xFFFFF4CE),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
        child: const Text(
          AppConfig.disclaimer,
          style: TextStyle(color: VisittrayTheme.ink, fontWeight: FontWeight.w600),
        ),
      ),
    );
  }
}
