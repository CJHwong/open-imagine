# Open Imagine Phone

An Android app for the Open Imagine studio. It scans the pairing code that
the studio prints, opens a dumbpipe connection, and shows the full studio page in an
embedded browser. It uses the studio's web icon as its launcher icon.

## What it needs

- The source lives in `apps/phone` in the Open Imagine repository. Run app commands from that directory.
- Flutter 3.44.8, Java 17, Rust 1.93.0, cargo-ndk 4.1.2, and Android NDK 28.2.13676358 build the app.
- `rust-toolchain.toml` installs the pinned Rust tools and Android target through rustup.
- The studio runs an Open Imagine pipe that supports device authorization. The studio leaves phone connections off by default.
- The phone runs this app. It builds its own iroh pipe into the APK.

## Build the pipe library

The transport is a Rust library in `rust/openimagine_pipe`. It runs the dumbpipe
forwarding loop in this process, so iroh gets the Java VM and application context that
Android needs for name resolution. A standalone dumbpipe binary aborts without them.

```sh
flutter pub get --enforce-lockfile
./tool/build_pipe.sh
```

This builds `libopenimagine_pipe.so` for `arm64-v8a` and copies it into
`android/app/src/main/jniLibs/arm64-v8a/`. Gradle extracts the library to the native
library directory, and the app loads it with `dart:ffi`.

The library is not committed. A fresh clone needs the script before `flutter run`.

## Run

```sh
flutter run
```

1. Start the studio with `uv run studio --port 8765`.
2. Connect the phone and computer to the same local network.
3. Open the studio on the computer at `http://127.0.0.1:8765`.
4. Open **Settings → Phone → Manage phone access → Pair a phone** and scan the code in the app.
5. Compare the fingerprints, then select **Allow this phone** on the computer.
6. The phone opens the studio when the connection is ready.

The pairing code expires after two minutes. The host starts its normal listener only
after approval. The phone saves the connection details for future launches.
Existing version 1 codes still work for phone keys already enrolled in `[connect].allow`.
To enroll a phone in `[connect].allow`, select **Device public key** in the app and copy the key.

## How it works

1. `MainActivity` loads `libopenimagine_pipe.so` and passes the Java VM and a global
   reference to the application context to `nativeInit`.
2. The app starts `oi_pipe_start(ticket, port, secret)` at launch when a ticket is stored. The
   Rust side binds `127.0.0.1:<port>` and forwards every accepted TCP connection to the
   ticket's iroh endpoint.
3. `StudioPage` loads `http://127.0.0.1:<port>` in `webview_flutter`. The studio's own
   Origin and Host check accepts that address, so no server setting changes.
4. The ticket stays in `flutter_secure_storage`, not in shared preferences. The Mac
   keeps one ticket from its identity file, so the stored pairing survives restarts.

Android WebView draws a large grey play image over a video until its first frame.
`VideoPoster.kt` wraps the plugin's `WebChromeClient` and returns a blank default poster.
The wrapper forwards each callback that webview_flutter_android 4.14.1 overrides.
The app pins that version. Before an upgrade, check that list again.
The blank poster holds only while nothing calls `setWebChromeClient` after
`blankVideoPoster`. The page's own poster and play button do not change.

`PipeTransport` is the transport boundary. A Tailcat adapter can replace the iroh one
without touching the scanner or the browser.

With a session open, the phone checks the connection when you return to the app.
During an outage, the page stays open while the app retries the saved connection.
If recovery stops, select **Try again** or **Show options**.
**Show options** leaves the page for a screen with **Try again**, **Scan a new code**
and **Remove** for the studio that failed. The stored pairing stays.

The studio page is the app's main screen. **Back** closes one open thing on the page for each
press: a sheet, a window, the viewer, then Make. With nothing open, **Back** leaves the app.
The app then waits behind the launcher, so the page is as you left it when you return.
The page writes one history entry for each open thing, and the app asks the WebView for them.
The page also sends `bars #rrggbb #rrggbb` to `PhoneBridge`: its colours at the top and the bottom edge.
The app paints the strips behind Android's status and navigation bars with them.
Inside the app, **Settings → Phone** on the page shows a **This phone** row.
The row says whether the studio answers, and its **Connection options** button opens the
connection sheet. A browser does not show the row.
The sheet offers **Scan a new code**, **Switch to** each other saved studio,
**Copy connection code** and **Disconnect**.
During an outage, the row and the sheet say that the phone reconnects.
**Copy connection code** copies this phone's saved code. Another phone cannot use it
unless its own key is allowed.
**Disconnect** stops the transport and removes this studio's pairing. Other saved studios
stay. Scan the code again to reconnect.

### Several studios

The phone saves each studio it pairs with, keyed by the studio's endpoint id, and opens the
last one on launch. A new studio is saved only after it answers, so a failed scan keeps the
studio you had. Each studio's label is its host name, from `/api/v1/health`, and the first
eight characters of its id, for example `Office-Mac (8f7b6143)`. A studio too old to send its
name shows `studio 8f7b6143`.

If a switch fails, the failure screen offers **Return to** the studio that still works.
**Remove** on that screen removes the studio that failed, never the working one, and the
phone then returns to the working one. No failure deletes a saved studio by itself.
If the studio removed this phone from its list, the phone says so instead of "could not
reach". Scan a new code on that studio to pair again.

When it pairs, the phone sends its own name from Android settings, or its model, so the
studio's device list can tell phones apart.

While the app connects, **Cancel** stops the transport and keeps the pairing.
A cancelled attempt cannot open the studio later.

## Microphone, files and clipboard

The studio uses the same controls on desktop and phone.
Android asks for microphone access when you select Record.
The manifest also grants audio routing access, which Chromium requires before
it opens a recording device. This permission needs no separate runtime prompt.
If you deny access, the page stops the pending recording. You can try Record again.
If Android stops asking, allow microphone access in Android Settings.

Reference controls open the Android file selector. The selector keeps the page's
file filters and supports multiple files when the selected mode permits them.
Cancel returns to the form without a reference change.

Paste appears beside image and video reference labels when compatible media exists.
The app checks clipboard metadata
while its window has focus. It reads copied media only after you select Paste.
Empty and unsupported clipboards show no Paste button. Voice and music show no Paste button.
Browsers without clipboard metadata keep their standard paste and file selection controls.
The Android WebView uses native composition to avoid delayed page paint after asynchronous updates.
The page keeps Paste active until media import finishes. It requests frames during
that work, so the reference appears without another touch or scroll.
Native clipboard reads accept image, audio and video content URIs, up to 32 MB.
The app keeps these bytes in memory. A paste creates no cache file.

Hold a work in the gallery to open its menu:

- **Copy picture** puts the picture on the clipboard.
- **Share** opens Android's list of apps. It takes a picture, a clip, a voice or a song.
- Hold a picture and move the finger to drag it into another app, for example in a split screen.

Each of the three writes one file under `cache/shared/`, because another app can read only a file.
The next one of the same kind deletes the files of that kind that are older than one hour.

## Verified

On an arm64 emulator on 2026-11-12, the app connected to a studio through the relay,
loaded the real page, and showed the image workspace. The standalone dumbpipe CLI was
also tested and aborts on Android; that path is removed.

On 2026-11-14, an Android emulator passed native input checks through `StudioPage`
against the studio stub. The checks cover file selection, cancellation, reference
pixels, clipboard metadata and explicit clipboard paste. Android also
shows the microphone prompt, ends a denied request and grants a retry.
Recording starts on the emulator and the user's physical phone.
The physical phone also shows a pasted reference without another touch or scroll.

## Checks

```sh
flutter pub get --enforce-lockfile
flutter gen-l10n
dart format --output=none --set-exit-if-changed lib test
flutter analyze --no-pub
flutter test --no-pub
cargo fmt --manifest-path rust/openimagine_pipe/Cargo.toml -- --check
cargo clippy --manifest-path rust/openimagine_pipe/Cargo.toml --locked --all-targets -- -D warnings
```

The separate `Phone` GitHub Actions workflow runs these checks and builds an arm64 APK.
It also runs Android Lint on the Kotlin code and manifest.
It runs when the app or its workflow changes. It does not install the Python studio.
Generated translations, native libraries, build caches, local SDK paths and signing keys stay outside Git.
Commit `pubspec.lock` and `Cargo.lock` when dependencies change.

## Release build

```sh
./tool/build_pipe.sh
flutter build apk --release --target-platform android-arm64
```

The APK is at `build/app/outputs/flutter-apk/app-release.apk`. The generated Gradle
config signs release builds with the debug key, so the APK installs on a phone that
allows unknown sources. Replace that signing config before distributing it.

## Limits

- Android only. iOS cannot load a Rust cdylib the same way; it needs an XCTest or a
  static library behind an FFI plugin.
- The pipe stops when Android kills the app. A foreground service shows progress during
  an active run. Android can still stop the process.
- The page makes its jobs private, so the studio answers `404` to any other caller. The page
  gives its key to the app over `PhoneBridge`, and the app follows the run with it for the
  notices. The app keeps the key in memory only. A notice never shows a prompt.
- Downloads from a `blob:` URL may not reach the Android download manager. Viewing and
  generating work; saving a generated file may not.
- The app binds the phone's loopback only. The studio's listener binds the Mac's
  loopback. The dumbpipe relay carries the connection between them.
