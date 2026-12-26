// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import '../api/models.dart';
import '../api/visittray_client.dart';
import '../security/redacting_logger.dart';
import 'checksum.dart';
import 'local_store.dart';
import 'outbox.dart';

/// Durable outbox processor with idempotent retries and visible conflicts.
class SyncEngine {
  SyncEngine({
    required this.store,
    required this.logger,
    this.client,
    DateTime Function()? clock,
  }) : _clock = clock ?? DateTime.now;

  final LocalStore store;
  final RedactingLogger logger;
  VisittrayClient? client;
  final DateTime Function() _clock;

  Future<List<OutboxItem>> syncPending() async {
    final items = await store.readOutbox();
    for (final item in items) {
      if (item.state == SyncState.synced || item.state == SyncState.conflict) {
        continue;
      }
      if (item.nextAttemptAt != null && item.nextAttemptAt!.isAfter(_clock().toUtc())) {
        continue;
      }
      await _syncOne(item);
    }
    return store.readOutbox();
  }

  Future<void> resolveConflict(OutboxItem item, {required bool keepLocal}) async {
    if (keepLocal) {
      item.state = SyncState.queued;
      item.lastError = null;
      item.baseChecksum = item.serverSnapshot == null ? item.baseChecksum : resourceChecksum(item.serverSnapshot);
      await store.upsertOutbox(item);
      await _syncOne(item);
      return;
    }
    item.state = SyncState.synced;
    item.lastError = 'Kept the clinic copy';
    await store.upsertOutbox(item);
  }

  Future<void> _syncOne(OutboxItem item) async {
    item.state = SyncState.syncing;
    await store.upsertOutbox(item);
    try {
      if (client == null) {
        throw ApiException(0, 'Network unavailable');
      }
      switch (item.kind) {
        case OutboxKind.message:
        case OutboxKind.checkIn:
          await _syncDocument(item);
        case OutboxKind.appointmentNote:
          await _syncAppointment(item);
      }
    } on ApiException catch (err) {
      await _handleError(item, err);
    } catch (_) {
      await _handleError(item, ApiException(0, 'Network unavailable'));
    }
  }

  Future<void> _syncDocument(OutboxItem item) async {
    final docs = await client!.listDocuments(patientId: item.payload['patient_id'] as int);
    final existing = docs.where((ClinicalDocument d) => extractRequestId(d.summary) == item.id).toList();
    if (existing.isNotEmpty) {
      item.state = SyncState.synced;
      item.lastError = null;
      await store.upsertOutbox(item);
      logger.info('outbox_deduped', <String, Object?>{'kind': item.kind.name});
      return;
    }
    if (item.baseChecksum != null) {
      final current = resourceChecksum(docs.map((ClinicalDocument d) => d.toJson()).toList());
      if (current != item.baseChecksum && item.kind == OutboxKind.checkIn) {
        item.state = SyncState.conflict;
        item.serverSnapshot = <String, dynamic>{'documents': docs.map((ClinicalDocument d) => d.toJson()).toList()};
        item.lastError = 'Clinic records changed while this check-in was offline';
        await store.upsertOutbox(item);
        return;
      }
    }
    final created = await client!.createDocument(item.payload, idempotencyKey: item.id);
    final cached = await store.readDocuments();
    cached.removeWhere((ClinicalDocument d) => d.documentId == created.documentId);
    cached.insert(0, created);
    await store.saveDocuments(cached);
    item.state = SyncState.synced;
    item.lastError = null;
    await store.upsertOutbox(item);
    logger.info('outbox_synced', <String, Object?>{'kind': item.kind.name});
  }

  Future<void> _syncAppointment(OutboxItem item) async {
    try {
      await client!.createAppointment(item.payload, idempotencyKey: item.id);
      item.state = SyncState.synced;
      item.lastError = null;
      await store.upsertOutbox(item);
    } on ApiException catch (err) {
      if (err.conflict) {
        final remote = await client!.listAppointments(patientId: item.payload['patient_id'] as int);
        final match = remote.where((Appointment a) => a.appointmentId == item.payload['appointment_id']).toList();
        if (match.isNotEmpty) {
          item.state = SyncState.synced;
          item.lastError = null;
          await store.upsertOutbox(item);
          return;
        }
        item.state = SyncState.conflict;
        item.lastError = 'Appointment identifier already exists with different data';
        item.serverSnapshot = <String, dynamic>{
          'appointments': remote.map((Appointment a) => a.toJson()).toList(),
        };
        await store.upsertOutbox(item);
        return;
      }
      rethrow;
    }
  }

  Future<void> _handleError(OutboxItem item, ApiException err) async {
    if (err.unauthorized) {
      item.state = SyncState.failed;
      item.lastError = 'Sign in again to finish sending';
      await store.upsertOutbox(item);
      logger.warn('outbox_unauthorized');
      return;
    }
    if (err.conflict) {
      item.state = SyncState.conflict;
      item.lastError = 'The clinic already has a conflicting record';
      await store.upsertOutbox(item);
      return;
    }
    item.attempts += 1;
    item.state = SyncState.failed;
    item.lastError = err.serverError || err.status == 0
        ? 'Could not reach the clinic service. Will retry.'
        : 'The clinic service rejected this item.';
    item.nextAttemptAt = _clock().toUtc().add(backoffForAttempt(item.attempts));
    await store.upsertOutbox(item);
    logger.warn('outbox_retry', <String, Object?>{'status': err.status, 'attempts': item.attempts});
  }
}
