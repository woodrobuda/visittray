// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';
import 'dart:io';

import '../security/redacting_logger.dart';
import '../security/tls_policy.dart';
import 'models.dart';

class HttpResponse {
  const HttpResponse(this.status, this.body, this.headers);
  final int status;
  final String body;
  final Map<String, String> headers;

  Object? get jsonBody {
    if (body.isEmpty) {
      return null;
    }
    return json.decode(body);
  }
}

abstract class HttpTransport {
  Future<HttpResponse> send({
    required String method,
    required Uri uri,
    Map<String, String> headers = const <String, String>{},
    String? body,
  });
}

class IoHttpTransport implements HttpTransport {
  IoHttpTransport({required this.tls, required this.logger});

  final TlsPolicy tls;
  final RedactingLogger logger;

  @override
  Future<HttpResponse> send({
    required String method,
    required Uri uri,
    Map<String, String> headers = const <String, String>{},
    String? body,
  }) async {
    tls.assertUrlAllowed(uri);
    final client = tls.createHttpClient();
    try {
      final request = await client.openUrl(method, uri);
      headers.forEach(request.headers.set);
      if (body != null) {
        request.add(utf8.encode(body));
      }
      final response = await request.close();
      tls.enforcePeerCertificate(response.certificate);
      final text = await utf8.decodeStream(response);
      logger.info('http', <String, Object?>{
        'method': method,
        'path': uri.path,
        'status': response.statusCode,
      });
      final headerMap = <String, String>{};
      response.headers.forEach((String name, List<String> values) {
        headerMap[name] = values.join(',');
      });
      return HttpResponse(response.statusCode, text, headerMap);
    } on HandshakeException {
      logger.warn('tls_handshake_failed', <String, Object?>{'path': uri.path});
      throw ApiException(0, 'Secure connection failed');
    } on SocketException {
      logger.warn('network_unavailable', <String, Object?>{'path': uri.path});
      throw ApiException(0, 'Network unavailable');
    } finally {
      client.close(force: true);
    }
  }
}

class FakeTransport implements HttpTransport {
  FakeTransport(this.handler);
  final Future<HttpResponse> Function(String method, Uri uri, Map<String, String> headers, String? body) handler;

  @override
  Future<HttpResponse> send({
    required String method,
    required Uri uri,
    Map<String, String> headers = const <String, String>{},
    String? body,
  }) {
    return handler(method, uri, headers, body);
  }
}
