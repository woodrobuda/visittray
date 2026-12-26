// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'secure_vault.dart';

enum UnlockMethod { pin, biometric }

/// PIN / biometric lock with configurable idle timeout and background lock.
class AppLockController {
  AppLockController({
    required this.vault,
    this.idleTimeout = const Duration(minutes: 5),
    DateTime Function()? clock,
  }) : _clock = clock ?? DateTime.now;

  final SecureVault vault;
  Duration idleTimeout;
  final DateTime Function() _clock;

  bool locked = true;
  bool pinConfigured = false;
  DateTime lastActivity = DateTime.fromMillisecondsSinceEpoch(0, isUtc: true);

  Future<void> load() async {
    pinConfigured = (await vault.read(VaultKeys.pinHash)) != null;
    locked = pinConfigured;
    touch();
  }

  Future<void> setPin(String pin) async {
    final salt = randomKeyMaterial(16);
    await vault.write(VaultKeys.pinSalt, salt);
    await vault.write(VaultKeys.pinHash, hashPin(pin, salt));
    pinConfigured = true;
    locked = false;
    touch();
  }

  Future<bool> unlockWithPin(String pin) async {
    final salt = await vault.read(VaultKeys.pinSalt);
    final expected = await vault.read(VaultKeys.pinHash);
    if (salt == null || expected == null) {
      return false;
    }
    final ok = hashPin(pin, salt) == expected;
    if (ok) {
      locked = false;
      touch();
    }
    return ok;
  }

  void unlockWithBiometricSuccess() {
    locked = false;
    touch();
  }

  void lock() {
    if (pinConfigured) {
      locked = true;
    }
  }

  void onBackgrounded() => lock();

  void touch() {
    lastActivity = _clock().toUtc();
  }

  bool get idleExpired {
    if (!pinConfigured) {
      return false;
    }
    return _clock().toUtc().difference(lastActivity) >= idleTimeout;
  }

  void evaluateIdle() {
    if (idleExpired) {
      lock();
    }
  }
}
