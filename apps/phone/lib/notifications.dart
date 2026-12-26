import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'l10n/app_localizations.dart';
import 'probe.dart';

/// The shade's view of a run. `RunWatch` follows the run and calls this. A running run becomes one progress notice backed by
/// a foreground service; the end of it becomes one completion notice.
///
/// A running notice names only the media, the stage and the percentage. The
/// completion notice names the media, how the run ended, and the operation's short
/// id: a phone that queued several runs has to say which one ended.
class RunNotifications {
  RunNotifications._();

  static const _progressId = 1001;
  static const _doneId = 1002;
  static const _progressChannel = 'generation_progress';
  static const _doneChannel = 'generation_done';

  static final FlutterLocalNotificationsPlugin _plugin =
      FlutterLocalNotificationsPlugin();
  static bool _serviceRunning = false;
  static bool _runSeen = false;
  static DateTime _updatedAt = DateTime.fromMillisecondsSinceEpoch(0);

  /// The words in the phone's language, chosen as the screens of the app choose theirs. A
  /// notice has no screen to ask, because it also changes while the app is in the background.
  static AppLocalizations get _text => lookupAppLocalizations(
    basicLocaleListResolution(
      PlatformDispatcher.instance.locales,
      AppLocalizations.supportedLocales,
    ),
  );

  static Future<void> initialize() async {
    final text = _text;
    await _plugin.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@mipmap/ic_launcher'),
      ),
    );
    final android = _plugin
        .resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin
        >();
    await android?.createNotificationChannel(
      AndroidNotificationChannel(
        _progressChannel,
        text.progressChannel,
        description: text.progressChannelHint,
        importance: Importance.low,
        playSound: false,
        enableVibration: false,
        showBadge: false,
      ),
    );
    await android?.createNotificationChannel(
      AndroidNotificationChannel(
        _doneChannel,
        text.doneChannel,
        description: text.doneChannelHint,
        importance: Importance.defaultImportance,
      ),
    );
    FlutterForegroundTask.init(
      androidNotificationOptions: AndroidNotificationOptions(
        channelId: _progressChannel,
        channelName: text.progressChannel,
        channelDescription: text.progressChannelHint,
        channelImportance: NotificationChannelImportance.LOW,
        priority: NotificationPriority.LOW,
        enableVibration: false,
        playSound: false,
        onlyAlertOnce: true,
      ),
      iosNotificationOptions: const IOSNotificationOptions(
        showNotification: false,
      ),
      foregroundTaskOptions: ForegroundTaskOptions(
        eventAction: ForegroundTaskEventAction.nothing(),
        allowWakeLock: true,
        allowAutoRestart: false,
      ),
    );
  }

  /// Android 13 and up asks once. Call this when a pairing exists, not at first
  /// launch, so the app has a studio to notify about.
  static Future<void> requestPermission() async {
    await _plugin
        .resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin
        >()
        ?.requestNotificationsPermission();
  }

  /// The run goes on. At most one update a second reaches the shade.
  static Future<void> running(RunProgress progress) async {
    _runSeen = true;
    final now = DateTime.now();
    if (now.difference(_updatedAt) < const Duration(seconds: 1)) return;
    _updatedAt = now;
    await _startService(progress);
    await _post(progress);
  }

  /// Called when the studio page closes. That page is the only caller that
  /// polls, so a closed page leaves nothing to update.
  static Future<void> clear() async {
    if (!_runSeen && !_serviceRunning) return;
    _runSeen = false;
    await _plugin.cancel(id: _progressId);
    await _stopService();
  }

  /// The service notification is the progress notification: both use one id and
  /// one channel, so the shade holds one line, not two.
  static Future<void> _startService(RunProgress progress) async {
    if (_serviceRunning) return;
    if (await FlutterForegroundTask.isRunningService) {
      _serviceRunning = true;
      return;
    }
    final text = _text;
    final result = await FlutterForegroundTask.startService(
      serviceId: _progressId,
      serviceTypes: const [ForegroundServiceTypes.dataSync],
      notificationTitle: runningTitle(text, progress.kind),
      notificationText: runningBody(text, progress),
    );
    if (result is ServiceRequestSuccess) {
      _serviceRunning = true;
    } else if (result is ServiceRequestFailure) {
      if (kDebugMode) debugPrint('Foreground service failed: ${result.error}');
    }
  }

  static Future<void> _stopService() async {
    if (!_serviceRunning) return;
    _serviceRunning = false;
    if (await FlutterForegroundTask.isRunningService) {
      await FlutterForegroundTask.stopService();
    }
  }

  static Future<void> _post(RunProgress progress) async {
    final text = _text;
    await _plugin.show(
      id: _progressId,
      title: runningTitle(text, progress.kind),
      body: runningBody(text, progress),
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails(
          _progressChannel,
          text.progressChannel,
          channelDescription: text.progressChannelHint,
          importance: Importance.low,
          priority: Priority.low,
          showProgress: true,
          maxProgress: progress.total,
          progress: progress.step,
          indeterminate: progress.total == 0,
          ongoing: true,
          onlyAlertOnce: true,
          autoCancel: false,
          playSound: false,
          enableVibration: false,
          showWhen: false,
        ),
      ),
    );
  }

  /// The run is over. [outcome] is null when nobody can say how it ended.
  static Future<void> ended(String kind, RunOutcome? outcome) async {
    _runSeen = false;
    await _plugin.cancel(id: _progressId);
    await _stopService();
    final text = _text;
    await _plugin.show(
      id: _doneId,
      title: completionTitle(text, kind, outcome?.status ?? ''),
      body: completionBody(text, outcome),
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails(
          _doneChannel,
          text.doneChannel,
          channelDescription: text.doneChannelHint,
          importance: Importance.defaultImportance,
          priority: Priority.defaultPriority,
          autoCancel: true,
        ),
      ),
    );
  }

  /// How the notice names the end of a run. Pure, so a test reads it without a plugin.
  static String completionTitle(
    AppLocalizations text,
    String kind,
    String status,
  ) {
    final media = switch (kind) {
      'image' => text.noticeImage,
      'video' => text.noticeVideo,
      'music' || 'voice' => text.noticeAudio,
      _ => text.noticeOther,
    };
    return switch (status) {
      'succeeded' => text.runFinished(media),
      'failed' => text.runFailed(media),
      'cancelled' || 'interrupted' => text.runStopped(media),
      // Nobody can say how it ended, so the notice does not promise a result.
      _ => text.runEnded(media),
    };
  }

  static String completionBody(AppLocalizations text, RunOutcome? outcome) {
    if (outcome == null) return text.tapToReturn;
    final id = outcome.shortId;
    final ending = switch (outcome.status) {
      'succeeded' => text.operationSucceeded(id),
      'failed' => text.operationFailed(id),
      'cancelled' || 'interrupted' => text.operationStopped(id),
      _ => text.operationEnded(id),
    };
    return text.sentences(ending, text.tapToReturn);
  }

  static String runningTitle(AppLocalizations text, String kind) =>
      switch (kind) {
        'image' => text.makingImage,
        'video' => text.makingVideo,
        'music' || 'voice' => text.makingAudio,
        _ => text.makingOther,
      };

  static String runningBody(AppLocalizations text, RunProgress progress) {
    final stage = progress.stage == 'preparing'
        ? text.stagePreparing
        : text.stageRunning;
    return progress.total > 0
        ? text.stagePercent(stage, '${progress.percent}')
        : stage;
  }
}
