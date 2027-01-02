// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Hardware-backed secret store. Production uses Keychain / Keystore.
abstract class SecureVault {
  Future<void> write(String key, String value);
  Future<String?> read(String key);
  Future<void> delete(String key);
  Future<void> deleteAll();
}

class MemoryVault implements SecureVault {
  final Map<String, String> _data = <String, String>{};

  @override
  Future<void> write(String key, String value) async => _data[key] = value;

  @override
  Future<String?> read(String key) async => _data[key];

  @override
  Future<void> delete(String key) async => _data.remove(key);

  @override
  Future<void> deleteAll() async => _data.clear();
}

class PlatformVault implements SecureVault {
  PlatformVault({FlutterSecureStorage? storage})
      : _storage = storage ??
            const FlutterSecureStorage(
              iOptions: IOSOptions(
                accessibility: KeychainAccessibility.first_unlock_this_device,
                synchronizable: false,
              ),
              aOptions: AndroidOptions(
                resetOnError: true,
                migrateOnAlgorithmChange: true,
                migrateWithBackup: false,
                keyCipherAlgorithm: KeyCipherAlgorithm.RSA_ECB_OAEPwithSHA_256andMGF1Padding,
                storageCipherAlgorithm: StorageCipherAlgorithm.AES_GCM_NoPadding,
              ),
            );

  final FlutterSecureStorage _storage;

  @override
  Future<void> write(String key, String value) => _storage.write(key: key, value: value);

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);

  @override
  Future<void> deleteAll() => _storage.deleteAll();
}

class VaultKeys {
  static const String token = 'visittray.auth.token';
  static const String refreshToken = 'visittray.auth.refresh';
  static const String dbKey = 'visittray.db.key';
  static const String pinSalt = 'visittray.lock.pin_salt';
  static const String pinHash = 'visittray.lock.pin_hash';
}

String randomKeyMaterial([int bytes = 32]) {
  final rnd = Random.secure();
  final data = Uint8List.fromList(List<int>.generate(bytes, (_) => rnd.nextInt(256)));
  return base64UrlEncode(data);
}

String hashPin(String pin, String salt) {
  return sha256.convert(utf8.encode('$salt:$pin')).toString();
}

Future<String> ensureDbKey(SecureVault vault) async {
  final existing = await vault.read(VaultKeys.dbKey);
  if (existing != null && existing.isNotEmpty) {
    return existing;
  }
  final created = randomKeyMaterial();
  await vault.write(VaultKeys.dbKey, created);
  return created;
}
