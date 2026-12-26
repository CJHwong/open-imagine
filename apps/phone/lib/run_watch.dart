import 'probe.dart';

/// Reads `key <64 hex digits>`, the private key the page signs its own jobs with. Any other
/// message is null. The app holds the key in memory only: it never saves it or logs it.
String? readKey(String message) =>
    RegExp(r'^key ([0-9a-f]{64})$').firstMatch(message)?.group(1);

/// Reads `ended <operation id> <status>`. The page takes a job off the studio as soon as it
/// has read the ending, so it passes the ending on first.
RunOutcome? readEnding(String message) {
  final found = RegExp(r'^ended ([0-9a-f]+) ([a-z]+)$').firstMatch(message);
  if (found == null) return null;
  return RunOutcome(id: found.group(1)!, status: found.group(2)!);
}

/// Follows this phone's run by its operation id, from the poll that finds it to its end.
///
/// The progress route says that a run goes on, not which one. Runs can follow each other
/// between two polls, and the newest operation can be an older one with another ending. So
/// the id is read once, and from then on only that operation counts.
class RunWatch {
  RunWatch({
    required this.progress,
    required this.active,
    required this.operation,
    required this.running,
    required this.ended,
  });

  final Future<ProgressReply> Function() progress;

  /// The id of the run in flight, or null.
  final Future<String?> Function() active;
  final Future<RunReport> Function(String id) operation;
  final Future<void> Function(RunProgress progress) running;

  /// The outcome is null when neither the studio nor the page can say how the run ended.
  final Future<void> Function(String kind, RunOutcome? outcome) ended;

  final Map<String, RunOutcome> _told = {};
  String? _id;
  String _kind = '';
  bool _reading = false;
  bool _closed = false;

  Future<void> poll() async {
    if (_reading || _closed) return;
    _reading = true;
    try {
      final id = _id;
      await (id == null ? _find() : _follow(id));
    } finally {
      _reading = false;
    }
  }

  /// The page read this ending, and takes the job off the studio next.
  void tell(RunOutcome outcome) => _told[outcome.id] = outcome;

  /// A read that finishes after this must not bring a notice back.
  void close() => _closed = true;

  Future<void> _find() async {
    final now = (await progress()).progress;
    if (now == null || !now.running) return;
    final id = await active();
    if (id == null || _closed) return;
    _id = id;
    _kind = now.kind;
    await running(now);
  }

  Future<void> _follow(String id) async {
    final report = await operation(id);
    // A slow pipe is not the end of a run.
    if (_closed || report.failed) return;
    final now = report.progress;
    if (now != null) return running(now);
    _id = null;
    await ended(_kind, report.outcome ?? _told.remove(id));
  }
}
