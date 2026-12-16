import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/pairing.dart';
import 'package:open_imagine_phone/studios.dart';

/// A test ticket for studio [letter]. Its endpoint id is the letter 64 times.
String ticketFor(String letter) => 'endpoint${letter * 56}';

Future<String?> fakeEndpoint(String ticket) async {
  final letter = ticket.length > 8 ? ticket[8] : '';
  return RegExp(r'^[0-9a-f]$').hasMatch(letter) ? letter * 64 : null;
}

SavedStudio studio(String letter, {String? name}) => SavedStudio(
  endpoint: letter * 64,
  pairing: Pairing(ticket: ticketFor(letter), port: 8765),
  name: name,
);

String unnamed(String shortId) => 'studio $shortId';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const storage = FlutterSecureStorage();
  StudioStore store() => StudioStore(endpointOf: fakeEndpoint);

  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('a commit saves the studio and makes it active', () async {
    var saved = await store().commit(await store().load(), studio('a'));
    saved = await store().commit(saved, studio('b', name: 'Office-Mac'));
    final restarted = await store().load();
    expect(restarted.active, 'b' * 64);
    expect(restarted.entries.keys, ['a' * 64, 'b' * 64]);
    expect(restarted.current!.label(unnamed), 'Office-Mac (bbbbbbbb)');
    expect(restarted.entries['a' * 64]!.label(unnamed), 'studio aaaaaaaa');
    expect(restarted.others().map((one) => one.endpoint), ['a' * 64]);
    expect(saved.active, restarted.active);
  });

  test(
    'removing a studio keeps the others and clears only its own active',
    () async {
      var saved = await store().commit(await store().load(), studio('a'));
      saved = await store().commit(saved, studio('b'));
      final kept = await store().remove(saved, 'a' * 64);
      expect(kept.active, 'b' * 64);
      expect(kept.entries.keys, ['b' * 64]);
      final empty = await store().remove(kept, 'b' * 64);
      expect(empty.active, isNull);
      expect((await store().load()).entries, isEmpty);
    },
  );

  test(
    'an older install migrates its pairing, then drops the old key',
    () async {
      FlutterSecureStorage.setMockInitialValues({
        StudioStore.legacyKey:
            'openimagine://pair?v=1&ticket=${ticketFor('a')}&port=8765',
      });
      final migrated = await store().load();
      expect(migrated.active, 'a' * 64);
      expect(migrated.current!.pairing.port, 8765);
      expect(await storage.read(key: StudioStore.legacyKey), isNull);
      expect(await storage.read(key: StudioStore.key), isNotNull);
    },
  );

  test('a migration that cannot read the ticket keeps the old key', () async {
    FlutterSecureStorage.setMockInitialValues({
      StudioStore.legacyKey:
          'openimagine://pair?v=1&ticket=${ticketFor('a')}&port=8765',
    });
    final failing = StudioStore(
      endpointOf: (_) async => throw StateError('the library is too old'),
    );
    await expectLater(failing.load(), throwsStateError);
    expect(await storage.read(key: StudioStore.legacyKey), isNotNull);
    expect(await storage.read(key: StudioStore.key), isNull);
  });

  test('a legacy ticket that names no studio migrates to nothing', () async {
    FlutterSecureStorage.setMockInitialValues({
      StudioStore.legacyKey:
          'openimagine://pair?v=1&ticket=${ticketFor('z')}&port=8765',
    });
    final migrated = await store().load();
    expect(migrated.entries, isEmpty);
    expect(await storage.read(key: StudioStore.legacyKey), isNull);
  });

  test('entries that do not parse are skipped, not fatal', () async {
    FlutterSecureStorage.setMockInitialValues({
      StudioStore.key:
          '{"version":1,"active":"${'c' * 64}","entries":{'
          '"${'a' * 64}":{"uri":"openimagine://pair?v=1&ticket=${ticketFor('a')}&port=8765"},'
          '"short":{"uri":"x"},'
          '"${'c' * 64}":{"uri":"not a link"}}}',
    });
    final loaded = await store().load();
    expect(loaded.entries.keys, ['a' * 64]);
    expect(loaded.active, isNull);
  });

  test('a host name is cleaned before it becomes a label', () {
    expect(hostLabel('Office-Mac.local'), 'Office-Mac');
    expect(hostLabel('  spark  '), 'spark');
    expect(hostLabel(''), isNull);
    expect(hostLabel(null), isNull);
    expect(hostLabel(7), isNull);
    expect(hostLabel('bad\nname'), isNull);
    expect(hostLabel('x' * 65), isNull);
    expect(hostLabel('x' * 64), 'x' * 64);
  });
}
