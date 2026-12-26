import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/probe.dart';
import 'package:open_imagine_phone/run_watch.dart';

/// A studio that a test drives, and the notices that come out.
class Studio {
  /// The run in flight, or null.
  String? active;
  int step = 0;

  /// Another caller's private run holds the machine.
  bool hidden = false;
  bool slow = false;
  final Map<String, String> endings = {};
  final List<String> notices = [];
  late final RunWatch watch = RunWatch(
    progress: () async => hidden
        ? const ProgressReply.hidden()
        : slow
        ? const ProgressReply.failed()
        : ProgressReply.read(_progress(active != null)),
    active: () async => active,
    operation: (id) async {
      if (slow) return const RunReport.failed();
      if (id == active) return RunReport(progress: _progress(true));
      final status = endings[id];
      return status == null
          ? const RunReport()
          : RunReport(
              outcome: RunOutcome(id: id, status: status),
            );
    },
    running: (progress) async => notices.add('${progress.step}'),
    ended: (kind, outcome) async =>
        notices.add('$kind ${outcome?.id} ${outcome?.status}'),
  );

  RunProgress _progress(bool running) => RunProgress(
    running: running,
    stage: 'running',
    step: step,
    total: 8,
    kind: running ? 'image' : '',
  );

  Future<void> poll({String? id, int at = 0}) {
    active = id;
    step = at;
    return watch.poll();
  }
}

void main() {
  test('only the page key message gives a key', () {
    final key = '0f' * 32;
    expect(readKey('key $key'), key);
    for (final other in ['connection', 'key', 'key abc', 'key ${key}0', key]) {
      expect(readKey(other), isNull, reason: other);
    }
  });

  test('only an ending message gives an ending', () {
    final ending = readEnding('ended 3f2a failed');
    expect((ending?.id, ending?.status), ('3f2a', 'failed'));
    for (final other in ['ended', 'ended 3f2a', 'ended a b c', 'connection']) {
      expect(readEnding(other), isNull, reason: other);
    }
  });

  test('a run ends once, with its own ending', () async {
    final studio = Studio()..endings['one'] = 'failed';
    await studio.poll();
    await studio.poll(id: 'one', at: 1);
    await studio.poll(id: 'one', at: 2);
    await studio.poll();
    await studio.poll();
    expect(studio.notices, ['1', '2', 'image one failed']);
  });

  test('a failure that the page took off the studio is still one', () async {
    final studio = Studio();
    await studio.poll(id: 'one', at: 1);
    studio.watch.tell(const RunOutcome(id: 'one', status: 'failed'));
    await studio.poll();
    expect(studio.notices, ['1', 'image one failed']);
  });

  test('an ending that nobody knows takes no other run for it', () async {
    final studio = Studio()..endings['older'] = 'failed';
    await studio.poll(id: 'one', at: 1);
    await studio.poll();
    expect(studio.notices, ['1', 'image null null']);
  });

  test(
    "another caller's private run hides no ending, and shows nothing",
    () async {
      final studio = Studio()..endings['one'] = 'succeeded';
      studio.hidden = true;
      await studio.poll();
      studio.hidden = false;
      await studio.poll(id: 'one', at: 7);
      studio.hidden = true;
      await studio.poll();
      await studio.poll();
      expect(studio.notices, ['7', 'image one succeeded']);
    },
  );

  test(
    'one run right after another, both before the first step, ends each',
    () async {
      final studio = Studio()
        ..endings['one'] = 'failed'
        ..endings['two'] = 'cancelled';
      await studio.poll(id: 'one');
      await studio.poll(id: 'two');
      await studio.poll(id: 'two');
      await studio.poll();
      expect(studio.notices, [
        '0',
        'image one failed',
        '0',
        'image two cancelled',
      ]);
    },
  );

  test('a slow pipe is not the end of a run', () async {
    final studio = Studio();
    await studio.poll(id: 'one', at: 1);
    studio.slow = true;
    await studio.poll(id: 'one', at: 1);
    studio.slow = false;
    await studio.poll(id: 'one', at: 2);
    expect(studio.notices, ['1', '2']);
  });

  test('a read that finishes after the page closed posts nothing', () async {
    final answer = Completer<String?>();
    final studio = Studio();
    final watch = RunWatch(
      progress: studio.watch.progress,
      active: () => answer.future,
      operation: studio.watch.operation,
      running: studio.watch.running,
      ended: studio.watch.ended,
    );
    studio.active = 'one';
    final poll = watch.poll();
    watch.close();
    answer.complete('one');
    await poll;
    expect(studio.notices, isEmpty);
  });
}
