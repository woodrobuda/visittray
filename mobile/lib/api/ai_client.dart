// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';

import 'http_transport.dart';
import 'models.dart';

/// Optional read-only AI helper. Hidden when the backend kill switch is off.
class AiClient {
  AiClient({required this.transport, required this.baseUrl, required this.token});

  final HttpTransport transport;
  final Uri baseUrl;
  final String token;

  Future<AiHealth> probe() async {
    try {
      final healthz = await transport.send(method: 'GET', uri: baseUrl.replace(path: '/healthz'));
      if (healthz.status == 200) {
        final body = healthz.jsonBody;
        final enabled = body is Map && body['backend_enabled'] == true;
        return AiHealth(available: true, backendEnabled: enabled);
      }
      if (healthz.status == 404 || healthz.status == 503) {
        return const AiHealth(available: false, backendEnabled: false);
      }
    } on ApiException {
      // Fall through to the Rust `/` probe; AI disabled means routes do not exist.
    }
    try {
      final root = await transport.send(method: 'GET', uri: baseUrl.replace(path: '/'));
      if (root.status == 200) {
        return const AiHealth(available: true, backendEnabled: true);
      }
    } on ApiException {
      return const AiHealth(available: false, backendEnabled: false);
    }
    return const AiHealth(available: false, backendEnabled: false);
  }

  Future<String> summarize({required String prompt}) async {
    final response = await transport.send(
      method: 'POST',
      uri: baseUrl.replace(path: '/api/chat'),
      headers: <String, String>{
        'Authorization': 'Bearer $token',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
      body: json.encode(<String, dynamic>{
        'message': prompt,
        'history': <dynamic>[],
      }),
    );
    if (response.status == 404 || response.status == 503) {
      throw ApiException(response.status, 'AI access is disabled');
    }
    if (response.status >= 400) {
      throw ApiException(response.status, 'AI request failed');
    }
    final body = response.jsonBody;
    if (body is Map && body['reply'] is String) {
      return body['reply'] as String;
    }
    if (body is Map && body['answer'] is String) {
      return body['answer'] as String;
    }
    return 'No advisory summary was returned.';
  }
}
