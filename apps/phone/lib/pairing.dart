class Pairing {
  const Pairing({required this.ticket, required this.port});

  final String ticket;
  final int port;

  static Pairing? parse(String raw) {
    final uri = Uri.tryParse(raw.trim());
    if (uri == null || uri.scheme != 'openimagine' || uri.host != 'pair') {
      return null;
    }
    final Map<String, String> query;
    try {
      query = uri.queryParameters;
    } on FormatException {
      return null;
    } on ArgumentError {
      return null;
    }
    if (query['v'] != '1') return null;
    final ticket = query['ticket'] ?? '';
    final port = int.tryParse(query['port'] ?? '');
    final shaped = ticket.startsWith('endpoint') || ticket.startsWith('node');
    if (!shaped || ticket.length <= 40) return null;
    if (port == null || port < 1 || port > 65535) return null;
    return Pairing(ticket: ticket, port: port);
  }

  /// The link form of this pairing, which [parse] reads back.
  String toUri() => 'openimagine://pair?v=1&ticket=$ticket&port=$port';
}
