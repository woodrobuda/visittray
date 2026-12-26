// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:visittray/api/http_transport.dart';
import 'package:visittray/api/visittray_client.dart';
import 'package:visittray/data/checksum.dart';
import 'package:visittray/data/local_store.dart';
import 'package:visittray/data/outbox.dart';
import 'package:visittray/data/sync_engine.dart';
import 'package:visittray/security/redacting_logger.dart';

void main() {
  test('API client maps live visittray routes and bearer auth', () async {
    final seen = <String>[];
    final transport = FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
      seen.add('$method ${uri.path}');
      if (uri.path != '/health') {
        expect(headers['Authorization'], 'Bearer test-token');
      }
      if (uri.path == '/health') {
        return const HttpResponse(200, '{"status":"ok"}', <String, String>{});
      }
      if (uri.path == '/people/1') {
        return HttpResponse(
          200,
          json.encode(<String, dynamic>{
            'person_id': 1,
            'role': 'patient',
            'first_name': 'Sample',
            'last_name': 'Patient',
          }),
          <String, String>{},
        );
      }
      if (uri.path == '/appointments') {
        return HttpResponse(200, json.encode(<Map<String, dynamic>>[]), <String, String>{});
      }
      if (uri.path == '/documents' && method == 'POST') {
        expect(headers['Idempotency-Key'], 'vt-1');
        final payload = json.decode(body!) as Map<String, dynamic>;
        return HttpResponse(
          201,
          json.encode(<String, dynamic>{
            'document_id': 9,
            'patient_id': payload['patient_id'],
            'provider_id': payload['provider_id'],
            'created_at': '2026-12-26T00:00:00Z',
            'document_type': payload['document_type'],
            'summary': payload['summary'],
            'text': payload['text'],
            'request': null,
          }),
          <String, String>{},
        );
      }
      return const HttpResponse(404, '{"error":"route not found"}', <String, String>{});
    });
    final client = VisittrayClient(
      transport: transport,
      baseUrl: Uri.parse('https://clinic.example'),
      token: 'test-token',
    );
    expect(await client.health(), isTrue);
    final person = await client.getPerson(1);
    expect(person.lastName, 'Patient');
    await client.listAppointments(patientId: 1);
    final doc = await client.createDocument(
      <String, dynamic>{
        'patient_id': 1,
        'provider_id': 2,
        'document_type': 'patient-message',
        'summary': 'Hello [vt:vt-1]',
        'text': 'Synthetic hello',
      },
      idempotencyKey: 'vt-1',
    );
    expect(doc.documentId, 9);
    expect(seen, containsAll(<String>['GET /health', 'GET /people/1', 'GET /appointments', 'POST /documents']));
  });

  test('outbox retries, deduplicates, and surfaces conflicts', () async {
    final store = MemoryLocalStore();
    await store.open();
    var posts = 0;
    final transport = FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
      if (uri.path == '/documents' && method == 'GET') {
        return HttpResponse(200, json.encode(<Map<String, dynamic>>[]), <String, String>{});
      }
      if (uri.path == '/documents' && method == 'POST') {
        posts += 1;
        if (posts == 1) {
          return const HttpResponse(500, '{"error":"internal server error"}', <String, String>{});
        }
        final payload = json.decode(body!) as Map<String, dynamic>;
        return HttpResponse(
          201,
          json.encode(<String, dynamic>{
            'document_id': 3,
            'patient_id': 1,
            'provider_id': 2,
            'created_at': '2026-12-26T00:00:00Z',
            'document_type': payload['document_type'],
            'summary': payload['summary'],
            'text': payload['text'],
            'request': null,
          }),
          <String, String>{},
        );
      }
      return const HttpResponse(404, '{"error":"missing"}', <String, String>{});
    });
    final engine = SyncEngine(
      store: store,
      logger: RedactingLogger(),
      client: VisittrayClient(transport: transport, baseUrl: Uri.parse('https://clinic.example'), token: 't'),
      clock: () => DateTime.utc(2026, 12, 26, 12),
    );
    final item = OutboxItem(
      id: 'vt-retry',
      kind: OutboxKind.message,
      createdAt: '2026-12-26T12:00:00Z',
      payload: <String, dynamic>{
        'patient_id': 1,
        'provider_id': 2,
        'document_type': 'patient-message',
        'summary': stampSummary('Patient message', 'vt-retry'),
        'text': 'Offline hello',
      },
    );
    await store.upsertOutbox(item);
    var outbox = await engine.syncPending();
    expect(outbox.single.state, SyncState.failed);
    outbox.single.state = SyncState.queued;
    outbox.single.nextAttemptAt = null;
    await store.upsertOutbox(outbox.single);
    outbox = await engine.syncPending();
    expect(outbox.single.state, SyncState.synced);
    expect(posts, 2);

    final conflictEngine = SyncEngine(
      store: store,
      logger: RedactingLogger(),
      client: VisittrayClient(
        transport: FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
          if (method == 'GET') {
            return HttpResponse(
              200,
              json.encode(<Map<String, dynamic>>[
                <String, dynamic>{
                  'document_id': 1,
                  'patient_id': 1,
                  'provider_id': 2,
                  'created_at': '2026-12-26T00:00:00Z',
                  'document_type': 'visit-summary',
                  'summary': 'changed',
                  'text': 'clinic',
                  'request': null,
                }
              ]),
              <String, String>{},
            );
          }
          return const HttpResponse(201, '{}', <String, String>{});
        }),
        baseUrl: Uri.parse('https://clinic.example'),
        token: 't',
      ),
    );
    final conflict = OutboxItem(
      id: 'vt-conflict',
      kind: OutboxKind.checkIn,
      createdAt: '2026-12-26T12:00:00Z',
      payload: <String, dynamic>{
        'patient_id': 1,
        'provider_id': 2,
        'document_type': 'patient-check-in',
        'summary': stampSummary('Check-in', 'vt-conflict'),
        'text': 'ready',
      },
      baseChecksum: 'stale-checksum',
    );
    await store.upsertOutbox(conflict);
    final after = await conflictEngine.syncPending();
    expect(after.where((OutboxItem e) => e.id == 'vt-conflict').single.state, SyncState.conflict);
    await conflictEngine.resolveConflict(
      after.where((OutboxItem e) => e.id == 'vt-conflict').single,
      keepLocal: false,
    );
    final resolved = await store.readOutbox();
    expect(resolved.where((OutboxItem e) => e.id == 'vt-conflict').single.state, SyncState.synced);
  });

  test('401 marks outbox failed without dropping the item', () async {
    final store = MemoryLocalStore();
    final engine = SyncEngine(
      store: store,
      logger: RedactingLogger(),
      client: VisittrayClient(
        transport: FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
          return const HttpResponse(401, '{"error":"unauthorized"}', <String, String>{});
        }),
        baseUrl: Uri.parse('https://clinic.example'),
        token: 'expired',
      ),
    );
    await store.upsertOutbox(
      OutboxItem(
        id: 'vt-401',
        kind: OutboxKind.message,
        createdAt: '2026-12-26T12:00:00Z',
        payload: <String, dynamic>{
          'patient_id': 1,
          'provider_id': 2,
          'document_type': 'patient-message',
          'summary': 'x [vt:vt-401]',
          'text': 'keep me',
        },
      ),
    );
    final items = await engine.syncPending();
    expect(items.single.state, SyncState.failed);
    expect(items.single.payload['text'], 'keep me');
  });
}
