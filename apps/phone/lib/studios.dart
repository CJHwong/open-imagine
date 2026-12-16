import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'pairing.dart';

/// One studio this phone has paired with, keyed by its endpoint id. The ticket
/// text can change with relays and addresses; the endpoint id cannot.
class SavedStudio {
  const SavedStudio({required this.endpoint, required this.pairing, this.name});

  final String endpoint;
  final Pairing pairing;

  /// The host name the studio reported through the pipe. Older studios send
  /// none, and so do records saved before names existed.
  final String? name;

  /// The first eight characters of the endpoint id, which every label shows.
  String get shortId => endpoint.substring(0, 8);

  /// The name with the short id, so two studios with one name differ. A studio
  /// with no name gets [unnamed], which the caller words in its language.
  String label(String Function(String shortId) unnamed) =>
      name == null ? unnamed(shortId) : '$name ($shortId)';

  Map<String, Object> toJson() => {'uri': pairing.toUri(), 'name': ?name};

  static SavedStudio? fromJson(String endpoint, Object? value) {
    if (value is! Map || !_endpointPattern.hasMatch(endpoint)) return null;
    final uri = value['uri'];
    final pairing = uri is String ? Pairing.parse(uri) : null;
    if (pairing == null) return null;
    return SavedStudio(
      endpoint: endpoint,
      pairing: pairing,
      name: hostLabel(value['name']),
    );
  }
}

final _endpointPattern = RegExp(r'^[0-9a-f]{64}$');

/// A reported host name, made safe to show: no `.local` suffix, no control
/// characters, at most 64 characters. Anything else is no name at all.
String? hostLabel(Object? raw) {
  if (raw is! String) return null;
  var name = raw.trim();
  if (name.endsWith('.local')) {
    name = name.substring(0, name.length - '.local'.length);
  }
  if (name.isEmpty || name.length > 64) return null;
  if (name.contains(RegExp(r'[\x00-\x1f\x7f]'))) return null;
  return name;
}

/// Every saved studio and the one the app opens on launch.
class Studios {
  const Studios({this.active, this.entries = const {}});

  final String? active;
  final Map<String, SavedStudio> entries;

  SavedStudio? get current => active == null ? null : entries[active];

  List<SavedStudio> others() =>
      entries.values.where((one) => one.endpoint != active).toList();

  /// The saved studio that [pairing] reaches, or null for a link never saved.
  SavedStudio? reachedBy(Pairing? pairing) {
    if (pairing == null) return null;
    for (final one in entries.values) {
      if (one.pairing.ticket == pairing.ticket) return one;
    }
    return null;
  }

  String encode() => jsonEncode({
    'version': 1,
    'active': active,
    'entries': {for (final one in entries.values) one.endpoint: one.toJson()},
  });

  static Studios decode(String raw) {
    final Object? decoded = jsonDecode(raw);
    if (decoded is! Map || decoded['entries'] is! Map) {
      throw const FormatException('The saved studios are malformed.');
    }
    final entries = <String, SavedStudio>{};
    (decoded['entries'] as Map).forEach((key, value) {
      final one = key is String ? SavedStudio.fromJson(key, value) : null;
      if (one != null) entries[one.endpoint] = one;
    });
    final active = decoded['active'];
    return Studios(
      active: active is String && entries.containsKey(active) ? active : null,
      entries: entries,
    );
  }
}

/// The saved studios live in one storage key, so a studio and the choice of
/// the active one are written together, in one write.
class StudioStore {
  StudioStore({required this.endpointOf});

  static const key = 'studios';

  /// The one pairing that older versions saved.
  static const legacyKey = 'pairing';

  static const _storage = FlutterSecureStorage();

  /// The endpoint id a ticket names, or null when the ticket does not parse.
  final Future<String?> Function(String ticket) endpointOf;

  Future<Studios> load() async {
    final raw = await _storage.read(key: key);
    if (raw != null) return Studios.decode(raw);
    return _migrate();
  }

  /// Add or replace [studio] and make it the active one.
  Future<Studios> commit(Studios current, SavedStudio studio) => _save(
    Studios(
      active: studio.endpoint,
      entries: {...current.entries, studio.endpoint: studio},
    ),
  );

  Future<Studios> remove(Studios current, String endpoint) {
    final entries = {...current.entries}..remove(endpoint);
    final active = current.active == endpoint ? null : current.active;
    return _save(Studios(active: active, entries: entries));
  }

  Future<Studios> _save(Studios next) async {
    await _storage.write(key: key, value: next.encode());
    return next;
  }

  /// Build the list from the one pairing older versions saved. The old key is
  /// removed only after the new record is written. A failure to read the
  /// ticket leaves both keys as they were.
  Future<Studios> _migrate() async {
    final raw = await _storage.read(key: legacyKey);
    if (raw == null) return const Studios();
    final pairing = Pairing.parse(raw);
    final endpoint = pairing == null ? null : await endpointOf(pairing.ticket);
    final migrated = pairing == null || endpoint == null
        ? const Studios()
        : Studios(
            active: endpoint,
            entries: {
              endpoint: SavedStudio(endpoint: endpoint, pairing: pairing),
            },
          );
    await _save(migrated);
    await _storage.delete(key: legacyKey);
    return migrated;
  }
}
