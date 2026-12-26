// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

/// Client logger that never emits tokens, patient fields, or message bodies.
class RedactingLogger {
  RedactingLogger({this.sink});

  final void Function(String line)? sink;
  final List<String> history = <String>[];

  static const Set<String> sensitiveKeys = <String>{
    'authorization',
    'token',
    'access_token',
    'bearer',
    'password',
    'pin',
    'secret',
    'api_key',
    'ssn',
    'medical_record_number',
    'mrn',
    'first_name',
    'last_name',
    'middle_name',
    'maiden_name',
    'birth_date',
    'phone',
    'street',
    'text',
    'summary',
    'remarks',
    'body',
    'message',
    'patient_name',
    'patient_mrn',
  };

  static final RegExp _bearer = RegExp(r'Bearer\s+\S+', caseSensitive: false);
  static final RegExp _tokenLike = RegExp(r'\b[A-Za-z0-9_\-]{24,}\b');

  void info(String event, [Map<String, Object?> fields = const <String, Object?>{}]) {
    _emit('INFO', event, fields);
  }

  void warn(String event, [Map<String, Object?> fields = const <String, Object?>{}]) {
    _emit('WARN', event, fields);
  }

  void error(String event, [Map<String, Object?> fields = const <String, Object?>{}]) {
    _emit('ERROR', event, fields);
  }

  String redact(String input) {
    var out = input.replaceAll(_bearer, 'Bearer [REDACTED]');
    out = out.replaceAll(_tokenLike, '[REDACTED]');
    return out;
  }

  Map<String, Object?> redactFields(Map<String, Object?> fields) {
    final clean = <String, Object?>{};
    fields.forEach((String key, Object? value) {
      if (sensitiveKeys.contains(key.toLowerCase())) {
        clean[key] = '[REDACTED]';
      } else if (value is String) {
        clean[key] = redact(value);
      } else if (value is Map<String, Object?>) {
        clean[key] = redactFields(value);
      } else {
        clean[key] = value;
      }
    });
    return clean;
  }

  void _emit(String level, String event, Map<String, Object?> fields) {
    final safeEvent = redact(event);
    final safeFields = redactFields(fields);
    final line = safeFields.isEmpty ? '$level $safeEvent' : '$level $safeEvent $safeFields';
    history.add(line);
    sink?.call(line);
  }
}
