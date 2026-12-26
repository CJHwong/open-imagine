import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

/// What the run in flight is doing, as `/api/v1/progress` reports it.
class RunProgress {
  const RunProgress({
    required this.running,
    required this.stage,
    required this.step,
    required this.total,
    required this.kind,
  });

  factory RunProgress.fromJson(Map<String, dynamic> json) => RunProgress(
    running: json['running'] == true,
    stage: json['stage'] as String? ?? '',
    step: (json['step'] as num?)?.toInt() ?? 0,
    total: (json['total'] as num?)?.toInt() ?? 0,
    kind: json['kind'] as String? ?? '',
  );

  final bool running;
  final String stage;
  final int step;
  final int total;
  final String kind;

  /// Zero while the backend is still preparing.
  int get percent =>
      total <= 0 ? 0 : (step * 100 / total).round().clamp(0, 100);
}

/// One answer from the progress route.
class ProgressReply {
  const ProgressReply.read(RunProgress this.progress) : hidden = false;

  /// The run belongs to another caller with its own key. Show nothing about it.
  const ProgressReply.hidden() : progress = null, hidden = true;

  /// No usable answer. Leave the last notice alone.
  const ProgressReply.failed() : progress = null, hidden = false;

  final RunProgress? progress;
  final bool hidden;
}

/// One GET through the pipe, with the page's own key when it is known. The studio answers 404
/// for a private run to a caller without its key.
Future<({int status, String body})> _ask(
  int port,
  String path,
  String? key,
  Duration timeout,
) async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 2);
  try {
    final request = await client
        .getUrl(Uri.parse('http://127.0.0.1:$port/api/v1/$path'))
        .timeout(timeout);
    request.headers.set(HttpHeaders.connectionHeader, 'close');
    if (key != null) request.headers.set('X-Studio-Private-Key', key);
    final response = await request.close().timeout(timeout);
    final body = await response
        .transform(const Utf8Decoder(allowMalformed: true))
        .join()
        .timeout(timeout);
    return (status: response.statusCode, body: body);
  } finally {
    client.close(force: true);
  }
}

/// Read the run in flight.
Future<ProgressReply> readProgress(
  int port, {
  String? key,
  Duration timeout = const Duration(seconds: 3),
}) async {
  try {
    final reply = await _ask(port, 'progress', key, timeout);
    if (reply.status == HttpStatus.notFound) {
      return const ProgressReply.hidden();
    }
    if (reply.status != HttpStatus.ok) return const ProgressReply.failed();
    final data = jsonDecode(reply.body);
    if (data is! Map<String, dynamic>) return const ProgressReply.failed();
    return ProgressReply.read(RunProgress.fromJson(data));
  } on Object catch (error) {
    if (kDebugMode) debugPrint('Progress read failed: $error');
    return const ProgressReply.failed();
  }
}

/// Ask the studio for its status through the pipe.
///
/// A raw HTTP/1.0 request keeps one probe on one tunnel connection. The reply
/// is read only to its status line: a keep-alive server may never close.
Future<bool> probeStudio(
  int port, {
  Duration timeout = const Duration(seconds: 15),
}) async {
  Socket? socket;
  StreamIterator<String>? replies;
  try {
    socket = await Socket.connect(
      InternetAddress.loopbackIPv4,
      port,
      timeout: const Duration(seconds: 3),
    );
    // The studio trusts a Host that names its own port, and refuses one without
    // it. The tunnel listens on the studio's port, so it carries this one.
    socket.write(
      'GET /api/v1/studio HTTP/1.0\r\n'
      'Host: 127.0.0.1:$port\r\n'
      'Connection: close\r\n\r\n',
    );
    await socket.flush();
    replies = StreamIterator(
      socket.cast<List<int>>().transform(
        const Utf8Decoder(allowMalformed: true),
      ),
    );
    final line = StringBuffer();
    while (await replies.moveNext().timeout(timeout)) {
      line.write(replies.current);
      final text = line.toString();
      final end = text.indexOf('\r\n');
      if (end >= 0) {
        return text.substring(0, end).contains(' 200 ');
      }
    }
    return false;
  } on Object catch (error) {
    if (kDebugMode) debugPrint('Probe failed: $error');
    return false;
  } finally {
    await replies?.cancel();
    socket?.destroy();
  }
}

/// The host name the studio reports through the pipe, or null. An older
/// studio has no health route or no host field, and the phone then labels it
/// by its short id.
Future<String?> readStudioHost(
  int port, {
  Duration timeout = const Duration(seconds: 3),
}) async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 2);
  try {
    final request = await client
        .getUrl(Uri.parse('http://127.0.0.1:$port/api/v1/health'))
        .timeout(timeout);
    request.headers.set(HttpHeaders.connectionHeader, 'close');
    final response = await request.close().timeout(timeout);
    if (response.statusCode != HttpStatus.ok) {
      await response.drain<void>();
      return null;
    }
    final body = await response
        .transform(const Utf8Decoder(allowMalformed: true))
        .join()
        .timeout(timeout);
    final data = jsonDecode(body);
    final host = data is Map ? data['host'] : null;
    return host is String ? host : null;
  } on Object catch (error) {
    if (kDebugMode) debugPrint('Host read failed: $error');
    return null;
  } finally {
    client.close(force: true);
  }
}

/// How one operation ended. A finished run leaves the progress route as `running: false`,
/// which says nothing about that.
class RunOutcome {
  const RunOutcome({required this.id, required this.status});

  final String id;
  final String status;

  /// The first eight characters, which is how the page names an operation.
  String get shortId => id.length <= 8 ? id : id.substring(0, 8);
}

/// The id of the run in flight, or null when there is none to read.
Future<String?> readActive(
  int port, {
  String? key,
  Duration timeout = const Duration(seconds: 3),
}) async {
  try {
    final reply = await _ask(port, 'state', key, timeout);
    if (reply.status != HttpStatus.ok) return null;
    final data = jsonDecode(reply.body);
    final active = data is Map ? data['active'] : null;
    final id = active is Map ? active['id'] : null;
    return id is String && id.isNotEmpty ? id : null;
  } on Object catch (error) {
    if (kDebugMode) debugPrint('Active run read failed: ${error.runtimeType}');
    return null;
  }
}

/// What one operation does now. With no field set, the studio no longer has it.
class RunReport {
  const RunReport({this.progress, this.outcome}) : failed = false;

  /// No usable answer. It says nothing about the run.
  const RunReport.failed() : progress = null, outcome = null, failed = true;

  factory RunReport.fromJson(String id, Map<String, dynamic> json) {
    final status = json['status'];
    if (status is! String) return const RunReport.failed();
    if (!const {'queued', 'running', 'stopping'}.contains(status)) {
      return RunReport(
        outcome: RunOutcome(id: id, status: status),
      );
    }
    final progress = json['progress'];
    return RunReport(
      progress: RunProgress.fromJson({
        if (progress is Map<String, dynamic>) ...progress,
        'running': true,
        'kind': json['kind'],
      }),
    );
  }

  /// Set while the run goes on.
  final RunProgress? progress;

  /// Set when the run is over.
  final RunOutcome? outcome;
  final bool failed;
}

/// Read operation [id].
Future<RunReport> readOperation(
  int port,
  String id, {
  String? key,
  Duration timeout = const Duration(seconds: 3),
}) async {
  try {
    final reply = await _ask(port, 'operations/$id', key, timeout);
    if (reply.status == HttpStatus.notFound) return const RunReport();
    if (reply.status != HttpStatus.ok) return const RunReport.failed();
    final data = jsonDecode(reply.body);
    if (data is! Map<String, dynamic>) return const RunReport.failed();
    return RunReport.fromJson(id, data);
  } on Object catch (error) {
    if (kDebugMode) debugPrint('Operation read failed: ${error.runtimeType}');
    return const RunReport.failed();
  }
}
