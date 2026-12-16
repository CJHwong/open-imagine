import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'connection_recovery.dart';
import 'l10n/app_localizations.dart';

/// Another saved studio the sheet can switch to, with its label already worded.
class SwitchTarget {
  const SwitchTarget(this.endpoint, this.label);

  final String endpoint;
  final String label;
}

/// The sheet that Settings > Phone > Connection options opens: the connection's
/// state and what to do with it.
class ConnectionSheet extends StatelessWidget {
  const ConnectionSheet({
    super.key,
    required this.state,
    required this.onScan,
    required this.onCopy,
    required this.onDisconnect,
    this.others = const [],
    this.onSwitch,
  });

  /// The same state the recovery banner shows.
  final StudioReach state;
  final VoidCallback onScan, onCopy, onDisconnect;

  /// The other saved studios, and what a tap on one of them does.
  final List<SwitchTarget> others;
  final void Function(String endpoint)? onSwitch;

  static const _line = Color(0xFFC7C1B8);
  static const _ink = Color(0xFF111111);
  static const _ink2 = Color(0xFF4D4D4D);
  static const _green = Color(0xFF3B6B4A);
  static const _amber = Color(0xFF9A6B2F);

  Widget _row({
    required String label,
    Color? color,
    required VoidCallback onTap,
  }) {
    return InkWell(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 15),
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: _line)),
        ),
        child: Row(
          children: [
            Expanded(
              child: Text(
                label,
                style: TextStyle(fontSize: 15, color: color ?? _ink),
              ),
            ),
            Text('›', style: TextStyle(fontSize: 16, color: color ?? _ink2)),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final text = AppLocalizations.of(context);
    // Each saved studio adds a row, so the sheet scrolls instead of overflowing.
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(22, 0, 22, 14),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              text.connection,
              style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Container(
                  width: 8,
                  height: 8,
                  decoration: BoxDecoration(
                    color: switch (state) {
                      StudioReach.reachable => _green,
                      StudioReach.reconnecting => _amber,
                      StudioReach.unreachable => Theme.of(
                        context,
                      ).colorScheme.error,
                    },
                    shape: BoxShape.circle,
                  ),
                ),
                const SizedBox(width: 9),
                // iroh moves a connection between the direct path and the
                // relay without telling the app, so the sheet names no path.
                Text(switch (state) {
                  StudioReach.reachable => text.connected,
                  StudioReach.reconnecting => text.reconnecting,
                  StudioReach.unreachable => text.couldNotReach,
                }, style: const TextStyle(fontSize: 14)),
              ],
            ),
            const SizedBox(height: 12),
            _row(label: text.scanNewCode, onTap: onScan),
            for (final other in others)
              _row(
                label: text.switchTo(other.label),
                onTap: () => onSwitch?.call(other.endpoint),
              ),
            _row(label: text.copyConnectionCode, onTap: onCopy),
            _row(
              label: text.disconnect,
              color: Theme.of(context).colorScheme.error,
              onTap: onDisconnect,
            ),
          ],
        ),
      ),
    );
  }
}

/// Opens one connection sheet over the studio page, whatever the page asks.
///
/// The page's bridge can post twice before the first sheet shows. A second
/// sheet would make Scan and Disconnect close both sheets and never leave the
/// page, so a message that arrives while a sheet is open does nothing.
class ConnectionSheetDoor {
  bool _open = false;

  Future<void> show(
    BuildContext page, {
    required ValueListenable<StudioReach> state,
    required Future<void> Function() copy,
    List<SwitchTarget> others = const [],
  }) async {
    if (_open || !page.mounted) return;
    _open = true;
    try {
      await showModalBottomSheet<void>(
        context: page,
        backgroundColor: Theme.of(page).colorScheme.surface,
        showDragHandle: true,
        isScrollControlled: true,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(18)),
        ),
        builder: (sheet) {
          // The home screen acts on the studio page's result: scan, switch or
          // disconnect.
          void closeAnd(String action) {
            Navigator.of(sheet).pop();
            if (page.mounted) Navigator.of(page).pop(action);
          }

          return ValueListenableBuilder<StudioReach>(
            valueListenable: state,
            builder: (_, reach, _) => ConnectionSheet(
              state: reach,
              onScan: () => closeAnd('scan'),
              onCopy: () async {
                await copy();
                if (sheet.mounted) Navigator.of(sheet).pop();
              },
              onDisconnect: () => closeAnd('disconnect'),
              others: others,
              onSwitch: (endpoint) => closeAnd('switch:$endpoint'),
            ),
          );
        },
      );
    } finally {
      _open = false;
    }
  }
}
