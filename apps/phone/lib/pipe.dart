import 'dart:async';
import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:math';

import 'package:ffi/ffi.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// The phone-side transport. It runs the iroh forwarding loop inside this
/// process, because a standalone dumbpipe process aborts on Android without the
/// Java VM and application context.
abstract class PipeTransport {
  Future<String> deviceKey();
  Future<void> start(String ticket, int port);
  Future<void> stop();
  bool get running;
  String? get error;

  /// The endpoint id a ticket names, as 64 hexadecimal characters, or null
  /// when the ticket does not parse. Saved studios are keyed by it.
  Future<String?> endpointId(String ticket);

  /// The studio's last refusal of this phone, or null when there is none.
  Future<String?> refusal();
}

/// The ticket itself is unusable locally, so the saved pairing is worthless.
class PipeRefused implements Exception {
  PipeRefused(this.code);

  final int code;

  /// Whether the stored pairing itself is unusable. A port already in use, or an
  /// endpoint that could not start, is this attempt's failure, and the pairing is worth
  /// keeping for the next one.
  bool get permanent => code == -1 || code == -2 || code == -3 || code == -6;

  @override
  String toString() => 'The pipe refused the ticket (code $code).';
}

typedef _StartNative = Int32 Function(Pointer<Utf8>, Uint16, Pointer<Utf8>);
typedef _Start = int Function(Pointer<Utf8>, int, Pointer<Utf8>);
typedef _StopNative = Void Function();
typedef _Stop = void Function();
typedef _DeviceKeyNative = Int32 Function(Pointer<Utf8>, Pointer<Uint8>);
typedef _DeviceKey = int Function(Pointer<Utf8>, Pointer<Uint8>);
typedef _RefusalNative = Int32 Function(Pointer<Uint8>, IntPtr);
typedef _Refusal = int Function(Pointer<Uint8>, int);
typedef _EndpointNative = Int32 Function(Pointer<Utf8>, Pointer<Uint8>, IntPtr);
typedef _Endpoint = int Function(Pointer<Utf8>, Pointer<Uint8>, int);

class FFIPipeTransport implements PipeTransport {
  static const MethodChannel _channel = MethodChannel('open_imagine/native');
  static const FlutterSecureStorage _storage = FlutterSecureStorage();
  static const _secretKey = 'endpoint_secret';

  _Start? _start;
  _Stop? _stop;
  _DeviceKey? _deviceKey;
  _Endpoint? _endpoint;
  _Refusal? _refusal;
  Future<String>? _identityInProgress;
  bool _running = false;
  int _generation = 0;
  String? _error;

  @override
  bool get running => _running;

  @override
  String? get error => _error;

  /// One identity per device. A new one on every start would make the studio
  /// show the same phone as a new device after each restart.
  Future<String> _identity() {
    return _identityInProgress ??= _loadIdentity().whenComplete(() {
      _identityInProgress = null;
    });
  }

  Future<String> _loadIdentity() async {
    final stored = await _storage.read(key: _secretKey);
    if (stored != null && RegExp(r'^[0-9a-f]{64}$').hasMatch(stored)) {
      return stored;
    }
    final random = Random.secure();
    final secret = List.generate(
      32,
      (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ).join();
    await _storage.write(key: _secretKey, value: secret);
    return secret;
  }

  Future<void> _load() async {
    if (_deviceKey != null) return;
    final directory =
        await _channel.invokeMethod<String>('nativeLibraryDir') ?? '';
    final library = DynamicLibrary.open('$directory/libopenimagine_pipe.so');
    _start = library.lookupFunction<_StartNative, _Start>('oi_pipe_start');
    _stop = library.lookupFunction<_StopNative, _Stop>('oi_pipe_stop');
    _deviceKey = library.lookupFunction<_DeviceKeyNative, _DeviceKey>(
      'oi_pipe_device_key',
    );
    // A library older than the app lacks these. endpointId reports it, and a
    // refusal reads as none, which shows the plain offline state as before.
    try {
      _endpoint = library.lookupFunction<_EndpointNative, _Endpoint>(
        'oi_ticket_endpoint',
      );
    } on ArgumentError {
      _endpoint = null;
    }
    try {
      _refusal = library.lookupFunction<_RefusalNative, _Refusal>(
        'oi_pipe_refusal',
      );
    } on ArgumentError {
      _refusal = null;
    }
  }

  @override
  Future<String?> endpointId(String ticket) async {
    await _load();
    final read = _endpoint;
    if (read == null) {
      throw StateError('The pipe library is too old to read a ticket.');
    }
    final text = ticket.toNativeUtf8();
    final output = malloc<Uint8>(64);
    try {
      if (read(text, output, 64) != 0) return null;
      return String.fromCharCodes(output.asTypedList(64));
    } finally {
      malloc.free(output);
      malloc.free(text);
    }
  }

  @override
  Future<String?> refusal() async {
    await _load();
    final read = _refusal;
    if (read == null) return null;
    const length = 512;
    final output = malloc<Uint8>(length);
    try {
      final count = read(output, length);
      if (count <= 0) return null;
      return utf8.decode(output.asTypedList(count), allowMalformed: true);
    } finally {
      malloc.free(output);
    }
  }

  @override
  Future<String> deviceKey() async {
    await _load();
    final identity = await _identity();
    final secret = identity.toNativeUtf8();
    final output = malloc<Uint8>(64);
    try {
      if (_deviceKey!(secret, output) != 0) {
        throw StateError('Could not derive the device public key.');
      }
      return String.fromCharCodes(output.asTypedList(64));
    } finally {
      malloc.free(output);
      malloc.free(secret);
    }
  }

  @override
  Future<void> start(String ticket, int port) async {
    final generation = ++_generation;
    _stopCurrent();
    _error = null;
    await _load();
    if (generation != _generation) return;
    final identity = await _identity();
    if (generation != _generation) return;
    final text = ticket.toNativeUtf8();
    final secret = identity.toNativeUtf8();
    try {
      final code = _start!(text, port, secret);
      if (code != 0) {
        throw PipeRefused(code);
      }
    } finally {
      malloc.free(text);
      malloc.free(secret);
    }
    _running = true;
    try {
      await _waitForPort(port, generation);
    } catch (error) {
      if (generation != _generation) return;
      // The listener is ours and it is already up; leaving it running holds the port
      // and makes the next attempt bind over something this object cannot name.
      _stopCurrent();
      _running = false;
      _error = '$error';
      rethrow;
    }
  }

  @override
  Future<void> stop() async {
    _generation++;
    _stopCurrent();
  }

  void _stopCurrent() {
    _stop?.call();
    _running = false;
  }

  Future<void> _waitForPort(int port, int generation) async {
    final deadline = DateTime.now().add(const Duration(seconds: 6));
    while (generation == _generation && DateTime.now().isBefore(deadline)) {
      try {
        final socket = await Socket.connect(
          InternetAddress.loopbackIPv4,
          port,
          timeout: const Duration(seconds: 1),
        );
        socket.destroy();
        return;
      } on SocketException {
        await Future<void>.delayed(const Duration(milliseconds: 250));
      }
    }
    if (generation != _generation) return;
    throw TimeoutException('The studio did not answer through the ticket.');
  }
}
