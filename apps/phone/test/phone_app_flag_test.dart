import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/connection_recovery.dart';
import 'package:open_imagine_phone/studio_page.dart';

void main() {
  test('the flag tells the page each state the recovery reports', () {
    expect(
      phoneAppFlag(StudioReach.reachable),
      "document.documentElement.dataset.phoneApp = 'reachable';",
    );
    expect(
      phoneAppFlag(StudioReach.reconnecting),
      "document.documentElement.dataset.phoneApp = 'reconnecting';",
    );
    expect(
      phoneAppFlag(StudioReach.unreachable),
      "document.documentElement.dataset.phoneApp = 'unreachable';",
    );
  });

  test('the app adds no control to the page header', () {
    // The header belongs to the model name at 390 px; the app's row is in Settings.
    for (final state in StudioReach.values) {
      final script = phoneAppFlag(state);
      expect(script, isNot(contains('readout')));
      expect(script, isNot(contains('createElement')));
    }
  });
}
