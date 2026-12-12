import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/connection_recovery.dart';

void main() {
  testWidgets('pauses in background and recovers without leaving the page', (
    tester,
  ) async {
    var online = false;
    var probes = 0;
    var restarts = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionRecovery(
            probe: () async {
              probes++;
              return online;
            },
            restart: () async {
              restarts++;
            },
            reconnecting: 'Reconnecting',
            offline: 'Offline',
            retry: 'Retry',
            leave: 'Leave',
          ),
        ),
      ),
    );
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    final pausedCount = probes;
    await tester.pump(const Duration(minutes: 2));
    expect(probes, pausedCount);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    for (var i = 0; i < 15; i++) {
      await tester.pump(const Duration(seconds: 20));
    }
    expect(find.text('Retry'), findsOneWidget);
    expect(restarts, 2);
    online = true;
    await tester.tap(find.text('Retry'));
    await tester.pump(Duration.zero);
    await tester.pump(Duration.zero);
    expect(find.text('Offline'), findsNothing);
    expect(restarts, 2);
    await tester.pumpWidget(const SizedBox());
  });
  testWidgets('ignores a late background miss and checks on resume', (
    tester,
  ) async {
    final pending = Completer<bool>();
    var calls = 0;
    var restarts = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionRecovery(
            probe: () => ++calls == 1 ? pending.future : Future.value(true),
            restart: () async {
              restarts++;
            },
            reconnecting: 'Reconnecting',
            offline: 'Offline',
            retry: 'Retry',
            leave: 'Leave',
          ),
        ),
      ),
    );
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(seconds: 15));
    expect(calls, 1);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(Duration.zero);
    expect(calls, 1);
    pending.complete(false);
    await tester.pump(Duration.zero);
    await tester.pump(Duration.zero);
    expect(calls, 2);
    expect(restarts, 0);
    expect(find.text('Reconnecting'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
  testWidgets('Leave hands the outage to its owner instead of popping', (
    tester,
  ) async {
    var leaves = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionRecovery(
            probe: () async => false,
            restart: () async {},
            reconnecting: 'Reconnecting',
            offline: 'Offline',
            retry: 'Retry',
            leave: 'Leave',
            onLeave: () => leaves++,
          ),
        ),
      ),
    );
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    for (var i = 0; i < 15; i++) {
      await tester.pump(const Duration(seconds: 20));
    }
    await tester.tap(find.text('Leave'));
    await tester.pump();
    expect(leaves, 1);
    // The studio page stays; the home screen decides what to show next.
    expect(find.text('Offline'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
  Future<void> mountRecovery(
    WidgetTester tester,
    Future<bool> Function() probe,
    List<StudioReach> heard,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionRecovery(
            probe: probe,
            restart: () async {},
            reconnecting: 'Reconnecting',
            offline: 'Offline',
            retry: 'Retry',
            leave: 'Leave',
            onState: heard.add,
          ),
        ),
      ),
    );
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  }

  // Each probe after the first miss runs within 20 s.
  Future<void> exhaust(WidgetTester tester) async {
    for (var i = 0; i < 15; i++) {
      await tester.pump(const Duration(seconds: 20));
    }
  }

  testWidgets('the owner hears the state the banner shows', (tester) async {
    var online = false;
    final heard = <StudioReach>[];
    await mountRecovery(tester, () async => online, heard);
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('Reconnecting'), findsNothing);
    expect(heard, isEmpty);
    for (var i = 0; i < 3 && heard.isEmpty; i++) {
      await tester.pump(const Duration(seconds: 15));
    }
    expect(find.text('Reconnecting'), findsOneWidget);
    expect(heard, [StudioReach.reconnecting]);
    online = true;
    await tester.pump(const Duration(seconds: 20));
    await tester.pump(Duration.zero);
    expect(find.text('Reconnecting'), findsNothing);
    expect(heard, [StudioReach.reconnecting, StudioReach.reachable]);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('the owner hears when recovery gives up', (tester) async {
    final heard = <StudioReach>[];
    await mountRecovery(tester, () async => false, heard);
    await exhaust(tester);
    expect(find.text('Offline'), findsOneWidget);
    expect(heard, [StudioReach.reconnecting, StudioReach.unreachable]);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('Retry says reconnecting until a probe answers', (tester) async {
    final heard = <StudioReach>[];
    var answer = Completer<bool>()..complete(false);
    await mountRecovery(tester, () => answer.future, heard);
    await exhaust(tester);
    expect(heard.last, StudioReach.unreachable);
    answer = Completer<bool>();
    await tester.tap(find.text('Retry'));
    await tester.pump(const Duration(seconds: 4));
    expect(heard.last, StudioReach.reconnecting);
    expect(heard, isNot(contains(StudioReach.reachable)));
    answer.complete(true);
    await tester.pump(Duration.zero);
    await tester.pump(Duration.zero);
    expect(heard.last, StudioReach.reachable);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a failed Retry gives up again', (tester) async {
    final heard = <StudioReach>[];
    await mountRecovery(tester, () async => false, heard);
    await exhaust(tester);
    await tester.tap(find.text('Retry'));
    await tester.pump(Duration.zero);
    expect(heard.last, StudioReach.reconnecting);
    await exhaust(tester);
    expect(heard.last, StudioReach.unreachable);
    expect(heard, isNot(contains(StudioReach.reachable)));
    await tester.pumpWidget(const SizedBox());
  });
}
