import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/studio_page.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';

/// Records the native setup calls that opening the studio makes.
class _AndroidView extends Fake implements AndroidWebViewController {
  _AndroidView(this.steps);

  final List<String> steps;

  @override
  int get webViewIdentifier => 42;

  @override
  Future<void> setOnShowFileSelector(
    Future<List<String>> Function(FileSelectorParams params)?
    onShowFileSelector,
  ) async => steps.add('file selector');

  @override
  Future<void> setMediaPlaybackRequiresUserGesture(bool require) async =>
      steps.add('playback');
}

/// Android WebView draws a large grey play image over a clip until its first frame. The
/// app asks its native side to draw nothing there instead.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('open_imagine/webview');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  tearDown(() => messenger.setMockMethodCallHandler(channel, null));

  test('the native side receives the WebView to blank', () async {
    final calls = <MethodCall>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      return null;
    });

    await blankVideoPoster(42);

    expect(calls, hasLength(1));
    expect(calls.single.method, 'blankVideoPoster');
    expect(calls.single.arguments, {'webView': 42});
  });

  test('a native failure leaves the page to open', () async {
    messenger.setMockMethodCallHandler(channel, (call) async {
      throw PlatformException(code: 'no-webview');
    });

    await expectLater(blankVideoPoster(42), completes);
  });

  test('a build without the native side leaves the page to open', () async {
    await expectLater(blankVideoPoster(42), completes);
  });

  test('opening the studio blanks the poster before the first load', () async {
    final steps = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      steps.add('${call.method} ${call.arguments}');
      return null;
    });

    await openStudio(
      platform: _AndroidView(steps),
      pickFiles: (_) async => [],
      disableZoom: () async => steps.add('zoom'),
      load: () async => steps.add('load'),
    );

    expect(steps, [
      'file selector',
      'playback',
      'blankVideoPoster {webView: 42}',
      'zoom',
      'load',
    ]);
  });
}
