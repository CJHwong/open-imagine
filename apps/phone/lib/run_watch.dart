import 'probe.dart';

/// Reads `key <64 hex digits>`, the private key the page signs its own jobs with. Any other
/// message is null. The app holds the key in memory only: it never saves it or logs it.
String? readKey(String message) =>
    RegExp(r'^key ([0-9a-f]{64})$').firstMatch(message)?.group(1);

/// Follows this phone's run from one poll to the next, by its operation id.
///
/// The progress route says that a run goes on, not which one. The page also takes a finished
/// job off the studio at once, so "the newest operation" can be an older one with another
/// ending. One run can follow another between two polls, so a new kind or a step that drops
/// asks for the id again.
class RunWatch {
  RunWatch({
    required this.progress,
    required this.active,
    required this.outcome,
    required this.running,
    required this.ended,
  });

  final Future<ProgressReply> Function() progress;

  /// The id of the run in flight, or null.
  final Future<String?> Function() active;

  /// How that operation ended, or null when the studio no longer has it.
  final Future<RunOutcome?> Function(String id) outcome;
  final Future<void> Function(RunProgress progress) running;
  final Future<void> Function(String kind, RunOutcome? outcome) ended;

  RunProgress? _last;
  String? _id;
  bool _reading = false;
  bool _closed = false;

  Future<void> poll() async {
    if (_reading || _closed) return;
    _reading = true;
    try {
      await _follow(await progress());
    } finally {
      _reading = false;
    }
  }

  /// A read that finishes after this must not bring a notice back.
  void close() => _closed = true;

  Future<void> _follow(ProgressReply reply) async {
    final now = reply.progress;
    // A slow pipe is not the end of a run.
    if (_closed || (now == null && !reply.hidden)) return;
    // Hidden means that another caller's run is on, so this phone's run is over.
    if (now == null || !now.running) return _end();
    final last = _last;
    if (last == null || _id == null || _another(last, now)) await _identify();
    if (_closed) return;
    _last = now;
    await running(now);
  }

  bool _another(RunProgress last, RunProgress now) =>
      now.kind != last.kind || now.step < last.step;

  Future<void> _identify() async {
    final id = await active();
    if (id == null) return;
    if (_id != null && id != _id) await _end();
    _id = id;
  }

  Future<void> _end() async {
    final last = _last;
    if (last == null) return;
    final id = _id;
    _last = null;
    _id = null;
    final how = id == null ? null : await outcome(id);
    if (!_closed) await ended(last.kind, how);
  }
}
