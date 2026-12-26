// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

class ValidationException implements Exception {
  ValidationException(this.message);
  final String message;

  @override
  String toString() => message;
}

/// Strict client-side validation aligned with visittray `parse_text` / `parse_int`.
class InputValidation {
  static final RegExp _control = RegExp(r'[\x00-\x08\x0B\x0C\x0E-\x1F]');
  static final RegExp _actor = RegExp(r'^[A-Za-z0-9._@-]{1,64}$');
  static final RegExp _isoDate = RegExp(r'^\d{4}-\d{2}-\d{2}$');

  static String text(
    Object? value,
    String field, {
    int maxLength = 2000,
    bool required = false,
  }) {
    if (value == null) {
      if (required) {
        throw ValidationException('$field is required');
      }
      return '';
    }
    if (value is bool || value is Map || value is List) {
      throw ValidationException('$field must be text');
    }
    final text = value.toString().trim();
    if (required && text.isEmpty) {
      throw ValidationException('$field is required');
    }
    if (text.length > maxLength) {
      throw ValidationException('$field exceeds $maxLength characters');
    }
    if (_control.hasMatch(text)) {
      throw ValidationException('$field contains control characters');
    }
    return text;
  }

  static int integer(Object? value, String field, {int? minimum, int? maximum}) {
    if (value is bool || value == null) {
      throw ValidationException('$field must be an integer');
    }
    final parsed = value is int ? value : int.tryParse(value.toString().trim());
    if (parsed == null) {
      throw ValidationException('$field must be an integer');
    }
    if (minimum != null && parsed < minimum) {
      throw ValidationException('$field must be >= $minimum');
    }
    if (maximum != null && parsed > maximum) {
      throw ValidationException('$field must be <= $maximum');
    }
    return parsed;
  }

  static String token(Object? value) {
    final text = InputValidation.text(value, 'token', maxLength: 256, required: true);
    if (text.contains(' ') || text.toLowerCase().startsWith('bearer')) {
      throw ValidationException('token must be the raw bearer secret');
    }
    return text;
  }

  static String actor(Object? value) {
    final text = InputValidation.text(value, 'actor', maxLength: 64, required: true);
    if (!_actor.hasMatch(text)) {
      throw ValidationException('actor must be 1-64 characters of A-Z a-z 0-9 . _ @ -');
    }
    return text;
  }

  static Uri serverUrl(Object? value, {required bool allowCleartext}) {
    final raw = text(value, 'server_url', maxLength: 300, required: true);
    final uri = Uri.tryParse(raw);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) {
      throw ValidationException('server_url must be an absolute URL');
    }
    if (uri.scheme == 'https') {
      return uri;
    }
    if (uri.scheme == 'http' && allowCleartext && _isLoopback(uri.host)) {
      return uri;
    }
    throw ValidationException('server_url must use HTTPS (cleartext is limited to loopback debug)');
  }

  static String isoDateTime(Object? value, String field) {
    final raw = text(value, field, maxLength: 64, required: true);
    try {
      return DateTime.parse(raw.replaceAll('Z', '+00:00')).toUtc().toIso8601String();
    } on FormatException {
      throw ValidationException('$field must be an ISO-8601 date-time');
    }
  }

  static String? isoDate(Object? value, String field) {
    if (value == null || value.toString().trim().isEmpty) {
      return null;
    }
    final raw = text(value, field, maxLength: 10, required: true);
    if (!_isoDate.hasMatch(raw)) {
      throw ValidationException('$field must be YYYY-MM-DD');
    }
    return raw;
  }

  static String pin(Object? value) {
    final raw = text(value, 'pin', maxLength: 12, required: true);
    if (!RegExp(r'^\d{4,12}$').hasMatch(raw)) {
      throw ValidationException('PIN must be 4 to 12 digits');
    }
    return raw;
  }

  static bool _isLoopback(String host) {
    return host == '127.0.0.1' || host == 'localhost' || host == '::1' || host == '10.0.2.2';
  }
}
