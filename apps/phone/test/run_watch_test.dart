import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/probe.dart';
import 'package:open_imagine_phone/run_watch.dart';

ProgressReply going(int step, {String kind = 'image'}) => ProgressReply.read(
  RunProgress(
    running: true,
    stage: 'running',
    step: step,
    total: 8,
    kind: kind,
  ),
);
final idle = ProgressReply.read(RunProgress.fromJson(const {'running': false}));
const hidden = ProgressReply.hidden();
const failed = ProgressReply.failed();

/// A studio that a test drives, and the notices that come out.
class Studio {
  ProgressReply reply = idle;
  String? active;
  final Map<String, String> endings = {};
  final List<String> notices = [];
  late final RunWatch watch = RunWatch(
    progress: () async => reply,
    active: () async => active,
    outcome: (id) async => endings.containsKey(id)
        ? RunOutcome(id: id, status: endings[id]!)
        : null,
    running: (progress) async => notices.add('${progress.step}'),
    ended: (kind, outcome) async =>
        notices.add('$kind ${outcome?.id} ${outcome?.status}'),
  );

  Future<void> poll(ProgressReply next, {String? id}) {
    reply = next;
    active = id;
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

  test('a run ends once, with its own ending', () async {
    final studio = Studio()..endings['one'] = 'failed';
    await studio.poll(idle);
    await studio.poll(going(1), id: 'one');
    await studio.poll(going(2), id: 'one');
    await studio.poll(idle);
    await studio.poll(idle);
    expect(studio.notices, ['1', '2', 'image one failed']);
  });

  test('a job the page already took off the studio still ends', () async {
    final studio = Studio()..endings['older'] = 'failed';
    await studio.poll(going(1), id: 'one');
    await studio.poll(idle);
    expect(studio.notices, ['1', 'image null null']);
  });

  test(
    "another caller's private run ends this one, and shows nothing",
    () async {
      final studio = Studio()..endings['one'] = 'succeeded';
      await studio.poll(hidden);
      await studio.poll(going(7), id: 'one');
      await studio.poll(hidden);
      await studio.poll(hidden);
      expect(studio.notices, ['7', 'image one succeeded']);
    },
  );

  test('one run right after another gives a notice for each', () async {
    final studio = Studio()
      ..endings['one'] = 'succeeded'
      ..endings['two'] = 'cancelled';
    await studio.poll(going(7), id: 'one');
    await studio.poll(going(1), id: 'two');
    await studio.poll(idle);
    expect(studio.notices, [
      '7',
      'image one succeeded',
      '1',
      'image two cancelled',
    ]);
  });

  test('a second pass of one run is not a second run', () async {
    final studio = Studio()..endings['one'] = 'succeeded';
    await studio.poll(going(7), id: 'one');
    await studio.poll(going(1), id: 'one');
    await studio.poll(idle);
    expect(studio.notices, ['7', '1', 'image one succeeded']);
  });

  test('a slow pipe is not the end of a run', () async {
    final studio = Studio();
    await studio.poll(going(1), id: 'one');
    await studio.poll(failed);
    await studio.poll(going(2), id: 'one');
    expect(studio.notices, ['1', '2']);
  });

  test('a read that finishes after the page closed posts nothing', () async {
    final answer = Completer<ProgressReply>();
    final notices = <String>[];
    final watch = RunWatch(
      progress: () => answer.future,
      active: () async => 'one',
      outcome: (_) async => null,
      running: (_) async => notices.add('running'),
      ended: (_, _) async => notices.add('ended'),
    );
    final poll = watch.poll();
    watch.close();
    answer.complete(going(1));
    await poll;
    expect(notices, isEmpty);
  });
}
