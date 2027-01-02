// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';

import '../security/input_validation.dart';
import 'http_transport.dart';
import 'models.dart';

/// JSON client for the live visittray Python/Rust API (port 8082).
class VisittrayClient {
  VisittrayClient({
    required this.transport,
    required this.baseUrl,
    required this.token,
    this.refreshToken,
    this.onTokens,
  });

  final HttpTransport transport;
  final Uri baseUrl;
  String token;
  String? refreshToken;
  final Future<void> Function(String access, String refresh)? onTokens;

  Map<String, String> _headers({String? idempotencyKey}) {
    return <String, String>{
      'Authorization': 'Bearer $token',
      'Accept': 'application/json',
      'Content-Type': 'application/json',
      'Idempotency-Key': ?idempotencyKey,
      'X-Client-Request-Id': ?idempotencyKey,
    };
  }

  Future<HttpResponse> _call(
    String method,
    String path, {
    Map<String, String>? query,
    Map<String, dynamic>? body,
    String? idempotencyKey,
  }) async {
    final uri = baseUrl.replace(path: path, queryParameters: query);
    var response = await transport.send(
      method: method,
      uri: uri,
      headers: _headers(idempotencyKey: idempotencyKey),
      body: body == null ? null : json.encode(body),
    );
    if (response.status == 401 && refreshToken != null && refreshToken!.isNotEmpty) {
      final refreshed = await refreshSession();
      if (refreshed) {
        response = await transport.send(
          method: method,
          uri: uri,
          headers: _headers(idempotencyKey: idempotencyKey),
          body: body == null ? null : json.encode(body),
        );
      }
    }
    if (response.status >= 400) {
      String message = 'request failed';
      final decoded = response.jsonBody;
      if (decoded is Map && decoded['error'] is String) {
        message = decoded['error'] as String;
      }
      throw ApiException(response.status, message);
    }
    return response;
  }

  Future<bool> health() async {
    final uri = baseUrl.replace(path: '/health');
    final response = await transport.send(method: 'GET', uri: uri);
    return response.status == 200;
  }

  Future<Map<String, dynamic>> enroll({required String code, String deviceLabel = 'patient phone'}) async {
    final uri = baseUrl.replace(path: '/auth/enroll');
    final response = await transport.send(
      method: 'POST',
      uri: uri,
      headers: const <String, String>{'Accept': 'application/json', 'Content-Type': 'application/json'},
      body: json.encode(<String, String>{'code': code, 'device_label': deviceLabel}),
    );
    if (response.status >= 400) {
      throw ApiException(response.status, 'enrollment failed');
    }
    return Map<String, dynamic>.from(response.jsonBody as Map);
  }

  Future<bool> refreshSession() async {
    if (refreshToken == null || refreshToken!.isEmpty) {
      return false;
    }
    final uri = baseUrl.replace(path: '/auth/refresh');
    final response = await transport.send(
      method: 'POST',
      uri: uri,
      headers: const <String, String>{'Accept': 'application/json', 'Content-Type': 'application/json'},
      body: json.encode(<String, String>{'refresh_token': refreshToken!}),
    );
    if (response.status >= 400) {
      return false;
    }
    final body = Map<String, dynamic>.from(response.jsonBody as Map);
    token = body['access_token'] as String;
    refreshToken = body['refresh_token'] as String;
    if (onTokens != null) {
      await onTokens!(token, refreshToken!);
    }
    return true;
  }

  Future<Map<String, dynamic>> me() async {
    final response = await _call('GET', '/me');
    return Map<String, dynamic>.from(response.jsonBody as Map);
  }

  Future<void> recordReadEvent(int documentId) async {
    final id = InputValidation.integer(documentId, 'document_id', minimum: 1);
    await _call(
      'POST',
      '/documents/$id/read-events',
      body: <String, dynamic>{
        'event_id': 'mobile-$id-${DateTime.now().toUtc().millisecondsSinceEpoch}',
        'session_id': 'mobile',
        'scroll_pct': 100,
        'dwell_seconds': 1,
        'client': 'mobile/1.0',
      },
    );
  }

  Future<Person> getPerson(int personId) async {
    final id = InputValidation.integer(personId, 'person_id', minimum: 1);
    final response = await _call('GET', '/people/$id');
    return Person.fromJson(Map<String, dynamic>.from(response.jsonBody as Map));
  }

  Future<List<Appointment>> listAppointments({required int patientId}) async {
    final id = InputValidation.integer(patientId, 'patient_id', minimum: 1);
    final response = await _call('GET', '/appointments', query: <String, String>{
      'patient_id': '$id',
      'limit': '500',
    });
    final list = response.jsonBody as List<dynamic>;
    return list.map((dynamic e) => Appointment.fromJson(Map<String, dynamic>.from(e as Map))).toList();
  }

  Future<Appointment> createAppointment(Map<String, dynamic> body, {required String idempotencyKey}) async {
    final payload = <String, dynamic>{
      'appointment_id': InputValidation.text(body['appointment_id'], 'appointment_id', maxLength: 64, required: true),
      'patient_id': InputValidation.integer(body['patient_id'], 'patient_id', minimum: 1),
      'provider_id': InputValidation.integer(body['provider_id'], 'provider_id', minimum: 1),
      'starts_at': InputValidation.isoDateTime(body['starts_at'], 'starts_at'),
      'remarks': InputValidation.text(body['remarks'], 'remarks', maxLength: 2000),
    };
    final response = await _call('POST', '/appointments', body: payload, idempotencyKey: idempotencyKey);
    return Appointment.fromJson(Map<String, dynamic>.from(response.jsonBody as Map));
  }

  Future<List<ClinicalDocument>> listDocuments({required int patientId}) async {
    final id = InputValidation.integer(patientId, 'patient_id', minimum: 1);
    final response = await _call('GET', '/documents', query: <String, String>{
      'patient_id': '$id',
      'limit': '100',
    });
    final list = response.jsonBody as List<dynamic>;
    return list.map((dynamic e) => ClinicalDocument.fromJson(Map<String, dynamic>.from(e as Map))).toList();
  }

  Future<ClinicalDocument> getDocument(int documentId) async {
    final id = InputValidation.integer(documentId, 'document_id', minimum: 1);
    final response = await _call('GET', '/documents/$id');
    return ClinicalDocument.fromJson(Map<String, dynamic>.from(response.jsonBody as Map));
  }

  Future<List<Map<String, dynamic>>> listLearning() async {
    final response = await _call('GET', '/learning');
    return (response.jsonBody as List<dynamic>).map((dynamic e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> getLearning(int itemId) async {
    final response = await _call('GET', '/learning/$itemId');
    return Map<String, dynamic>.from(response.jsonBody as Map);
  }

  Future<void> recordLearningRead(int itemId) async {
    await _call('POST', '/learning/$itemId/read-events', body: <String, dynamic>{
      'event_id': 'mobile-learn-$itemId-${DateTime.now().toUtc().millisecondsSinceEpoch}',
      'scroll_pct': 100,
      'dwell_seconds': 1,
      'client': 'mobile/1.0',
    });
  }

  Future<List<Map<String, dynamic>>> listNotifications() async {
    final response = await _call('GET', '/notifications');
    return (response.jsonBody as List<dynamic>).map((dynamic e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<ClinicalDocument> createDocument(Map<String, dynamic> body, {required String idempotencyKey}) async {
    final payload = <String, dynamic>{
      'patient_id': InputValidation.integer(body['patient_id'], 'patient_id', minimum: 1),
      'provider_id': InputValidation.integer(body['provider_id'], 'provider_id', minimum: 1),
      'document_type': InputValidation.text(body['document_type'], 'document_type', maxLength: 64, required: true),
      'summary': InputValidation.text(body['summary'], 'summary', maxLength: 2000),
      'text': InputValidation.text(body['text'], 'text', maxLength: 200000),
    };
    final response = await _call('POST', '/documents', body: payload, idempotencyKey: idempotencyKey);
    return ClinicalDocument.fromJson(Map<String, dynamic>.from(response.jsonBody as Map));
  }
}
