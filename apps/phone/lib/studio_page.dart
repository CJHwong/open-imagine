import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';

import 'l10n/app_localizations.dart';
import 'notifications.dart';
import 'incoming_download.dart';
import 'probe.dart';
import 'run_watch.dart';
import 'connection_recovery.dart';
import 'connection_sheet.dart';
import 'studio_inputs.dart';

PlatformWebViewWidgetCreationParams studioWebViewParameters(
  WebViewController controller,
) {
  final params = PlatformWebViewWidgetCreationParams(
    controller: controller.platform,
  );
  if (controller.platform is! AndroidWebViewController) return params;
  // Texture composition can leave page updates unpainted until another gesture.
  return AndroidWebViewWidgetCreationParams.fromPlatformWebViewWidgetCreationParams(
    params,
    displayWithHybridComposition: true,
  );
}

/// The studio fills the screen. The page is the only chrome: no address, no
/// back button and no reload button. The system back gesture closes what is open
/// on the page. With nothing open, it leaves the app.
/// Install what the page needs from this view, and say whether it worked.
///
/// The input bridge is a native capability: without it the page cannot attach a file or
/// take a recording, and a page that looks loaded and silently cannot is worse than one
/// that reports the failure. It is retried once, because the navigation can land a moment
/// before the document is ready. The style is presentation only, so it is best effort.
Future<bool> installPage({
  required Future<void> Function() inputs,
  required Future<void> Function() style,
}) async {
  for (var attempt = 0; attempt < 2; attempt++) {
    try {
      await inputs();
      break;
    } catch (_) {
      if (attempt == 1) return true;
    }
  }
  try {
    await style();
  } catch (_) {
    // The page still works without the insets.
  }
  return false;
}

const MethodChannel _webView = MethodChannel('open_imagine/webview');

/// Android WebView draws a large grey play image over a clip until its first frame or the
/// page's own poster arrives. The native side replaces that image with a blank one. The
/// image is presentation only, so a failure here never stops the page from opening.
Future<void> blankVideoPoster(int webViewIdentifier) async {
  try {
    await _webView.invokeMethod<void>('blankVideoPoster', {
      'webView': webViewIdentifier,
    });
  } on Object catch (error) {
    debugPrint('The WebView keeps its default video poster ($error).');
  }
}

/// Sets up the native view of `platform`, the controller's platform object, then loads the
/// studio. The poster call lands before the first load, so no clip on the first page shows
/// the WebView's grey play image.
Future<void> openStudio({
  required Object platform,
  required Future<List<String>> Function(FileSelectorParams params) pickFiles,
  required Future<void> Function() disableZoom,
  required Future<void> Function() load,
}) async {
  if (platform is AndroidWebViewController) {
    await platform.setOnShowFileSelector(pickFiles);
    await platform.setMediaPlaybackRequiresUserGesture(false);
    // The controller's constructor sends the plugin's chrome client without awaiting it.
    // The awaited calls above use the same messenger, so that client is in place and the
    // native side wraps it, not the WebView's default one.
    await blankVideoPoster(platform.webViewIdentifier);
  }
  await disableZoom();
  await load();
}

const MethodChannel _native = MethodChannel('open_imagine/native');

/// Puts the app behind the launcher and keeps it alive, as Android does with the first
/// screen of an app. Closing the activity would drop the page, the pipe and the place in
/// the gallery, and the next start would connect again.
Future<void> leaveApp() async {
  try {
    await _native.invokeMethod<void>('leave');
  } on Object catch (error) {
    debugPrint('The app closes instead of waiting behind ($error).');
    await SystemNavigator.pop();
  }
}

/// One press of Back. The page writes a history entry for each thing it opens: a sheet, a
/// window, the viewer, the Make place. While it has one, Back belongs to the page. A page
/// that is `covered` by an error answers nothing, so there Back leaves.
Future<void> pressBack({
  required bool covered,
  required Future<bool> Function() canGoBack,
  required Future<void> Function() goBack,
  required Future<void> Function() leave,
}) async {
  if (!covered && await canGoBack()) return goBack();
  await leave();
}

/// The colours of the page at its top and its bottom edge. The strips behind Android's status
/// and navigation bars take them, so a dark page has no light frame.
typedef PageBars = ({Color top, Color bottom});

/// Reads `bars #rrggbb #rrggbb`. Any other message is null.
PageBars? readBars(String message) {
  final found = RegExp(
    r'^bars #([0-9a-f]{6}) #([0-9a-f]{6})$',
  ).firstMatch(message);
  if (found == null) return null;
  Color colour(int group) =>
      Color(0xFF000000 | int.parse(found.group(group)!, radix: 16));
  return (top: colour(1), bottom: colour(2));
}

/// Light icons on a dark strip and dark icons on a light one.
SystemUiOverlayStyle barStyle(PageBars? bars) {
  Brightness icons(Color? strip) =>
      strip != null &&
          ThemeData.estimateBrightnessForColor(strip) == Brightness.dark
      ? Brightness.light
      : Brightness.dark;
  return SystemUiOverlayStyle.dark.copyWith(
    statusBarColor: Colors.transparent,
    statusBarIconBrightness: icons(bars?.top),
    systemNavigationBarColor: Colors.transparent,
    // Android lays its own light or dark sheet over the strip unless told not to.
    systemNavigationBarContrastEnforced: false,
    systemNavigationBarIconBrightness: icons(bars?.bottom),
  );
}

/// Why Android did not save a file, in the words of the app. Android's own message is English
/// and technical, so it goes to the log.
String saveProblem(AppLocalizations text, PlatformException error) {
  final size = error.details;
  if (error.code != 'no-space' || size is! int) return text.saveNotWritten;
  return text.saveNoSpace('${(size / (1024 * 1024)).ceil()}');
}

/// How long one load of the page may take before it counts as stuck.
const Duration pageLoadLimit = Duration(seconds: 20);

/// A load that neither finishes nor fails. One script stuck on a dead connection keeps the
/// WebView from reporting either, and the page stays undrawn with nothing to press. The
/// first stuck load reloads the page. The second shows the error and its Retry button.
class LoadWatchdog {
  LoadWatchdog({
    required this.reload,
    required this.giveUp,
    this.limit = pageLoadLimit,
  });

  final VoidCallback reload;
  final VoidCallback giveUp;
  final Duration limit;
  Timer? _timer;
  bool _reloaded = false;

  /// A load began. A second call restarts the limit.
  void started() {
    _timer?.cancel();
    _timer = Timer(limit, _expired);
  }

  /// The load ended, with the page or with an error the view already shows.
  void ended({required bool loaded}) {
    _timer?.cancel();
    _timer = null;
    if (loaded) _reloaded = false;
  }

  void dispose() => _timer?.cancel();

  void _expired() {
    _timer = null;
    if (_reloaded) {
      _reloaded = false;
      giveUp();
      return;
    }
    _reloaded = true;
    reload();
  }
}

// SafeArea keeps this view off the system bars, so the page must not inset them a second
// time.
const _safeAreaStyle =
    "(() => { const style = document.createElement('style');"
    "style.textContent = '*{-webkit-tap-highlight-color: transparent !important;}'"
    " + ':root{--safe-top:0px;--safe-right:0px;--safe-bottom:0px;--safe-left:0px;}';"
    "document.head.appendChild(style); })()";

/// Tells the studio page that it runs inside this app, and what the recovery
/// knows: reachable, reconnecting or unreachable. The page shows its "This phone" row in Settings > Phone only while
/// the flag is set, and the row's Options button posts to PhoneBridge, which
/// opens the native connection sheet. The page owns the row's words, so they
/// follow the page's language.
String phoneAppFlag(StudioReach reach) =>
    "document.documentElement.dataset.phoneApp = '${reach.name}';";

class StudioPage extends StatefulWidget {
  const StudioPage({
    super.key,
    required this.port,
    required this.restart,
    required this.pairingUri,
    this.others = const [],
  });

  final int port;
  final Future<void> Function() restart;
  final String pairingUri;

  /// The other saved studios the connection sheet offers.
  final List<SwitchTarget> others;

  @override
  State<StudioPage> createState() => _StudioPageState();
}

class _StudioPageState extends State<StudioPage> {
  static const MethodChannel _files = MethodChannel('open_imagine/files');

  late final WebViewController _controller;
  late final StudioInputs _inputs;
  IncomingDownload? _download;
  bool _loading = true;
  // The page makes its jobs private, and only a caller with this key may see them.
  String? _key;
  late final RunWatch _runs = RunWatch(
    progress: () => readProgress(widget.port, key: _key),
    active: () => readActive(widget.port, key: _key),
    operation: (id) => readOperation(widget.port, id, key: _key),
    running: RunNotifications.running,
    ended: RunNotifications.ended,
  );
  String? _error;
  PageBars? _bars;
  Timer? _progress;
  late final LoadWatchdog _watchdog;
  // The recovery banner's state, which the sheet and the page's Settings row repeat.
  final ValueNotifier<StudioReach> _reach = ValueNotifier(
    StudioReach.reachable,
  );
  final ConnectionSheetDoor _sheet = ConnectionSheetDoor();

  String get _origin => 'http://127.0.0.1:${widget.port}';

  @override
  void initState() {
    super.initState();
    _watchdog = LoadWatchdog(
      reload: () {
        if (kDebugMode) {
          debugPrint('The studio page load stalled; reloading it.');
        }
        unawaited(_controller.reload());
      },
      giveUp: () {
        if (!mounted) return;
        setState(() {
          _loading = false;
          _error = AppLocalizations.of(context).couldNotReach;
        });
      },
    );
    _inputs = StudioInputs(
      origin: _origin,
      currentUrl: () => _controller.currentUrl(),
      runJavaScript: (script) => _controller.runJavaScript(script),
      onError: (_) {
        if (mounted) _notify(AppLocalizations.of(context).inputUnavailable);
      },
    );
    _controller =
        WebViewController(
            onPermissionRequest: (request) async {
              if (await _inputs.allowMicrophone(request.types)) {
                await request.grant();
              } else {
                await request.deny();
                if (mounted) {
                  _notify(AppLocalizations.of(context).microphoneDenied);
                }
              }
            },
          )
          ..setJavaScriptMode(JavaScriptMode.unrestricted)
          ..setBackgroundColor(const Color(0xFF101413))
          ..addJavaScriptChannel(
            'StudioInputsBridge',
            onMessageReceived: (message) => _inputs.receive(message.message),
          )
          ..addJavaScriptChannel(
            'StudioBridge',
            onMessageReceived: (message) {
              _receive(message.message);
            },
          )
          ..addJavaScriptChannel(
            'PhoneBridge',
            onMessageReceived: (message) {
              if (message.message == 'connection') _showConnection();
              _key = readKey(message.message) ?? _key;
              final ending = readEnding(message.message);
              if (ending != null) _runs.tell(ending);
              final bars = readBars(message.message);
              if (bars != null && mounted) setState(() => _bars = bars);
            },
          )
          ..setNavigationDelegate(
            NavigationDelegate(
              onPageStarted: (_) {
                _watchdog.started();
                _inputs.navigationStarted();
                if (mounted) {
                  setState(() {
                    _loading = true;
                    _error = null;
                  });
                }
              },
              onPageFinished: (_) async {
                _watchdog.ended(loaded: true);
                final failed = await installPage(
                  inputs: _inputs.install,
                  style: () => _controller.runJavaScript(_safeAreaStyle),
                );
                if (!mounted) return;
                setState(() {
                  _loading = false;
                  _error = failed
                      ? AppLocalizations.of(context).pageSetupFailed
                      : null;
                });
                unawaited(_tellPage(phoneAppFlag(_reach.value)));
              },
              onWebResourceError: (error) {
                if (error.isForMainFrame ?? true) {
                  _watchdog.ended(loaded: false);
                  if (mounted) {
                    setState(() {
                      _loading = false;
                      _error = AppLocalizations.of(context).couldNotReach;
                    });
                  }
                }
              },
              onNavigationRequest: (request) {
                // The page is local. A link elsewhere opens nothing here.
                return _inputs.allowsUrl(request.url) ||
                        request.url.startsWith('about:')
                    ? NavigationDecision.navigate
                    : NavigationDecision.prevent;
              },
            ),
          );
    unawaited(_open());
    // Android can suspend the WebView while a run continues on the Mac.
    _progress = Timer.periodic(const Duration(seconds: 1), (_) => _runs.poll());
  }

  Future<void> _tellPage(String script) async {
    try {
      await _controller.runJavaScript(script);
    } on Object catch (error) {
      // The studio still works; only the Settings row stays hidden.
      debugPrint('The page did not take the app flag (${error.runtimeType}).');
    }
  }

  Future<void> _open() async {
    // Native setup and the load both fail with a PlatformException, and an unhandled
    // asynchronous error leaves the page on a spinner with nothing to press.
    try {
      await openStudio(
        platform: _controller.platform,
        pickFiles: _inputs.pickFiles,
        // The page keeps its own pinch zoom in the image viewer. Browser zoom
        // would scale the whole menu instead.
        disableZoom: () => _controller.enableZoom(false),
        load: () {
          // Armed before the request: a document that never answers starts no page either.
          _watchdog.started();
          return _controller.loadRequest(Uri.parse(_origin));
        },
      );
    } catch (error) {
      _watchdog.ended(loaded: false);
      if (!mounted) return;
      if (kDebugMode) debugPrint('Opening the studio failed: $error');
      setState(() {
        _loading = false;
        _error = AppLocalizations.of(context).couldNotReach;
      });
    }
  }

  Future<void> _receive(String message) async {
    final payload = jsonDecode(message) as Map<String, dynamic>;
    final l10n = AppLocalizations.of(context);
    final kind = payload['kind'];
    if (kind == 'begin') {
      _download = IncomingDownload.begin(payload);
    } else if (kind == 'chunk') {
      final download = _download;
      if (download == null || !download.owns(payload['id'])) return;
      if (!download.add(base64Decode(payload['data'] as String))) {
        // The transfer is dropped whole, and its remaining chunks are ignored until
        // the next begin.
        _download = null;
        _notify(download.failed(l10n, l10n.saveTooLarge));
      }
    } else if (kind == 'end') {
      final download = _download;
      if (download == null || !download.owns(payload['id'])) return;
      _download = null;
      final bytes = download.finish();
      if (bytes == null) {
        _notify(download.failed(l10n, l10n.saveNotWhole));
        return;
      }
      try {
        await _files.invokeMethod<String>(download.share ? 'share' : 'save', {
          'name': download.name,
          'mime': download.mime,
          'bytes': bytes,
        });
        if (!download.share) _notify(l10n.saved(download.name));
      } on PlatformException catch (error) {
        debugPrint('The file was not saved (${error.message}).');
        _notify(download.failed(l10n, saveProblem(l10n, error)));
      }
    }
  }

  void _notify(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  void _showConnection() {
    // The bridge can deliver a message after the page has gone.
    if (!mounted) return;
    final text = AppLocalizations.of(context);
    unawaited(
      _sheet.show(
        context,
        state: _reach,
        copy: () async {
          await Clipboard.setData(ClipboardData(text: widget.pairingUri));
          _notify(text.connectionCodeCopied);
        },
        others: widget.others,
      ),
    );
  }

  @override
  void dispose() {
    _runs.close();
    _inputs.dispose();
    _progress?.cancel();
    _watchdog.dispose();
    _reach.dispose();
    unawaited(RunNotifications.clear());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final text = AppLocalizations.of(context);
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, result) async {
        if (didPop) return;
        await pressBack(
          covered: _error != null,
          canGoBack: _controller.canGoBack,
          goBack: _controller.goBack,
          leave: leaveApp,
        );
      },
      child: AnnotatedRegion<SystemUiOverlayStyle>(
        value: barStyle(_bars),
        child: Scaffold(
          backgroundColor: _bars?.bottom,
          // The page is inside the safe area, so its top strip is this bar.
          appBar: PreferredSize(
            preferredSize: Size.zero,
            child: ColoredBox(
              color: _bars?.top ?? Theme.of(context).scaffoldBackgroundColor,
              child: const SizedBox.expand(),
            ),
          ),
          body: SafeArea(
            child: Stack(
              children: [
                WebViewWidget.fromPlatformCreationParams(
                  params: studioWebViewParameters(_controller),
                ),
                if (_loading) const Center(child: CircularProgressIndicator()),
                if (_error != null)
                  Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          _error!,
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyLarge,
                        ),
                        const SizedBox(height: 12),
                        FilledButton(
                          onPressed: () {
                            setState(() {
                              _loading = true;
                              _error = null;
                            });
                            unawaited(_open());
                          },
                          child: Text(text.retry),
                        ),
                      ],
                    ),
                  ),
                ConnectionRecovery(
                  probe: () => probeStudio(
                    widget.port,
                    timeout: const Duration(seconds: 5),
                  ),
                  restart: widget.restart,
                  reconnecting: text.reconnecting,
                  offline: text.couldNotReach,
                  retry: text.retry,
                  leave: text.showOptions,
                  onLeave: () => Navigator.of(context).pop('offline'),
                  onState: (reach) {
                    _reach.value = reach;
                    unawaited(_tellPage(phoneAppFlag(reach)));
                  },
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
