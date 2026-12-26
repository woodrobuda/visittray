// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:visittray/security/app_lock.dart';
import 'package:visittray/security/input_validation.dart';
import 'package:visittray/security/redacting_logger.dart';
import 'package:visittray/security/secure_vault.dart';
import 'package:visittray/security/tls_policy.dart';

void main() {
  test('redacting logger never prints tokens or patient fields', () {
    final log = RedactingLogger();
    log.info('auth', <String, Object?>{
      'token': 'super-secret-token-value-123456',
      'first_name': 'Sample',
      'path': '/people/1',
      'authorization': 'Bearer abcdefghijklmnopqrstuvwxyz012345',
    });
    final joined = log.history.join('\n');
    expect(joined.contains('super-secret-token-value-123456'), isFalse);
    expect(joined.contains('Sample'), isFalse);
    expect(joined.contains('Bearer abcdefghijklmnopqrstuvwxyz012345'), isFalse);
    expect(joined.contains('[REDACTED]'), isTrue);
    expect(joined.contains('/people/1'), isTrue);
  });

  test('input validation rejects control characters and cleartext remote URLs', () {
    expect(() => InputValidation.text('bad\u0001', 'message'), throwsA(isA<ValidationException>()));
    expect(
      () => InputValidation.serverUrl('http://clinic.example', allowCleartext: false),
      throwsA(isA<ValidationException>()),
    );
    expect(
      InputValidation.serverUrl('http://127.0.0.1:8082', allowCleartext: true).host,
      '127.0.0.1',
    );
    expect(InputValidation.pin('1234'), '1234');
    expect(() => InputValidation.pin('12'), throwsA(isA<ValidationException>()));
  });

  test('TLS policy rejects cleartext and mismatched pins', () {
    final policy = TlsPolicy(allowCleartext: false, spkiPins: <String>['abc']);
    expect(() => policy.assertUrlAllowed(Uri.parse('http://example.com')), throwsA(isA<TlsPolicyException>()));
    policy.assertUrlAllowed(Uri.parse('https://example.com'));
    expect(policy.certificateAllowed(Uint8List.fromList(utf8.encode('cert'))), isFalse);

    final der = Uint8List.fromList(utf8.encode('visittray-cert'));
    final pin = certificatePinSha256Hex(der);
    final pinned = TlsPolicy(allowCleartext: false, spkiPins: <String>[pin]);
    expect(pinned.certificateAllowed(der), isTrue);
  });

  test('app lock hashes PIN, locks on background, and expires idle sessions', () async {
    var now = DateTime.utc(2026, 12, 26, 12);
    final vault = MemoryVault();
    final lock = AppLockController(
      vault: vault,
      idleTimeout: const Duration(minutes: 5),
      clock: () => now,
    );
    await lock.load();
    await lock.setPin('2468');
    expect(await vault.read(VaultKeys.pinHash), isNot(contains('2468')));
    expect(lock.locked, isFalse);
    lock.onBackgrounded();
    expect(lock.locked, isTrue);
    expect(await lock.unlockWithPin('0000'), isFalse);
    expect(await lock.unlockWithPin('2468'), isTrue);
    now = now.add(const Duration(minutes: 6));
    lock.evaluateIdle();
    expect(lock.locked, isTrue);
  });
}
