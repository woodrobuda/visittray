// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visittray/app.dart';
import 'package:visittray/config/app_config.dart';
import 'package:visittray/data/local_store.dart';
import 'package:visittray/security/app_lock.dart';
import 'package:visittray/security/redacting_logger.dart';
import 'package:visittray/security/secure_vault.dart';
import 'package:visittray/state/app_controller.dart';

AppController _controller() {
  final vault = MemoryVault();
  return AppController(
    config: AppConfig(
      apiBase: Uri.parse('https://127.0.0.1:8082'),
      aiBase: null,
      tlsPins: const <String>[],
      allowCleartext: true,
      demoMode: true,
      aiOptIn: false,
      idleTimeout: const Duration(minutes: 5),
    ),
    vault: vault,
    store: MemoryLocalStore(),
    logger: RedactingLogger(),
    lock: AppLockController(vault: vault),
    assetLoader: (String path) async => '''
{
  "patient": {"person_id": 1, "role": "patient", "first_name": "Sample", "last_name": "Patient"},
  "provider": {"person_id": 2, "role": "provider", "first_name": "Sample", "last_name": "Provider"},
  "appointments": [
    {"appointment_id": "APT-DEMO-001", "patient_id": 1, "provider_id": 2, "starts_at": "2026-12-28T09:00:00+00:00", "remarks": "Arrive early", "created_at": "2026-12-20T12:00:00+00:00"}
  ],
  "documents": [
    {"document_id": 1, "patient_id": 1, "provider_id": 2, "created_at": "2026-12-21T10:00:00+00:00", "document_type": "patient-message", "summary": "Clinic reminder", "text": "Please confirm", "request": null}
  ]
}
''',
  );
}

void main() {
  testWidgets('demo visit tray, check-in, messaging, and PIN lock', (WidgetTester tester) async {
    final controller = _controller();
    await tester.pumpWidget(VisittrayApp(controller: controller));
    await tester.pumpAndSettle();

    expect(find.textContaining('Synthetic data only'), findsWidgets);
    expect(find.text('Set app lock'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '1357');
    await tester.tap(find.text('Save PIN'));
    await tester.pumpAndSettle();

    expect(find.text('Upcoming visits'), findsOneWidget);
    expect(find.text('APT-DEMO-001'), findsOneWidget);
    expect(find.text('Arrive early'), findsOneWidget);

    await tester.tap(find.text('Check in').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('I confirm this synthetic check-in'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Submit check-in'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Messages'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Please confirm'), findsOneWidget);
    await tester.tap(find.text('New message'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, 'I will attend');
    await tester.tap(find.text('Send'));
    await tester.pumpAndSettle();
    expect(find.textContaining('I will attend'), findsOneWidget);

    await tester.tap(find.text('Tasks'));
    await tester.pumpAndSettle();
    expect(find.text('Tasks and check-in'), findsOneWidget);

    await tester.tap(find.text('Settings'));
    await tester.pumpAndSettle();
    expect(find.text('Enable optional read-only AI helper'), findsOneWidget);
    await tester.drag(find.text('Settings and security'), const Offset(0, -400));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Lock now'));
    await tester.pumpAndSettle();
    expect(find.text('Visittray locked'), findsOneWidget);
  });

  testWidgets('AI helper stays hidden until opted in', (WidgetTester tester) async {
    final controller = _controller();
    await tester.pumpWidget(VisittrayApp(controller: controller));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, '1357');
    await tester.tap(find.text('Save PIN'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Settings'));
    await tester.pumpAndSettle();
    expect(find.text('Request advisory visit summary'), findsNothing);
  });
}
