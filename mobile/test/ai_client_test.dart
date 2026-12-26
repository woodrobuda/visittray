// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:flutter_test/flutter_test.dart';
import 'package:visittray/api/ai_client.dart';
import 'package:visittray/api/http_transport.dart';
import 'package:visittray/api/models.dart';

void main() {
  test('AI probe hides the helper when kill switch routes are absent', () async {
    final client = AiClient(
      transport: FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
        return const HttpResponse(404, '{"error":"route not found"}', <String, String>{});
      }),
      baseUrl: Uri.parse('https://clinic.example:8765'),
      token: 't',
    );
    final health = await client.probe();
    expect(health.available, isFalse);
    expect(health.backendEnabled, isFalse);
  });

  test('AI chat is advisory and requires a successful probe', () async {
    final client = AiClient(
      transport: FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
        if (uri.path == '/healthz') {
          return const HttpResponse(200, '{"status":"ok","backend_enabled":true}', <String, String>{});
        }
        return const HttpResponse(200, '{"reply":"Two synthetic visits are upcoming."}', <String, String>{});
      }),
      baseUrl: Uri.parse('https://clinic.example:8765'),
      token: 't',
    );
    final health = await client.probe();
    expect(health.available, isTrue);
    expect(await client.summarize(prompt: 'Summarize visits'), contains('synthetic'));
  });

  test('disabled AI backend surfaces a clean error', () async {
    final client = AiClient(
      transport: FakeTransport((String method, Uri uri, Map<String, String> headers, String? body) async {
        return const HttpResponse(503, '{"error":"AI access is disabled"}', <String, String>{});
      }),
      baseUrl: Uri.parse('https://clinic.example:8765'),
      token: 't',
    );
    expect(
      () => client.summarize(prompt: 'Summarize'),
      throwsA(isA<ApiException>()),
    );
  });
}
