import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'connection_sheet.dart';
import 'l10n/app_localizations.dart';
import 'notifications.dart';
import 'enrollment.dart';
import 'enrollment_page.dart';
import 'pairing.dart';
import 'pipe.dart';
import 'probe.dart';
import 'scanner.dart';
import 'studio_page.dart';
import 'studios.dart';

class HomePage extends StatefulWidget {
  const HomePage({
    super.key,
    this.transport,
    this.probe,
    this.readHost,
    this.scanCode,
    this.studioPage,
  });

  final PipeTransport? transport;
  final Future<bool> Function(int)? probe;

  /// Reads the host name the studio reports. Tests replace it.
  final Future<String?> Function(int port)? readHost;

  /// Tests replace the camera and the WebView, which do not run under
  /// flutter test. The app leaves both null.
  final Future<String?> Function(BuildContext context)? scanCode;
  final Widget Function(
    Pairing pairing,
    Future<void> Function() restart,
    List<SwitchTarget> others,
  )?
  studioPage;

  @override
  State<HomePage> createState() => _HomePageState();
}

/// The studio refused this phone: it is not on the studio's list any more.
class _Removed implements Exception {
  const _Removed();
}

/// The link names no studio this pipe can reach.
class _InvalidLink implements Exception {
  const _InvalidLink();
}

class _HomePageState extends State<HomePage> {
  late final PipeTransport _pipe = widget.transport ?? FFIPipeTransport();
  late final StudioStore _store = StudioStore(endpointOf: _pipe.endpointId);
  int _connectionVersion = 0;
  Studios _studios = const Studios();

  /// The pairing being opened, or the last one that failed.
  Pairing? _attempt;

  /// The working studio kept after another studio failed.
  SavedStudio? _fallback;
  bool _loading = true;
  bool _busy = false;
  bool _connected = false;
  String _problem = '';
  String _detail = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    Studios studios;
    var unreadable = false;
    try {
      studios = await _store.load();
    } on Object catch (error) {
      if (kDebugMode) debugPrint('Saved studios unreadable: $error');
      studios = const Studios();
      unreadable = true;
    }
    if (!mounted) return;
    final text = AppLocalizations.of(context);
    setState(() {
      _studios = studios;
      _loading = false;
      if (unreadable) _problem = text.ticketInvalid;
    });
    final current = studios.current;
    if (current != null) await _connect(current.pairing, open: true);
  }

  Future<bool> _reachable(Pairing pairing) =>
      (widget.probe ?? probeStudio)(pairing.port);

  bool _current(int version) => mounted && version == _connectionVersion;

  String _label(SavedStudio studio, AppLocalizations text) =>
      studio.label(text.studioUnnamed);

  /// Open [pairing]. A new studio is saved, and made the active one, only
  /// after it answers. Until then the previous studio stays saved and active.
  Future<void> _connect(Pairing pairing, {bool open = false}) async {
    final version = ++_connectionVersion;
    final text = AppLocalizations.of(context);
    final previous = _studios.current;
    // A pairing is the first moment this app has a studio worth a notice about.
    unawaited(RunNotifications.requestPermission());
    setState(() {
      _attempt = pairing;
      _busy = true;
      _connected = false;
      _problem = '';
      _detail = '';
    });
    try {
      final studio = await _establish(pairing, version);
      if (studio == null || !_current(version)) return;
      final saved = await _store.commit(_studios, studio);
      if (!_current(version)) return;
      setState(() {
        _studios = saved;
        _fallback = null;
        _connected = true;
      });
      if (open) await _pushStudio(studio);
    } on Object catch (error) {
      if (!_current(version)) return;
      if (kDebugMode) debugPrint('Connect failed: $error');
      await _pipe.stop();
      if (!_current(version)) return;
      _showFailure(pairing, previous, error, text);
    } finally {
      if (_current(version)) setState(() => _busy = false);
    }
  }

  /// Start the pipe and wait for the studio. Returns the studio to save, or
  /// null when a newer attempt replaced this one.
  Future<SavedStudio?> _establish(Pairing pairing, int version) async {
    final endpoint = await _pipe.endpointId(pairing.ticket);
    if (endpoint == null) throw const _InvalidLink();
    await _pipe.start(pairing.ticket, pairing.port);
    if (!_current(version)) return null;
    final reachable = await _reachable(pairing);
    if (!_current(version)) return null;
    if (!reachable) {
      if (await _pipe.refusal() != null) throw const _Removed();
      throw StateError('The studio did not answer.');
    }
    final host = await (widget.readHost ?? readStudioHost)(pairing.port);
    if (!_current(version)) return null;
    return SavedStudio(
      endpoint: endpoint,
      pairing: pairing,
      name: hostLabel(host) ?? _studios.entries[endpoint]?.name,
    );
  }

  /// Say why [pairing] failed. Nothing saved is deleted here: a refused or
  /// unusable studio stays until the person removes it.
  void _showFailure(
    Pairing pairing,
    SavedStudio? previous,
    Object error,
    AppLocalizations text,
  ) {
    final (problem, detail) = switch (error) {
      _Removed() => (text.studioRemovedPhone, text.studioRemovedDetail),
      _InvalidLink() => (text.invalidPairLink, ''),
      PipeRefused(permanent: true) => (text.ticketInvalid, ''),
      StateError() => (text.couldNotReach, text.pageNoAnswer),
      _ => (text.couldNotReach, text.noAnswer),
    };
    final kept = previous != null && previous.pairing.ticket != pairing.ticket
        ? previous
        : null;
    setState(() {
      _connected = false;
      _fallback = kept;
      _problem = problem;
      _detail = detail;
    });
  }

  Future<void> _pushStudio(SavedStudio studio) async {
    if (!mounted) return;
    final text = AppLocalizations.of(context);
    final others = [
      for (final other in _studios.others())
        SwitchTarget(other.endpoint, _label(other, text)),
    ];
    final pairing = studio.pairing;
    final action = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) {
          Future<void> restart() => _pipe.start(pairing.ticket, pairing.port);
          return widget.studioPage?.call(pairing, restart, others) ??
              StudioPage(
                port: pairing.port,
                restart: restart,
                pairingUri: pairing.toUri(),
                others: others,
              );
        },
      ),
    );
    if (!mounted) return;
    if (action == 'scan') {
      await _scan(resume: pairing);
    } else if (action == 'disconnect') {
      await _forget(studio.endpoint);
    } else if (action != null && action.startsWith('switch:')) {
      await _open(action.substring('switch:'.length));
    } else if (action == 'offline' || action == null) {
      await _lost();
    }
  }

  Future<void> _open(String endpoint) async {
    final studio = _studios.entries[endpoint];
    if (studio == null) return;
    await _connect(studio.pairing, open: true);
  }

  Future<void> _lost() async {
    await _pipe.stop();
    if (!mounted) return;
    final text = AppLocalizations.of(context);
    // A dropped connection is not a lost studio. Keep the pairing so the next
    // launch can reconnect.
    setState(() {
      _connected = false;
      _problem = text.connectionEnded;
      _detail = text.connectionEndedDetail;
    });
  }

  Future<void> _cancel() async {
    _connectionVersion++;
    await _pipe.stop();
    if (!mounted) return;
    final text = AppLocalizations.of(context);
    setState(() {
      _busy = false;
      _connected = false;
      _problem = text.connectionCancelled;
      _detail = text.cancelledDetail;
    });
  }

  Future<String?> _openScanner(BuildContext context) => Navigator.of(
    context,
  ).push<String>(MaterialPageRoute(builder: (_) => const ScannerPage()));

  Future<void> _scan({Pairing? resume}) async {
    final raw = await (widget.scanCode ?? _openScanner)(context);
    if (!mounted) return;
    if (raw != null && await _acceptCode(raw)) return;
    // No code, or the user left the enrollment page: go back to the studio
    // they came from.
    if (mounted && resume != null) await _connect(resume, open: true);
  }

  Future<void> _paste() async {
    final text = AppLocalizations.of(context);
    var value = '';
    final raw = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(text.pastePairLink),
        content: TextField(
          autofocus: true,
          autocorrect: false,
          enableSuggestions: false,
          onChanged: (input) => value = input,
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: Text(MaterialLocalizations.of(context).cancelButtonLabel),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, value),
            child: Text(text.usePairLink),
          ),
        ],
      ),
    );
    if (mounted && raw != null) await _acceptCode(raw);
  }

  /// Returns false when the user left the enrollment page without a pairing.
  /// Nothing is saved here: [_connect] saves the studio once it answers.
  Future<bool> _acceptCode(String raw) async {
    Pairing? pairing = Pairing.parse(raw);
    if (pairing == null) {
      final invite = EnrollmentInvitation.parse(raw);
      if (invite == null) {
        final text = AppLocalizations.of(context);
        setState(() {
          _problem = text.invalidPairLink;
          _detail = '';
          _connected = false;
          _busy = false;
        });
        return true;
      }
      pairing = await Navigator.of(context).push<Pairing>(
        MaterialPageRoute(
          builder: (_) =>
              EnrollmentPage(invite: invite, deviceKey: _pipe.deviceKey),
        ),
      );
    }
    if (!mounted) return true;
    if (pairing == null) {
      // The studio page is gone, so this screen no longer shows a live connection.
      setState(() => _connected = false);
      return false;
    }
    await _connect(pairing, open: true);
    return true;
  }

  /// Forget [endpoint] only. Other saved studios stay. After a failed switch
  /// the active studio is still the working one, so the caller names the
  /// studio to forget, and the phone then goes back to the working one.
  Future<void> _forget(String endpoint) async {
    _connectionVersion++;
    setState(() {
      _attempt = null;
      _fallback = null;
      _busy = false;
      _connected = false;
      _problem = '';
      _detail = '';
    });
    await _pipe.stop();
    final next = await _store.remove(_studios, endpoint);
    if (!mounted) return;
    setState(() => _studios = next);
    final working = next.current;
    if (working != null) await _connect(working.pairing, open: true);
  }

  // An operator who enrolls a phone in connect.allow, instead of pairing it from
  // the page, reads the phone's key here.
  Future<void> _showDeviceKey() async {
    final text = AppLocalizations.of(context);
    String message;
    try {
      message = await _pipe.deviceKey();
    } on Object catch (error) {
      debugPrint('Could not derive the device public key: $error');
      message = text.deviceKeyUnavailable;
    }
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(text.deviceKey),
        content: SelectableText(message),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(MaterialLocalizations.of(context).closeButtonLabel),
          ),
        ],
      ),
    );
  }

  Widget _deviceKeyButton(AppLocalizations text) {
    return TextButton(
      onPressed: _busy ? null : _showDeviceKey,
      child: Text(text.deviceKey),
    );
  }

  @override
  void dispose() {
    _connectionVersion++;
    _pipe.stop();
    super.dispose();
  }

  Widget _brand(ThemeData theme) {
    return Row(
      children: [
        Image.asset('assets/logo.png', width: 26, height: 26),
        const SizedBox(width: 10),
        Text(
          'OPEN IMAGINE',
          style: theme.textTheme.bodySmall?.copyWith(
            letterSpacing: 2.4,
            fontWeight: FontWeight.w600,
          ),
        ),
      ],
    );
  }

  Widget _scaffold(ThemeData theme, Widget child) {
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(24, 24, 24, 20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _brand(theme),
              const SizedBox(height: 28),
              Expanded(child: child),
            ],
          ),
        ),
      ),
    );
  }

  Widget _onboarding(ThemeData theme, AppLocalizations text) {
    return _scaffold(
      theme,
      Column(
        children: [
          Expanded(
            child: Center(
              // Each saved studio adds a button, so the column scrolls.
              child: SingleChildScrollView(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 380),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        text.connectAStudio,
                        style: theme.textTheme.headlineMedium,
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 12),
                      Text(
                        _problem.isNotEmpty ? _problem : text.scanHint,
                        style: theme.textTheme.bodyLarge?.copyWith(
                          color: _ink2,
                        ),
                        textAlign: TextAlign.center,
                      ),
                      if (_detail.isNotEmpty) ...[
                        const SizedBox(height: 8),
                        Text(
                          _detail,
                          style: theme.textTheme.bodySmall,
                          textAlign: TextAlign.center,
                        ),
                      ],
                      const SizedBox(height: 28),
                      FilledButton.icon(
                        onPressed: _busy ? null : () => _scan(),
                        icon: const Icon(Icons.qr_code_2, size: 20),
                        label: Text(text.scanTheCode),
                      ),
                      const SizedBox(height: 10),
                      OutlinedButton(
                        onPressed: _busy ? null : _paste,
                        child: Text(text.pastePairLink),
                      ),
                      for (final saved in _studios.entries.values)
                        TextButton(
                          onPressed: _busy ? null : () => _open(saved.endpoint),
                          child: Text(text.switchTo(_label(saved, text))),
                        ),
                      _deviceKeyButton(text),
                    ],
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: 20),
          _stepsCard(theme, text),
        ],
      ),
    );
  }

  Widget _stepsCard(ThemeData theme, AppLocalizations text) {
    Widget step(String number, String label) {
      return Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 18,
              height: 18,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                border: Border.all(color: _line),
              ),
              child: Text(
                number,
                style: theme.textTheme.bodySmall?.copyWith(fontSize: 10),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(child: Text(label, style: theme.textTheme.bodySmall)),
          ],
        ),
      );
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 14),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border.all(color: _line),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            text.onTheComputer,
            style: theme.textTheme.bodySmall?.copyWith(
              fontSize: 10,
              letterSpacing: 1.1,
              fontWeight: FontWeight.w600,
            ),
          ),
          step('1', text.stepOpenSettings),
          step('2', text.stepTurnOnAccess),
          step('3', text.stepScanCode),
        ],
      ),
    );
  }

  Widget _connecting(ThemeData theme, AppLocalizations text) {
    return _scaffold(
      theme,
      Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(
              width: 34,
              height: 34,
              child: CircularProgressIndicator(strokeWidth: 2, color: _green),
            ),
            const SizedBox(height: 24),
            Text(text.connecting, style: theme.textTheme.bodyLarge),
            const SizedBox(height: 8),
            Text(
              text.connectingHint,
              style: theme.textTheme.bodySmall,
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 16),
            TextButton(onPressed: _cancel, child: Text(text.cancel)),
          ],
        ),
      ),
    );
  }

  Widget _checklist(ThemeData theme, AppLocalizations text) {
    Widget check(String label) {
      return Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Row(
          children: [
            Container(
              width: 14,
              height: 14,
              decoration: BoxDecoration(
                border: Border.all(color: _line),
                borderRadius: BorderRadius.circular(3),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(child: Text(label, style: theme.textTheme.bodySmall)),
          ],
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          text.check,
          style: theme.textTheme.bodySmall?.copyWith(
            fontSize: 10,
            letterSpacing: 1.1,
            fontWeight: FontWeight.w600,
          ),
        ),
        check(text.checkStudioAwake),
        check(text.checkPhoneAccess),
        check(text.checkNetwork),
      ],
    );
  }

  /// Every way out of a failed connection, the most likely first. Remove
  /// names the studio that failed, never the working one kept as a fallback.
  List<Widget> _recoveryActions(AppLocalizations text) {
    final fallback = _fallback;
    final attempt = _attempt;
    final failed = _studios.reachedBy(attempt);
    final others = _studios.others().where(
      (saved) => saved.endpoint != fallback?.endpoint,
    );
    return [
      if (fallback != null)
        FilledButton(
          onPressed: _busy ? null : () => _open(fallback.endpoint),
          child: Text(text.returnTo(_label(fallback, text))),
        )
      else
        FilledButton(
          onPressed: _busy || attempt == null
              ? null
              : () => _connect(attempt, open: true),
          child: Text(text.retry),
        ),
      const SizedBox(height: 10),
      OutlinedButton(
        onPressed: _busy ? null : () => _scan(),
        child: Text(text.scanNewCode),
      ),
      for (final saved in others)
        TextButton(
          onPressed: _busy ? null : () => _open(saved.endpoint),
          child: Text(text.switchTo(_label(saved, text))),
        ),
      if (failed != null)
        TextButton(
          onPressed: _busy ? null : () => _forget(failed.endpoint),
          child: Text(text.removeStudio(_label(failed, text))),
        ),
    ];
  }

  Widget _errorView(ThemeData theme, AppLocalizations text) {
    return _scaffold(
      theme,
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(
            child: Center(
              child: SingleChildScrollView(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Align(
                      alignment: Alignment.centerLeft,
                      child: Icon(Icons.error_outline, size: 42, color: _amber),
                    ),
                    const SizedBox(height: 16),
                    Text(
                      _problem.isEmpty ? text.couldNotReach : _problem,
                      style: theme.textTheme.headlineMedium?.copyWith(
                        fontSize: 26,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 10,
                      ),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        border: Border.all(color: _line),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        _detail.isEmpty ? text.noAnswer : _detail,
                        style: theme.textTheme.bodySmall,
                      ),
                    ),
                    const SizedBox(height: 20),
                    ..._recoveryActions(text),
                    _deviceKeyButton(text),
                  ],
                ),
              ),
            ),
          ),
          const SizedBox(height: 16),
          _checklist(theme, text),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final text = AppLocalizations.of(context);
    if (_loading) {
      return Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(24, 24, 24, 20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [_brand(theme)],
            ),
          ),
        ),
      );
    }
    if (_studios.current == null && _attempt == null) {
      return _onboarding(theme, text);
    }
    if (_busy || _connected) return _connecting(theme, text);
    return _errorView(theme, text);
  }
}

const _ink2 = Color(0xFF4D4D4D);
const _line = Color(0xFFC7C1B8);
const _green = Color(0xFF3B6B4A);
const _amber = Color(0xFF9A6B2F);
