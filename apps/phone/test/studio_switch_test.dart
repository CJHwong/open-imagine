import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/home.dart';
import 'package:open_imagine_phone/l10n/app_localizations.dart';
import 'package:open_imagine_phone/pipe.dart';
import 'package:open_imagine_phone/studios.dart';

String ticketFor(String letter) => 'endpoint${letter * 56}';

String link(String letter) =>
    'openimagine://pair?v=1&ticket=${ticketFor(letter)}&port=8765';

/// A pipe that starts at once. Each studio letter decides what happens.
class FakePipe implements PipeTransport {
  final started = <String>[];
  String? refused;

  @override
  Future<String> deviceKey() async => 'a' * 64;
  @override
  bool get running => false;
  @override
  String? get error => null;

  /// A start code that makes the next start fail, as the native library does.
  int? startCode;

  @override
  Future<void> start(String ticket, int port) async {
    started.add(ticket);
    final code = startCode;
    if (code != null) throw PipeRefused(code);
  }

  @override
  Future<void> stop() async {}

  @override
  Future<String?> endpointId(String ticket) async {
    final letter = ticket.length > 8 ? ticket[8] : '';
    return RegExp(r'^[0-9a-f]$').hasMatch(letter) ? letter * 64 : null;
  }

  @override
  Future<String?> refusal() async => refused;

  String get letter => started.last[8];
}

/// HomePage over mock storage, a fake pipe and a plain studio page in place
/// of the WebView. The stand-in offers every action the real sheet offers.
class Harness {
  final pipe = FakePipe();

  /// Which studio letters answer through the pipe.
  final reachable = <String>{'a', 'b'};

  /// The host name each studio letter reports.
  final hosts = <String, String>{};
  String? nextScan;

  Widget app() => MaterialApp(
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    home: HomePage(
      transport: pipe,
      probe: (_) async => reachable.contains(pipe.letter),
      readHost: (_) async => hosts[pipe.letter],
      scanCode: (_) async => nextScan,
      studioPage: (pairing, restart, others) => Builder(
        builder: (page) => Scaffold(
          body: Column(
            children: [
              Text('studio ${pairing.ticket[8]} open'),
              for (final action in ['scan', 'disconnect'])
                TextButton(
                  onPressed: () => Navigator.of(page).pop(action),
                  child: Text('page $action'),
                ),
              for (final other in others)
                TextButton(
                  onPressed: () =>
                      Navigator.of(page).pop('switch:${other.endpoint}'),
                  child: Text('page switch ${other.label}'),
                ),
            ],
          ),
        ),
      ),
    ),
  );

  Future<void> start(WidgetTester tester) async {
    await tester.pumpWidget(app());
    await tester.pumpAndSettle();
  }

  Future<void> scan(WidgetTester tester, String letter) async {
    nextScan = link(letter);
    await tester.tap(find.text('page scan'));
    await tester.pumpAndSettle();
  }

  Future<Studios> saved() => StudioStore(endpointOf: pipe.endpointId).load();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const notifications = MethodChannel(
    'dexterous.com/flutter/local_notifications',
  );

  setUp(() {
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    FlutterSecureStorage.setMockInitialValues({
      StudioStore.legacyKey: link('a'),
    });
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(notifications, (_) async => true);
  });

  /// Studio A open, studio B paired and active.
  Future<Harness> twoStudios(WidgetTester tester) async {
    final harness = Harness();
    await harness.start(tester);
    expect(find.text('studio a open'), findsOneWidget);
    await harness.scan(tester, 'b');
    expect(find.text('studio b open'), findsOneWidget);
    return harness;
  }

  testWidgets('a second studio is saved beside the first, and both switch', (
    tester,
  ) async {
    final harness = await twoStudios(tester);
    var saved = await harness.saved();
    expect(saved.entries.keys, ['a' * 64, 'b' * 64]);
    expect(saved.active, 'b' * 64);

    await tester.tap(find.text('page switch studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect(find.text('studio a open'), findsOneWidget);
    saved = await harness.saved();
    expect(saved.active, 'a' * 64);
    expect(saved.entries, hasLength(2));

    await tester.tap(find.text('page switch studio bbbbbbbb'));
    await tester.pumpAndSettle();
    expect(find.text('studio b open'), findsOneWidget);
  });

  testWidgets('a new studio that does not answer is not saved', (tester) async {
    final harness = Harness()..reachable.remove('b');
    await harness.start(tester);
    await harness.scan(tester, 'b');
    expect(find.text('Return to studio aaaaaaaa'), findsOneWidget);
    // It was never saved, so there is nothing to remove.
    expect(find.textContaining('Remove '), findsNothing);
    final saved = await harness.saved();
    expect(saved.entries.keys, ['a' * 64]);
    expect(saved.active, 'a' * 64);

    await tester.tap(find.text('Return to studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect(find.text('studio a open'), findsOneWidget);
  });

  testWidgets(
    'a failed switch removes the failed studio, not the working one',
    (tester) async {
      final harness = await twoStudios(tester);
      harness.reachable.remove('a');
      await tester.tap(find.text('page switch studio aaaaaaaa'));
      await tester.pumpAndSettle();
      expect(find.text('Return to studio bbbbbbbb'), findsOneWidget);

      await tester.tap(find.text('Remove studio aaaaaaaa'));
      await tester.pumpAndSettle();
      final saved = await harness.saved();
      expect(saved.entries.keys, ['b' * 64]);
      expect(saved.active, 'b' * 64);
      // The phone goes back to the working studio, not to a dead end.
      expect(find.text('studio b open'), findsOneWidget);
    },
  );

  testWidgets('a saved studio that fails on launch can be removed', (
    tester,
  ) async {
    final harness = Harness()..reachable.remove('a');
    await harness.start(tester);
    expect(find.text('Try again'), findsOneWidget);
    await tester.tap(find.text('Remove studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect((await harness.saved()).entries, isEmpty);
    expect(find.text('Connect a studio'), findsOneWidget);
  });

  testWidgets('a removed phone is told so and keeps every studio', (
    tester,
  ) async {
    final harness = await twoStudios(tester);
    harness.reachable.remove('a');
    harness.pipe.refused = 'device not enrolled';
    await tester.tap(find.text('page switch studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect(find.text('This studio removed this phone.'), findsOneWidget);
    expect(find.text('Could not reach the studio.'), findsNothing);
    expect((await harness.saved()).entries, hasLength(2));
  });

  testWidgets('a studio is named by the host it reports', (tester) async {
    final harness = Harness()..hosts['b'] = 'Office-Mac.local';
    await harness.start(tester);
    await harness.scan(tester, 'b');
    expect((await harness.saved()).current!.name, 'Office-Mac');

    await tester.tap(find.text('page switch studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect(find.text('page switch Office-Mac (bbbbbbbb)'), findsOneWidget);

    // The name survives a restart, and a studio that stops sending one keeps it.
    harness.hosts.clear();
    await tester.pumpWidget(const SizedBox());
    final restarted = Harness();
    await restarted.start(tester);
    expect(find.text('page switch Office-Mac (bbbbbbbb)'), findsOneWidget);
  });

  testWidgets('removing the open studio offers the other saved ones', (
    tester,
  ) async {
    final harness = await twoStudios(tester);
    await tester.tap(find.text('page disconnect'));
    await tester.pumpAndSettle();
    expect(find.text('Connect a studio'), findsOneWidget);
    expect((await harness.saved()).entries.keys, ['a' * 64]);
    await tester.tap(find.text('Switch to studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect(find.text('studio a open'), findsOneWidget);
    expect((await harness.saved()).active, 'a' * 64);
  });

  testWidgets('a ticket the pipe cannot use keeps every saved studio', (
    tester,
  ) async {
    final harness = Harness()..pipe.startCode = -3;
    await harness.start(tester);
    expect(find.text('The saved ticket is no longer valid.'), findsOneWidget);
    expect(find.text('Remove studio aaaaaaaa'), findsOneWidget);
    expect((await harness.saved()).entries.keys, ['a' * 64]);
  });

  testWidgets(
    'a link whose ticket names no studio is refused and saves nothing',
    (tester) async {
      final harness = Harness();
      await harness.start(tester);
      final before = harness.pipe.started.length;
      await harness.scan(tester, 'z');
      expect(
        find.text('Enter a valid pairing link for this app.'),
        findsOneWidget,
      );
      expect(harness.pipe.started.length, before);
      expect((await harness.saved()).entries.keys, ['a' * 64]);
    },
  );
}
