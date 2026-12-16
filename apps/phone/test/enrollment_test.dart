import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:open_imagine_phone/scanner.dart';
import 'package:open_imagine_phone/l10n/app_localizations.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/enrollment.dart';
import 'package:open_imagine_phone/pairing.dart';

void main() {
  const host = '192.168.1.2';
  final pin = 'ab' * 32;
  final token = 'Ab_9' * 10;
  String invite({String ip = host, String version = '2'}) =>
      'openimagine://pair?v=$version&host=$ip&port=18885&token=$token&pin=$pin';

  test('enrollment accepts only a pinned local invitation for this app', () {
    final valid = EnrollmentInvitation.parse(invite());
    expect(valid?.host, host);
    expect(valid?.port, 18885);
    for (final ip in [
      '127.0.0.1',
      '8.8.8.8',
      'example.com',
      '172.32.0.1',
      '::1',
    ]) {
      expect(EnrollmentInvitation.parse(invite(ip: ip)), isNull);
    }
    expect(EnrollmentInvitation.parse(invite(ip: '172.31.255.1')), isNotNull);
    expect(EnrollmentInvitation.parse(invite(version: '1')), isNull);
    expect(
      EnrollmentInvitation.parse(invite().replaceFirst(pin, 'missing')),
      isNull,
    );
    expect(
      EnrollmentInvitation.parse(
        invite().replaceFirst('openimagine:', 'other:'),
      ),
      isNull,
    );
    expect(EnrollmentInvitation.parse('${invite()}&port=123'), isNull);
  });
  test('malformed UTF-8 in a scanned or pasted code is refused', () {
    const malformed = 'openimagine://pair?v=2&token=%FF';
    expect(EnrollmentInvitation.parse(malformed), isNull);
    expect(Pairing.parse(malformed), isNull);
  });

  testWidgets(
    'the scanner passes a v2 invite to the same pairing flow as manual entry',
    (tester) async {
      String? scanned;
      await tester.pumpWidget(
        MaterialApp(
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: Builder(
            builder: (context) => TextButton(
              onPressed: () async {
                scanned = await Navigator.of(context).push<String>(
                  MaterialPageRoute(builder: (_) => const ScannerPage()),
                );
              },
              child: const Text('Scan'),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Scan'));
      await tester.pumpAndSettle();
      final scanner = tester.widget<MobileScanner>(find.byType(MobileScanner));
      scanner.onDetect!(
        BarcodeCapture(barcodes: [Barcode(rawValue: invite())]),
      );
      await tester.pumpAndSettle();
      expect(scanned, invite());
    },
  );

  test('the phone sends its own name, within the studio limits', () {
    expect(phoneLabel('Hoss Z Fold6'), 'Hoss Z Fold6');
    expect(phoneLabel('  SM-F9560  '), 'SM-F9560');
    expect(phoneLabel(null), 'Android phone');
    expect(phoneLabel(''), 'Android phone');
    expect(phoneLabel('tab\tname'), 'Android phone');
    expect(phoneLabel('x' * 81), 'Android phone');
    expect(phoneLabel('x' * 80), 'x' * 80);
  });

  test('the device name comes from the native channel, or a default', () async {
    const channel = MethodChannel('open_imagine/native');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    messenger.setMockMethodCallHandler(channel, (call) async {
      return call.method == 'deviceName' ? 'Galaxy Z Fold6' : null;
    });
    expect(await readDeviceName(), 'Galaxy Z Fold6');
    messenger.setMockMethodCallHandler(channel, (call) async {
      throw PlatformException(code: 'missing');
    });
    expect(await readDeviceName(), 'Android phone');
  });
}
