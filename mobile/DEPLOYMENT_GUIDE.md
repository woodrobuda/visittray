# Visittray mobile deployment guide

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
**Non-clinical / research use only. Synthetic data only. Never embed real keys, keystores, or PHI in git.**

## Prerequisites

* Flutter stable (CI uses 3.50.x / Dart 3.14)
* Android SDK / JDK 17 for Android
* Xcode on macOS for iOS
* A visittray API reachable over HTTPS in release

```bash
cd mobile
flutter pub get
flutter analyze --fatal-infos
flutter test
```

Build-time defines (optional):

```bash
flutter build apk \
  --dart-define=VISITTRAY_API_BASE=https://visittray.example \
  --dart-define=VISITTRAY_AI_BASE=https://visittray.example:8765 \
  --dart-define=VISITTRAY_TLS_PINS=<sha256-hex> \
  --dart-define=VISITTRAY_DEMO=false
```

## Android

### Debug

```bash
flutter build apk --debug
```

Debug allows loopback HTTP for a local research server.

### Release APK / AAB

```bash
flutter build apk --release
flutter build appbundle --release
```

Release enables R8 (`minifyEnabled`, `shrinkResources`) and `proguard-rules.pro`. CI signs the release-check build with the debug keystore only. **Do not commit** `key.properties`, `.jks`, or `.keystore` files.

### Play App Signing

1. Create an upload keystore offline.
2. Put `storeFile`, `storePassword`, `keyAlias`, and `keyPassword` in a local `android/key.properties` that stays gitignored.
3. Point the release `signingConfig` at that file on the release machine.
4. Enrol the app in Play App Signing and upload the AAB.
5. Confirm `FLAG_SECURE`, `allowBackup=false`, and cleartext disabled on a release install.

## iOS

1. Open `ios/Runner.xcworkspace` in Xcode on macOS.
2. Set the team and bundle id (`org.visittray.visittray` by default).
3. Use automatic or manual provisioning profiles. Do not commit certificates or profiles.
4. Archive a Release build. ATS is already configured (`NSAllowsArbitraryLoads` false).
5. `PrivacyInfo.xcprivacy` is included. Face ID usage text is in `Info.plist`.
6. Upload to TestFlight / App Store Connect.

Linux CI cannot compile iOS. The workflow therefore runs an iOS build on `macos-latest` when that runner is available, and this guide remains the operator path otherwise.

```bash
flutter build ios --release --no-codesign
```

## Server pairing

1. `python -m visittray create-token --actor patient1 --role write`
2. Note the synthetic patient `person_id`.
3. Serve with TLS (`--tls-cert` / `--tls-key`) before leaving loopback.
4. Optional AI: start `visittray.ai web` only with `REPO_AI_ENABLED=1`. Leave `REPO_AI_DISABLED=1` to hide the mobile helper.

## Checklist

* No secrets in the repository
* Release rejects HTTP
* Pins configured if the operator requires them
* Synthetic data only
