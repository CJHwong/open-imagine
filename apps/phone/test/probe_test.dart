import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/probe.dart';

/// A studio that answers only the Host its own `_trusted_host` accepts, which
/// names the port. A probe that leaves the port out gets a refusal.
Future<HttpServer> studioLikeServer({bool checkHost = true}) async {
  final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
  server.listen((request) async {
    final trusted = request.headers.value('host') == '127.0.0.1:${server.port}';
    request.response.statusCode = checkHost && !trusted ? 403 : 200;
    await request.response.close();
  });
  return server;
}

void main() {
  test('the probe names the port in the Host a studio trusts', () async {
    final server = await studioLikeServer();
    addTearDown(() => server.close(force: true));

    expect(await probeStudio(server.port), isTrue);
  });

  test('a refusal reads as unreachable', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(() => server.close(force: true));
    server.listen((request) async {
      request.response.statusCode = 403;
      await request.response.close();
    });

    expect(await probeStudio(server.port), isFalse);
  });

  test('a port with no listener reads as unreachable', () async {
    final server = await studioLikeServer();
    final port = server.port;
    await server.close(force: true);

    expect(await probeStudio(port), isFalse);
  });

  outcomeTests();
}

void outcomeTests() {
  test('the page key opens a private run, its id and its ending', () async {
    final key = 'ab' * 32;
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(() => server.close(force: true));
    server.listen((request) async {
      final known = request.headers.value('X-Studio-Private-Key') == key;
      final path = request.uri.path;
      request.response.statusCode = known || path.endsWith('state') ? 200 : 404;
      request.response.write(
        !known
            ? '{"active": null, "operations": []}'
            : switch (path) {
                '/api/v1/progress' =>
                  '{"running": true, "kind": "image", "stage": "running", "step": 2, "total": 8}',
                '/api/v1/state' => '{"active": {"id": "3f2a1b07c9"}}',
                '/api/v1/operations/3f2a1b07c9' =>
                  '{"kind": "image", "status": "failed"}',
                '/api/v1/operations/5ab1' =>
                  '{"kind": "video", "status": "running", "progress": {"stage": "running", "step": 1, "total": 4}}',
                _ => '{}',
              },
      );
      await request.response.close();
    });

    expect((await readProgress(server.port)).hidden, isTrue);
    expect(await readActive(server.port), isNull);
    final unknown = await readOperation(server.port, '3f2a1b07c9');
    expect(
      (unknown.failed, unknown.progress, unknown.outcome),
      (false, null, null),
    );

    final reply = await readProgress(server.port, key: key);
    expect(reply.progress?.percent, 25);
    expect(await readActive(server.port, key: key), '3f2a1b07c9');
    final over = await readOperation(server.port, '3f2a1b07c9', key: key);
    expect(over.outcome?.status, 'failed');
    expect(over.outcome?.shortId, '3f2a1b07');
    final going = await readOperation(server.port, '5ab1', key: key);
    expect((going.progress?.kind, going.progress?.percent), ('video', 25));
    final broken = await readOperation(server.port, 'other', key: key);
    expect(broken.failed, isTrue);
  });

  test(
    'the studio host comes from health, and an old studio has none',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() => server.close(force: true));
      var body = '{"ok":true,"host":"Office-Mac.local"}';
      var status = 200;
      final paths = <String>[];
      server.listen((request) async {
        paths.add(request.uri.path);
        request.response.statusCode = status;
        request.response.write(body);
        await request.response.close();
      });
      expect(await readStudioHost(server.port), 'Office-Mac.local');
      body = '{"ok":true}';
      expect(await readStudioHost(server.port), isNull);
      body = 'not json';
      expect(await readStudioHost(server.port), isNull);
      status = 404;
      body = '{"host":"ignored"}';
      expect(await readStudioHost(server.port), isNull);
      expect(paths.toSet(), {'/api/v1/health'});
      final port = server.port;
      await server.close(force: true);
      expect(await readStudioHost(port), isNull);
    },
  );
}
