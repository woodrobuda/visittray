// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Device/emulator integration coverage. Linux CI runs the equivalent widget flows.

import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:visittray/app.dart';
import 'package:visittray/config/app_config.dart';
import 'package:visittray/data/local_store.dart';
import 'package:visittray/security/app_lock.dart';
import 'package:visittray/security/redacting_logger.dart';
import 'package:visittray/security/secure_vault.dart';
import 'package:visittray/state/app_controller.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('patient can open the synthetic tray', (WidgetTester tester) async {
    final vault = MemoryVault();
    final controller = AppController(
      config: AppConfig(
        apiBase: Uri.parse('https://127.0.0.1:8082'),
        aiBase: null,
        tlsPins: <String>[],
        allowCleartext: true,
        demoMode: true,
        aiOptIn: false,
        idleTimeout: Duration(minutes: 5),
      ),
      vault: vault,
      store: MemoryLocalStore(),
      logger: RedactingLogger(),
      lock: AppLockController(vault: vault),
      assetLoader: (String path) async =>
          '{"patient":{"person_id":1,"role":"patient","first_name":"Sample","last_name":"Patient"},"provider":{"person_id":2},"appointments":[],"documents":[]}',
    );
    await tester.pumpWidget(VisittrayApp(controller: controller));
    await tester.pumpAndSettle();
    expect(find.textContaining('research use only'), findsWidgets);
  });
}
