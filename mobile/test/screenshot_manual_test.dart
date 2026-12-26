// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Renders real Visittray Flutter screens to mobile/docs/screenshots/.
// Reproduce: cd mobile && flutter test test/screenshot_manual_test.dart

import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:visittray/app.dart';
import 'package:visittray/config/app_config.dart';
import 'package:visittray/data/local_store.dart';
import 'package:visittray/data/outbox.dart';
import 'package:visittray/security/app_lock.dart';
import 'package:visittray/security/redacting_logger.dart';
import 'package:visittray/security/secure_vault.dart';
import 'package:visittray/state/app_controller.dart';
import 'package:visittray/theme/visittray_theme.dart';

const Size _phone = Size(390, 844);
const double _dpr = 3.0;
final GlobalKey _boundaryKey = GlobalKey();

String _materialFontsDir() {
  final local = Directory('fonts');
  if (File('fonts/Roboto-Regular.ttf').existsSync()) {
    return local.path;
  }
  final env = Platform.environment['FLUTTER_ROOT'];
  if (env != null && File('$env/bin/cache/artifacts/material_fonts/Roboto-Regular.ttf').existsSync()) {
    return '$env/bin/cache/artifacts/material_fonts';
  }
  throw StateError('Unable to locate Roboto TTF for screenshot rendering');
}

Future<void> loadReadableFonts() async {
  final robotoDir = _materialFontsDir();
  final roboto = FontLoader('Roboto');
  for (final name in <String>['Roboto-Regular.ttf', 'Roboto-Medium.ttf', 'Roboto-Bold.ttf']) {
    final bytes = await File('$robotoDir/$name').readAsBytes();
    roboto.addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
  }
  await roboto.load();
  final sdkFonts = Platform.environment['FLUTTER_ROOT'];
  final iconPath = sdkFonts == null
      ? null
      : '$sdkFonts/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf';
  if (iconPath != null && File(iconPath).existsSync()) {
    final bytes = await File(iconPath).readAsBytes();
    final icons = FontLoader('MaterialIcons')..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
    await icons.load();
  }
}

ThemeData screenshotTheme() {
  return VisittrayTheme.light().copyWith(
    textTheme: VisittrayTheme.light().textTheme.apply(fontFamily: 'Roboto'),
    primaryTextTheme: VisittrayTheme.light().primaryTextTheme.apply(fontFamily: 'Roboto'),
  );
}

AppController demoController({bool demoMode = true}) {
  final vault = MemoryVault();
  return AppController(
    config: AppConfig(
      apiBase: Uri.parse('https://clinic.example'),
      aiBase: Uri.parse('https://clinic.example:8765'),
      tlsPins: const <String>['0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef'],
      allowCleartext: true,
      demoMode: demoMode,
      aiOptIn: false,
      idleTimeout: const Duration(minutes: 5),
    ),
    vault: vault,
    store: MemoryLocalStore(),
    logger: RedactingLogger(),
    lock: AppLockController(vault: vault),
  );
}

Future<void> pumpApp(WidgetTester tester, AppController controller) async {
  tester.view.physicalSize = Size(_phone.width * _dpr, _phone.height * _dpr);
  tester.view.devicePixelRatio = _dpr;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(const SizedBox.shrink());
  await tester.pump();
  await tester.pumpWidget(
    RepaintBoundary(
      key: _boundaryKey,
      child: VisittrayApp(key: ObjectKey(controller), controller: controller),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 400));
}

Future<void> saveShot(WidgetTester tester, String name) async {
  await tester.runAsync(() async {
    final boundary = _boundaryKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
    final image = await boundary.toImage(pixelRatio: _dpr);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    final dir = Directory('docs/screenshots');
    dir.createSync(recursive: true);
    File('docs/screenshots/$name').writeAsBytesSync(bytes!.buffer.asUint8List());
  });
}

Future<void> unlockDemo(WidgetTester tester) async {
  expect(find.text('Set app lock'), findsOneWidget);
  await tester.enterText(find.byType(TextField).first, '2468');
  await tester.tap(find.text('Save PIN'));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(loadReadableFonts);

  testWidgets('capture illustrated mobile manual screenshots', (WidgetTester tester) async {
    final setup = demoController(demoMode: false);
    await pumpApp(tester, setup);
    expect(find.text('Server setup'), findsOneWidget);
    await saveShot(tester, '01_server_setup.png');

    setup.completeServerSetup(
      serverUrl: 'https://clinic.example',
      tlsPins: '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Patient sign-in'), findsOneWidget);
    await saveShot(tester, '02_sign_in.png');

    final demo = demoController();
    await pumpApp(tester, demo);
    await unlockDemo(tester);
    demo.lockNow();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Visittray locked'), findsOneWidget);
    await saveShot(tester, '03_pin_lock.png');

    await tester.enterText(find.byType(TextField).first, '2468');
    await tester.tap(find.text('Unlock'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Upcoming visits'), findsOneWidget);
    expect(find.text('Past visits'), findsOneWidget);
    await tester.drag(find.text('Upcoming visits'), const Offset(0, -220));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await saveShot(tester, '04_visits_list.png');

    await tester.tap(find.text('View visit').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Visit detail'), findsOneWidget);
    await saveShot(tester, '05_visit_detail.png');

    await tester.tap(find.byTooltip('Back to visits'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('Messages'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Messages'), findsWidgets);
    await saveShot(tester, '06_messages_list.png');

    await tester.tap(find.textContaining('Clinic reminder'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Conversation'), findsOneWidget);
    await saveShot(tester, '07_conversation.png');

    await tester.tap(find.byTooltip('Back to messages'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('New message'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.enterText(find.byType(TextField).first, 'I can attend the 28 December visit.');
    demo.outbox.add(
      OutboxItem(
        id: 'vt-shot-queued',
        kind: OutboxKind.message,
        createdAt: '2026-12-26T12:00:00Z',
        payload: <String, dynamic>{'text': 'I can attend the 28 December visit.'},
        state: SyncState.queued,
      ),
    );
    demo.touch();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('Sync state:'), findsOneWidget);
    await saveShot(tester, '08_message_composer.png');

    demo.closeConversation();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('Visits'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('Check in').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Patient check-in'), findsOneWidget);
    await saveShot(tester, '09_check_in.png');

    demo.closeVisitDetail();
    demo.outbox
      ..clear()
      ..add(
        OutboxItem(
          id: 'vt-shot-conflict',
          kind: OutboxKind.checkIn,
          createdAt: '2026-12-26T12:05:00Z',
          payload: <String, dynamic>{'text': 'Ready for visit'},
          state: SyncState.conflict,
        )..lastError = 'Clinic records changed while this check-in was offline',
      )
      ..add(
        OutboxItem(
          id: 'vt-shot-queued-2',
          kind: OutboxKind.message,
          createdAt: '2026-12-26T12:06:00Z',
          payload: <String, dynamic>{'text': 'Queued synthetic message'},
          state: SyncState.queued,
        ),
      );
    demo.touch();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('Tasks'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Keep mine'), findsOneWidget);
    await saveShot(tester, '10_outbox_conflict.png');

    await tester.tap(find.text('Settings'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Settings and security'), findsOneWidget);
    await tester.drag(find.text('Settings and security'), const Offset(0, -180));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await saveShot(tester, '11_security_settings.png');

    demo.config = demo.config.copyWith(aiOptIn: true);
    demo.aiBackendAvailable = true;
    demo.aiSummary =
        'Advisory only: two synthetic visits are on the tray. Confirm arrival notes with the clinic. Nothing was changed.';
    demo.openAiScreen();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Advisory summary'), findsOneWidget);
    await saveShot(tester, '12_ai_advisory.png');

    demo.aiBackendAvailable = false;
    demo.config = demo.config.copyWith(aiOptIn: false);
    demo.touch();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('AI assistance is off'), findsOneWidget);
    await saveShot(tester, '13_ai_disabled.png');
  });
}
