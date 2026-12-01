import 'dart:convert';
import 'dart:io';

import 'package:debug_control_plane_acceptance_example/src/acceptance_plane.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('AcceptancePlane', () {
    test('legacy HTTP serves no auth surface without a token', () async {
      final logs = <AcceptanceRequestLogEntry>[];
      final plane = AcceptancePlane(onRequestLog: logs.add);
      addTearDown(plane.stop);
      final endpoint = await plane.startDartPlane();

      final hello = await _getJson(endpoint, '/hello');
      expect(hello.statusCode, 200);
      expect(hello.body.containsKey('authRequired'), isFalse);
      expect(hello.body.containsKey('authStatus'), isFalse);
      expect(hello.body.containsKey('authEndpoints'), isFalse);
      expect(hello.body.containsKey('tokenPresent'), isFalse);

      for (final path in const ['/auth/request', '/auth/status', '/auth/claim']) {
        final result = await _postJson(endpoint, path);
        expect(result.statusCode, 404, reason: 'POST $path');
        expect(result.body['code'], 'not_found');
      }

      final secure = await _postJson(endpoint, '/debug/secure-action');
      expect(secure.statusCode, 200, reason: 'no token required');
      expect(secure.body['allowed'], true);

      final events = await _openEvents(endpoint);
      expect(events.firstLine, ': connected');
    });

    test('starts Dart ControlPlane and registers fixed capabilities', () async {
      final logs = <AcceptanceRequestLogEntry>[];
      final plane = AcceptancePlane(onRequestLog: logs.add);
      addTearDown(plane.stop);

      final endpoint = await plane.startDartPlane();

      expect(endpoint.scheme, 'http');
      expect(endpoint.port, greaterThan(0));
      expect(plane.isRunning, isTrue);
      expect(
        plane.buildCapabilities().map((cap) => cap.id),
        containsAll(<String>[
          'debug.echo',
          'debug.deviceInfo',
          'debug.secureAction',
          'debug.errorCase',
        ]),
      );

      final hello = await _getJson(endpoint, '/hello');
      expect(hello.statusCode, 200);
      expect(hello.body['protocolVersion'], 1);
      expect(hello.body.containsKey('authRequired'), isFalse);
      expect(hello.body.containsKey('authStatus'), isFalse);
      expect(
        logs.map((entry) => entry.result),
        contains('plane_started'),
      );
    });

    test('capability commands serve requests and log entries stay token-free',
        () async {
      final logs = <AcceptanceRequestLogEntry>[];
      final plane = AcceptancePlane(onRequestLog: logs.add);
      addTearDown(plane.stop);
      final endpoint = await plane.startDartPlane();

      final echo = await _postJson(
        endpoint,
        '/debug/echo',
        body: <String, Object?>{'message': 'hello'},
      );
      expect(echo.statusCode, 200);
      expect(echo.body['payload'], <String, Object?>{'message': 'hello'});

      final deviceInfo = await _getJson(endpoint, '/debug/device-info');
      expect(deviceInfo.body['fixtureApp'], 'flutter-auth-acceptance-app');

      final businessError = await _postJson(endpoint, '/debug/error-case');
      expect(businessError.statusCode, 200);
      expect(businessError.body['ok'], false);
      expect(businessError.body['errorCode'], 'stable_business_error');

      expect(
        logs.map((entry) => entry.result),
        containsAll(<String>['allowed']),
      );
      expect(jsonEncode(logs.map((entry) => entry.toJson()).toList()),
          isNot(contains('Bearer ')));
    });
  });
}

class _EventsFirstFrame {
  const _EventsFirstFrame(this.firstLine);
  final String firstLine;
}

Future<_EventsFirstFrame> _openEvents(Uri endpoint) async {
  final client = HttpClient();
  try {
    final request = await client.getUrl(endpoint.replace(path: '/events'));
    final response = await request.close();
    expect(response.statusCode, 200);
    expect(response.headers.contentType?.mimeType, 'text/event-stream');
    final firstLine = await response
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .first
        .timeout(const Duration(seconds: 2));
    return _EventsFirstFrame(firstLine);
  } finally {
    client.close(force: true);
  }
}

Future<_JsonResponse> _getJson(
  Uri endpoint,
  String path,
) async {
  final client = HttpClient();
  try {
    final request = await client.getUrl(endpoint.replace(path: path));
    return _readResponse(await request.close());
  } finally {
    client.close(force: true);
  }
}

Future<_JsonResponse> _postJson(
  Uri endpoint,
  String path, {
  Map<String, Object?> body = const <String, Object?>{},
}) async {
  final client = HttpClient();
  try {
    final request = await client.postUrl(endpoint.replace(path: path));
    request.headers.contentType = ContentType.json;
    request.write(jsonEncode(body));
    return _readResponse(await request.close());
  } finally {
    client.close(force: true);
  }
}

Future<_JsonResponse> _readResponse(HttpClientResponse response) async {
  final body = await utf8.decodeStream(response);
  return _JsonResponse(
    response.statusCode,
    jsonDecode(body) as Map<String, Object?>,
  );
}

class _JsonResponse {
  const _JsonResponse(this.statusCode, this.body);

  final int statusCode;
  final Map<String, Object?> body;
}
