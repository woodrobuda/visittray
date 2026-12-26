// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'package:material_ui/material_ui.dart';

import 'app.dart';
import 'config/app_config.dart';
import 'data/local_store.dart';
import 'data/sqlcipher_store.dart';
import 'security/app_lock.dart';
import 'security/redacting_logger.dart';
import 'security/secure_vault.dart';
import 'state/app_controller.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final logger = RedactingLogger();
  final vault = PlatformVault();
  LocalStore store;
  try {
    final key = await ensureDbKey(vault);
    store = SqlCipherLocalStore(passphrase: key);
  } catch (_) {
    logger.warn('sqlcipher_unavailable_using_memory');
    store = MemoryLocalStore();
  }
  final lock = AppLockController(vault: vault);
  final controller = AppController(
    config: AppConfig.fromEnvironment(),
    vault: vault,
    store: store,
    logger: logger,
    lock: lock,
  );
  runApp(VisittrayApp(controller: controller));
}
