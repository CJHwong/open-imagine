import 'dart:async';

import 'package:flutter/material.dart';

/// What the recovery knows about the studio, for the owner's own status.
enum StudioReach {
  /// The last probe answered, or no outage has begun.
  reachable,

  /// The banner shows an outage, or a retry waits for its first answer.
  reconnecting,

  /// The probes stopped: the banner says the studio could not be reached.
  unreachable,
}

/// Monitors an already open console. Recovery only operates on the transport.
class ConnectionRecovery extends StatefulWidget {
  const ConnectionRecovery({
    super.key,
    required this.probe,
    required this.restart,
    required this.reconnecting,
    required this.offline,
    required this.retry,
    required this.leave,
    this.onLeave,
    this.onState,
  });

  final Future<bool> Function() probe;
  final Future<void> Function() restart;
  final String reconnecting, offline, retry, leave;
  final VoidCallback? onLeave;

  /// Hears each change of [StudioReach], so the owner's own status says the
  /// same thing as the banner.
  final ValueChanged<StudioReach>? onState;

  @override
  State<ConnectionRecovery> createState() => _ConnectionRecoveryState();
}

class _ConnectionRecoveryState extends State<ConnectionRecovery>
    with WidgetsBindingObserver {
  static const _lastAttempt = 11;
  Timer? _timer;
  bool _checking = false;
  bool _active = false;
  int _generation = 0;
  int _misses = 0;
  StudioReach _reach = StudioReach.reachable;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _active =
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    if (_active) _schedule(const Duration(seconds: 15));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final active = state == AppLifecycleState.resumed;
    if (_active == active) return;
    _active = active;
    _generation++;
    _timer?.cancel();
    if (active) _retry();
  }

  void _report(StudioReach reach) {
    if (_reach == reach) return;
    _reach = reach;
    widget.onState?.call(reach);
  }

  // The banner shows from the second miss and gives up at the last attempt. An
  // outage already reported stays reported until a probe answers.
  void _setMisses(int misses, {required bool online}) {
    if (_misses != misses) setState(() => _misses = misses);
    if (online) {
      _report(StudioReach.reachable);
    } else if (misses >= _lastAttempt) {
      _report(StudioReach.unreachable);
    } else if (misses >= 2 || _reach != StudioReach.reachable) {
      _report(StudioReach.reconnecting);
    }
  }

  void _retry() {
    if (_misses != 0) setState(() => _misses = 0);
    if (_reach == StudioReach.unreachable) _report(StudioReach.reconnecting);
    _schedule(Duration.zero);
  }

  void _schedule(Duration delay) {
    _timer?.cancel();
    _timer = Timer(delay, _check);
  }

  Future<void> _check() async {
    if (_checking || !_active) return;
    _checking = true;
    final generation = _generation;
    try {
      final online = await widget.probe();
      if (!mounted || generation != _generation) return;
      final misses = online ? 0 : _misses + 1;
      _setMisses(misses, online: online);
      // Give a stalled radio time to recover before replacing the forward.
      if (misses == 3 || misses == 7) {
        try {
          await widget.restart();
        } on Exception catch (error) {
          debugPrint(
            'Console transport restart failed (${error.runtimeType}).',
          );
        } on StateError catch (error) {
          debugPrint('Console transport unavailable (${error.runtimeType}).');
        }
      }
    } finally {
      _checking = false;
      if (mounted && _active && _misses < _lastAttempt) {
        _schedule(
          generation != _generation
              ? Duration.zero
              : Duration(
                  seconds: _misses == 0
                      ? 15
                      : _misses < 4
                      ? 4
                      : 8,
                ),
        );
      }
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_misses < 2) return const SizedBox.shrink();
    final exhausted = _misses >= _lastAttempt;
    return Align(
      alignment: Alignment.topCenter,
      child: Material(
        color: Theme.of(context).colorScheme.surfaceContainerHigh,
        borderRadius: BorderRadius.circular(12),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
          child: Wrap(
            alignment: WrapAlignment.center,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Semantics(
                liveRegion: true,
                child: Text(exhausted ? widget.offline : widget.reconnecting),
              ),
              if (exhausted)
                TextButton(onPressed: _retry, child: Text(widget.retry)),
              if (exhausted)
                TextButton(
                  onPressed:
                      widget.onLeave ?? () => Navigator.of(context).pop(true),
                  child: Text(widget.leave),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
