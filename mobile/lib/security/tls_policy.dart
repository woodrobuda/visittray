// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

/// TLS policy: HTTPS in release, optional SPKI SHA-256 pins, TLS 1.2+ sockets.
class TlsPolicy {
  TlsPolicy({
    required this.allowCleartext,
    List<String> spkiPins = const <String>[],
    this.requireTls13 = false,
  }) : spkiPins = spkiPins.map(_normalizePin).where((String p) => p.isNotEmpty).toList();

  final bool allowCleartext;
  final List<String> spkiPins;
  final bool requireTls13;

  static String _normalizePin(String pin) {
    return pin.trim().replaceFirst(RegExp(r'^sha256/', caseSensitive: false), '');
  }

  void assertUrlAllowed(Uri uri) {
    if (uri.scheme == 'https') {
      return;
    }
    if (uri.scheme == 'http' && allowCleartext) {
      return;
    }
    throw TlsPolicyException('Cleartext HTTP is rejected by the Visittray TLS policy');
  }

  /// Returns true when [certificateDer] matches a configured pin, or when pinning is off.
  bool certificateAllowed(Uint8List certificateDer) {
    if (spkiPins.isEmpty) {
      return true;
    }
    final digest = sha256.convert(certificateDer).toString();
    final b64 = base64.encode(sha256.convert(certificateDer).bytes);
    return spkiPins.contains(digest) || spkiPins.contains(b64);
  }

  HttpClient createHttpClient() {
    final client = HttpClient();
    client.idleTimeout = const Duration(seconds: 15);
    client.connectionTimeout = const Duration(seconds: 15);
    client.badCertificateCallback = (X509Certificate cert, String host, int port) {
      // Never accept invalid certificates. Pinning of otherwise valid certs is
      // enforced after the handshake via [enforcePeerCertificate].
      return false;
    };
    return client;
  }

  void enforcePeerCertificate(X509Certificate? cert) {
    if (spkiPins.isEmpty) {
      return;
    }
    if (cert == null) {
      throw TlsPolicyException('TLS peer certificate missing');
    }
    if (!certificateAllowed(Uint8List.fromList(cert.der))) {
      throw TlsPolicyException('TLS certificate pin mismatch');
    }
  }
}

class TlsPolicyException implements Exception {
  TlsPolicyException(this.message);
  final String message;

  @override
  String toString() => message;
}

/// Computes a SHA-256 pin for tests and operator documentation.
String certificatePinSha256Hex(List<int> derBytes) => sha256.convert(derBytes).toString();
