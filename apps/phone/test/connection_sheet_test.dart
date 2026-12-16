import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/connection_recovery.dart';
import 'package:open_imagine_phone/connection_sheet.dart';
import 'package:open_imagine_phone/l10n/app_localizations.dart';

Widget localized(Widget home) => MaterialApp(
  localizationsDelegates: AppLocalizations.localizationsDelegates,
  supportedLocales: AppLocalizations.supportedLocales,
  home: home,
);

void main() {
  late List<String> actions;

  Future<void> mount(
    WidgetTester tester, {
    StudioReach state = StudioReach.reachable,
    List<SwitchTarget> others = const [],
  }) async {
    actions = [];
    await tester.pumpWidget(
      localized(
        Scaffold(
          body: ConnectionSheet(
            state: state,
            onScan: () => actions.add('scan'),
            onCopy: () => actions.add('copy'),
            onDisconnect: () => actions.add('disconnect'),
            others: others,
            onSwitch: (endpoint) => actions.add('switch:$endpoint'),
          ),
        ),
      ),
    );
  }

  testWidgets('the sheet claims no path it cannot see', (tester) async {
    await mount(tester);
    expect(find.text('Connected'), findsOneWidget);
    // iroh moves a connection between the direct path and the relay without
    // telling the app, so the sheet cannot say which one carries it.
    expect(find.textContaining('relay'), findsNothing);
  });

  testWidgets('each row runs its own action', (tester) async {
    await mount(tester);
    await tester.tap(find.text('Scan a new code'));
    await tester.tap(find.text('Copy connection code'));
    await tester.tap(find.text('Disconnect'));
    expect(actions, ['scan', 'copy', 'disconnect']);
  });

  testWidgets('each other saved studio has its own switch row', (tester) async {
    await mount(
      tester,
      others: const [
        SwitchTarget('b', 'Office-Mac (bbbbbbbb)'),
        SwitchTarget('c', 'studio cccccccc'),
      ],
    );
    await tester.tap(find.text('Switch to studio cccccccc'));
    await tester.tap(find.text('Switch to Office-Mac (bbbbbbbb)'));
    expect(actions, ['switch:c', 'switch:b']);
  });

  testWidgets('one studio shows no switch row', (tester) async {
    await mount(tester);
    expect(find.textContaining('Switch to'), findsNothing);
  });

  testWidgets('the sheet says Reconnecting while the studio does not answer', (
    tester,
  ) async {
    await mount(tester, state: StudioReach.reconnecting);
    expect(find.text('Reconnecting…'), findsOneWidget);
    expect(find.text('Connected'), findsNothing);
  });

  testWidgets('the sheet says when recovery gave up', (tester) async {
    await mount(tester, state: StudioReach.unreachable);
    expect(find.text('Could not reach the studio.'), findsOneWidget);
    expect(find.text('Reconnecting…'), findsNothing);
  });

  group('the door', () {
    late ConnectionSheetDoor door;
    String? left;

    // A stand-in for the studio page: the bridge calls show on it.
    Future<void> openStudio(WidgetTester tester) async {
      door = ConnectionSheetDoor();
      left = null;
      await tester.pumpWidget(
        localized(
          Builder(
            builder: (home) => Scaffold(
              body: TextButton(
                onPressed: () async {
                  left = await Navigator.of(home).push<String>(
                    MaterialPageRoute(
                      builder: (studio) => Scaffold(
                        body: TextButton(
                          onPressed: () => door.show(
                            studio,
                            state: ValueNotifier(StudioReach.reachable),
                            copy: () async {},
                            others: const [
                              SwitchTarget('b', 'spark (bbbbbbbb)'),
                            ],
                          ),
                          child: const Text('bridge'),
                        ),
                      ),
                    ),
                  );
                },
                child: const Text('open studio'),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('open studio'));
      await tester.pumpAndSettle();
    }

    testWidgets('a second bridge message opens no second sheet', (
      tester,
    ) async {
      await openStudio(tester);
      await tester.tap(find.text('bridge'));
      await tester.pump();
      // The sheet covers the page; the bridge still delivers a message.
      final studio = tester.element(find.text('bridge', skipOffstage: false));
      door.show(
        studio,
        state: ValueNotifier(StudioReach.reachable),
        copy: () async {},
      );
      await tester.pumpAndSettle();
      expect(find.byType(ConnectionSheet), findsOneWidget);
      await tester.tap(find.text('Scan a new code'));
      await tester.pumpAndSettle();
      expect(left, 'scan');
      expect(find.text('open studio'), findsOneWidget);
    });

    testWidgets('a switch leaves the studio page with the target', (
      tester,
    ) async {
      await openStudio(tester);
      await tester.tap(find.text('bridge'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Switch to spark (bbbbbbbb)'));
      await tester.pumpAndSettle();
      expect(left, 'switch:b');
      expect(find.text('open studio'), findsOneWidget);
    });

    testWidgets('a page that has gone opens nothing', (tester) async {
      await openStudio(tester);
      final studio = tester.element(find.text('bridge'));
      Navigator.of(studio).pop();
      await tester.pumpAndSettle();
      door.show(
        studio,
        state: ValueNotifier(StudioReach.reachable),
        copy: () async {},
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.byType(ConnectionSheet), findsNothing);
    });
  });
}
