import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/l10n/app_localizations_en.dart';
import 'package:open_imagine_phone/l10n/app_localizations_zh.dart';
import 'package:open_imagine_phone/studio_page.dart';

void main() {
  final chinese = AppLocalizationsZh();

  test('a full phone is told how much room the file needs', () {
    final full = PlatformException(
      code: 'no-space',
      details: 120 * 1024 * 1024,
    );
    expect(
      chinese.couldNotSave(saveProblem(chinese, full)),
      '無法儲存：手機儲存空間不足，這個檔案需要 120 MB。',
    );
    expect(
      saveProblem(AppLocalizationsEn(), full),
      'not enough free storage, this file needs 120 MB',
    );
  });

  test('the words of Android stay out of the message', () {
    final odd = PlatformException(code: 'save-failed', message: 'No stream');
    expect(
      chinese.couldNotSave(saveProblem(chinese, odd)),
      '無法儲存：Android 沒有寫入檔案。',
    );
  });
}
