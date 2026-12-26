import 'package:flutter_test/flutter_test.dart';
import 'package:open_imagine_phone/l10n/app_localizations_en.dart';
import 'package:open_imagine_phone/l10n/app_localizations_zh.dart';
import 'package:open_imagine_phone/notifications.dart';
import 'package:open_imagine_phone/probe.dart';

final english = AppLocalizationsEn();
final chinese = AppLocalizationsZh();

RunProgress going(String kind, {String stage = 'running', int total = 8}) =>
    RunProgress(running: true, stage: stage, step: 2, total: total, kind: kind);

void main() {
  test('a failed run is named as a failure, with its operation', () {
    const outcome = RunOutcome(id: '3f2a1b07c9', status: 'failed');

    expect(
      RunNotifications.completionTitle(english, 'video', outcome.status),
      'Video failed',
    );
    expect(
      RunNotifications.completionBody(english, outcome),
      'Operation 3f2a1b07 failed. Tap to return to the studio.',
    );
  });

  test('a stopped run is named as stopped', () {
    const outcome = RunOutcome(id: 'abc', status: 'cancelled');

    expect(
      RunNotifications.completionTitle(english, 'image', outcome.status),
      'Image stopped',
    );
    expect(
      RunNotifications.completionBody(english, outcome),
      contains('was stopped'),
    );
  });

  test('a run that the studio lost in a restart is named as stopped', () {
    expect(
      RunNotifications.completionTitle(english, 'image', 'interrupted'),
      'Image stopped',
    );
  });

  test('a completion with no operation to read still names the media', () {
    expect(
      RunNotifications.completionTitle(english, 'voice', ''),
      'Audio run ended',
    );
    expect(
      RunNotifications.completionBody(english, null),
      'Tap to return to the studio.',
    );
  });

  test('a running notice names the media and the percentage', () {
    expect(
      RunNotifications.runningTitle(english, 'image'),
      'Generating an image',
    );
    expect(
      RunNotifications.runningBody(english, going('image')),
      'Running, 25%',
    );
  });

  test('a Chinese phone gets Chinese notices', () {
    String title(String kind, String status) =>
        RunNotifications.completionTitle(chinese, kind, status);
    expect(RunNotifications.runningTitle(chinese, 'image'), '正在製作圖片');
    expect(RunNotifications.runningBody(chinese, going('image')), '製作中，25%');
    expect(
      RunNotifications.runningBody(
        chinese,
        going('image', stage: 'preparing', total: 0),
      ),
      '準備中',
    );
    expect(title('image', 'succeeded'), '圖片已完成');
    expect(title('video', 'failed'), '影片製作失敗');
    expect(title('music', 'cancelled'), '聲音已停止製作');
    expect(title('', ''), '作品製作已結束');
    expect(
      RunNotifications.completionBody(
        chinese,
        const RunOutcome(id: '3f2a1b07c9', status: 'succeeded'),
      ),
      '作業 3f2a1b07 已完成。點一下回到工作室。',
    );
  });
}
