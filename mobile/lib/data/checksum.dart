// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';

import 'package:crypto/crypto.dart';

/// Canonical SHA-256 checksum used as a client-side resource version.
String resourceChecksum(Object? value) {
  final canonical = json.encode(_canonicalize(value));
  return sha256.convert(utf8.encode(canonical)).toString();
}

Object? _canonicalize(Object? value) {
  if (value is Map) {
    final keys = value.keys.map((dynamic k) => k.toString()).toList()..sort();
    return <String, Object?>{
      for (final String key in keys) key: _canonicalize(value[key]),
    };
  }
  if (value is List) {
    return value.map(_canonicalize).toList();
  }
  return value;
}

String clientRequestId() {
  final now = DateTime.now().toUtc().microsecondsSinceEpoch;
  final rand = now.hashCode.toRadixString(16);
  return 'vt-$now-$rand';
}

String stampSummary(String summary, String requestId) {
  final marker = '[vt:$requestId]';
  if (summary.contains(marker)) {
    return summary;
  }
  final combined = summary.isEmpty ? marker : '$summary $marker';
  return combined.length <= 2000 ? combined : combined.substring(0, 2000);
}

String? extractRequestId(String summary) {
  final match = RegExp(r'\[vt:([^\]]+)\]').firstMatch(summary);
  return match?.group(1);
}
