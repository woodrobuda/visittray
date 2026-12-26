// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

enum SyncState { queued, syncing, synced, conflict, failed }

enum OutboxKind { message, checkIn, appointmentNote }

class OutboxItem {
  OutboxItem({
    required this.id,
    required this.kind,
    required this.payload,
    required this.createdAt,
    this.state = SyncState.queued,
    this.attempts = 0,
    this.lastError,
    this.baseChecksum,
    this.serverSnapshot,
    this.nextAttemptAt,
  });

  final String id;
  final OutboxKind kind;
  final Map<String, dynamic> payload;
  final String createdAt;
  SyncState state;
  int attempts;
  String? lastError;
  String? baseChecksum;
  Map<String, dynamic>? serverSnapshot;
  DateTime? nextAttemptAt;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'kind': kind.name,
        'payload': payload,
        'created_at': createdAt,
        'state': state.name,
        'attempts': attempts,
        'last_error': lastError,
        'base_checksum': baseChecksum,
        'server_snapshot': serverSnapshot,
        'next_attempt_at': nextAttemptAt?.toIso8601String(),
      };

  factory OutboxItem.fromJson(Map<String, dynamic> json) {
    return OutboxItem(
      id: json['id'] as String,
      kind: OutboxKind.values.byName(json['kind'] as String),
      payload: Map<String, dynamic>.from(json['payload'] as Map),
      createdAt: json['created_at'] as String,
      state: SyncState.values.byName(json['state'] as String),
      attempts: json['attempts'] as int? ?? 0,
      lastError: json['last_error'] as String?,
      baseChecksum: json['base_checksum'] as String?,
      serverSnapshot: json['server_snapshot'] == null
          ? null
          : Map<String, dynamic>.from(json['server_snapshot'] as Map),
      nextAttemptAt: json['next_attempt_at'] == null ? null : DateTime.parse(json['next_attempt_at'] as String),
    );
  }
}

Duration backoffForAttempt(int attempts) {
  final seconds = 1 << attempts.clamp(0, 6);
  return Duration(seconds: seconds > 60 ? 60 : seconds);
}
