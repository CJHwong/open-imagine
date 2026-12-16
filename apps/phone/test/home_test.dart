import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/enrollment_page.dart';
import 'package:open_imagine_phone/home.dart';
import 'package:open_imagine_phone/l10n/app_localizations.dart';
import 'package:open_imagine_phone/pipe.dart';
import 'package:open_imagine_phone/studio_page.dart';

class PendingPipe implements PipeTransport {
  @override
  Future<String> deviceKey() async => 'a' * 64;

  final starts = <Completer<void>>[];
  int stops = 0;

  @override
  bool get running => false;
  @override
  String? get error => null;

  @override
  Future<void> start(String ticket, int port) {
    final pending = Completer<void>();
    starts.add(pending);
    return pending.future;
  }

  @override
  Future<void> stop() async {
    stops++;
  }

  @override
  Future<String?> endpointId(String ticket) async => 'a' * 64;

  @override
  Future<String?> refusal() async => null;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const notifications = MethodChannel(
    'dexterous.com/flutter/local_notifications',
  );
  late PendingPipe pipe;

  setUp(() {
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    pipe = PendingPipe();
    FlutterSecureStorage.setMockInitialValues({
      'pairing': 'openimagine://pair?v=1&ticket=endpoint${'a' * 56}&port=8897',
    });
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(notifications, (_) async => true);
  });

  Future<void> mount(
    WidgetTester tester,
    Future<bool> Function(int) probe,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: HomePage(
          transport: pipe,
          probe: probe,
          readHost: (_) async => null,
        ),
      ),
    );
    await tester.pump();
  }

  testWidgets('no pairing shows the onboarding screen', (tester) async {
    FlutterSecureStorage.setMockInitialValues({});
    await mount(tester, (_) async => true);
    await tester.pumpAndSettle();
    expect(find.text('Connect a studio'), findsOneWidget);
    expect(find.text('Scan the code'), findsOneWidget);
    expect(find.text('ON THE COMPUTER'), findsOneWidget);
    expect(pipe.starts, isEmpty);
  });

  testWidgets('Cancel stops a pending transport before the probe', (
    tester,
  ) async {
    var probes = 0;
    await mount(tester, (_) async {
      probes++;
      return true;
    });
    expect(pipe.starts, hasLength(1));
    await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
    await tester.pumpAndSettle();
    expect(find.text('Try again'), findsOneWidget);
    // The user cancelled: the studio was never asked, so nothing says it failed to answer.
    expect(find.text('Connection cancelled.'), findsOneWidget);
    expect(
      find.text('The saved pairing stays. Select Try again to connect.'),
      findsOneWidget,
    );
    expect(find.text('No answer arrived from the studio.'), findsNothing);
    expect(pipe.stops, 1);
    pipe.starts.single.complete();
    await tester.pumpAndSettle();
    expect(probes, 0);
    expect(find.byType(StudioPage), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a successful probe cannot reopen a cancelled connection', (
    tester,
  ) async {
    final probe = Completer<bool>();
    await mount(tester, (_) => probe.future);
    pipe.starts.single.complete();
    await tester.pump();
    await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
    await tester.pumpAndSettle();
    probe.complete(true);
    await tester.pumpAndSettle();
    expect(find.byType(StudioPage), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a cancelled failure adds no error or extra transport stop', (
    tester,
  ) async {
    final probe = Completer<bool>();
    await mount(tester, (_) => probe.future);
    pipe.starts.single.complete();
    await tester.pump();
    await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
    await tester.pumpAndSettle();
    probe.completeError(StateError('A late probe failure'));
    await tester.pumpAndSettle();
    expect(find.text('Try again'), findsOneWidget);
    expect(pipe.stops, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a cancelled attempt cannot clear the next attempt busy state', (
    tester,
  ) async {
    await mount(tester, (_) async => false);
    await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Try again'));
    await tester.pump();
    expect(pipe.starts, hasLength(2));
    pipe.starts.first.complete();
    await tester.pump();
    expect(find.text('Connecting'), findsOneWidget);
    expect(
      tester
          .widget<TextButton>(find.widgetWithText(TextButton, 'Cancel'))
          .onPressed,
      isNotNull,
    );
    await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
    pipe.starts.last.complete();
    await tester.pumpAndSettle();
    expect(find.text('Try again'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Remove on the error screen forgets the studio', (tester) async {
    await mount(tester, (_) async => false);
    pipe.starts.single.complete();
    await tester.pumpAndSettle();
    expect(find.text('Could not reach the studio.'), findsOneWidget);
    await tester.tap(find.widgetWithText(TextButton, 'Remove studio aaaaaaaa'));
    await tester.pumpAndSettle();
    expect(find.text('Connect a studio'), findsOneWidget);
    expect(await const FlutterSecureStorage().read(key: 'pairing'), isNull);
    expect(
      await const FlutterSecureStorage().read(key: 'studios'),
      contains('"entries":{}'),
    );
    expect(pipe.stops, greaterThanOrEqualTo(1));
  });

  testWidgets('a pasted link that is not a pairing says so', (tester) async {
    FlutterSecureStorage.setMockInitialValues({});
    await mount(tester, (_) async => true);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(OutlinedButton, 'Paste pairing link'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'https://example.com/');
    await tester.tap(find.text('Use link'));
    await tester.pumpAndSettle();
    expect(
      find.text('Enter a valid pairing link for this app.'),
      findsOneWidget,
    );
    expect(pipe.starts, isEmpty);
  });

  testWidgets('onboarding shows the device key for connect.allow', (
    tester,
  ) async {
    FlutterSecureStorage.setMockInitialValues({});
    await mount(tester, (_) async => true);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(TextButton, 'Device public key'));
    await tester.pumpAndSettle();
    expect(find.text('a' * 64), findsOneWidget);
  });

  testWidgets('the error screen shows the device key too', (tester) async {
    await mount(tester, (_) async => false);
    pipe.starts.single.complete();
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(TextButton, 'Device public key'));
    await tester.pumpAndSettle();
    expect(find.text('a' * 64), findsOneWidget);
  });

  for (final locale in const [Locale('en'), Locale('zh')]) {
    testWidgets('onboarding fits a 360 x 640 phone in $locale', (tester) async {
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      FlutterSecureStorage.setMockInitialValues({});
      await tester.pumpWidget(
        MaterialApp(
          locale: locale,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: HomePage(
            transport: pipe,
            probe: (_) async => true,
            readHost: (_) async => null,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.byType(TextButton), findsWidgets);
    });
  }

  testWidgets('Back from a scanned invite returns to the studio', (
    tester,
  ) async {
    const invite =
        'openimagine://pair?v=2&host=10.0.0.2&port=8443'
        '&token=tttttttttttttttttttttttttttttttt'
        '&pin=0000000000000000000000000000000000000000000000000000000000000000';
    await tester.pumpWidget(
      MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: HomePage(
          transport: pipe,
          probe: (_) async => true,
          readHost: (_) async => null,
          scanCode: (_) async => invite,
          studioPage: (pairing, restart, others) => Builder(
            builder: (studio) => Scaffold(
              body: TextButton(
                onPressed: () => Navigator.of(studio).pop('scan'),
                child: const Text('Studio stand-in'),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    pipe.starts.single.complete();
    await tester.pumpAndSettle();
    await tester.tap(find.text('Studio stand-in'));
    await tester.pumpAndSettle();
    expect(find.byType(EnrollmentPage), findsOneWidget);
    await tester.pageBack();
    // The reconnect spins until its transport starts, so nothing settles yet.
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    // Not a Connecting screen that waits for a Cancel: the app reconnects the
    // saved studio and shows it again, as a cancelled scan does.
    expect(pipe.starts, hasLength(2));
    pipe.starts.last.complete();
    await tester.pumpAndSettle();
    expect(find.text('Studio stand-in'), findsOneWidget);
    expect(find.text('Connecting'), findsNothing);
  });
}
