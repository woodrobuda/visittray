# Visittray mobile

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

**Non-clinical / research use only — not a medical device. Synthetic data only; do not use with real PHI or patient data.**

Patient-facing Flutter app for iOS and Android. It talks to the live visittray JSON API.

* Architecture and API mapping: [ARCHITECTURE.md](ARCHITECTURE.md)
* Threat model: [THREAT_MODEL.md](THREAT_MODEL.md)
* Build and signing: [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)
* Illustrated user manual: [docs/MOBILE_USER_MANUAL.md](docs/MOBILE_USER_MANUAL.md) and [docs/MOBILE_USER_MANUAL.docx](docs/MOBILE_USER_MANUAL.docx)

```bash
cd mobile
flutter pub get
flutter test
flutter run
```

The default build opens a synthetic demo. Sign in with an operator-issued bearer token to use a live server.
