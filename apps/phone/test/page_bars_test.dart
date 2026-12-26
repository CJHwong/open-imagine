import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/studio_page.dart';

void main() {
  test('the page tells its two edge colours', () {
    final bars = readBars('bars #1d2220 #141816');
    expect(bars?.top, const Color(0xFF1D2220));
    expect(bars?.bottom, const Color(0xFF141816));
  });

  test('any other message is not about the bars', () {
    for (final message in [
      'connection',
      'bars',
      'bars #fff #000',
      'bars red #141816',
    ]) {
      expect(readBars(message), isNull, reason: message);
    }
  });

  test('the icons stand out from the strip behind them', () {
    final dark = barStyle(readBars('bars #1d2220 #e7ebe8'));
    expect(dark.statusBarIconBrightness, Brightness.light);
    expect(dark.systemNavigationBarIconBrightness, Brightness.dark);
  });

  test('a page that tells nothing keeps the dark icons on cream', () {
    expect(barStyle(null).statusBarIconBrightness, Brightness.dark);
  });
}
