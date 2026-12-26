import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/studio_page.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  const native = MethodChannel('open_imagine/native');

  Future<List<String>> press({
    required bool covered,
    required bool deep,
  }) async {
    final steps = <String>[];
    await pressBack(
      covered: covered,
      canGoBack: () async => deep,
      goBack: () async => steps.add('page'),
      leave: () async => steps.add('leave'),
    );
    return steps;
  }

  test('Back belongs to the page while something is open there', () async {
    expect(await press(covered: false, deep: true), ['page']);
  });

  test('Back leaves the app when nothing is open', () async {
    expect(await press(covered: false, deep: false), ['leave']);
  });

  test('Back leaves the app when an error covers the page', () async {
    expect(await press(covered: true, deep: true), ['leave']);
  });

  group('leaving', () {
    final calls = <String>[];
    setUp(() {
      calls.clear();
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        calls.add(call.method);
        return null;
      });
    });
    tearDown(() {
      messenger.setMockMethodCallHandler(native, null);
      messenger.setMockMethodCallHandler(SystemChannels.platform, null);
    });

    test('keeps the app alive behind the launcher', () async {
      messenger.setMockMethodCallHandler(native, (call) async {
        calls.add(call.method);
        return true;
      });
      await leaveApp();
      expect(calls, ['leave']);
    });

    test('closes the app when the native side cannot do that', () async {
      messenger.setMockMethodCallHandler(native, (call) async {
        throw PlatformException(code: 'no-activity');
      });
      await leaveApp();
      expect(calls, ['SystemNavigator.pop']);
    });
  });
}
