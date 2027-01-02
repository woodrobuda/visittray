# Visittray mobile user manual

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
**Non-clinical / research use only — not a medical device. Synthetic data only; do not use with real PHI or patient data.**

> All names, visit identifiers, messages and other values in this manual and its screenshots are synthetic examples generated from the Visittray Flutter app. They do not describe real people.

This manual covers the patient-facing iOS and Android app in `mobile/`. Screenshots were rendered from the real Flutter widgets at a 390×844 logical phone viewport with a 3.0× device pixel ratio (1170×2532 PNG) using the Roboto typeface and synthetic demo data.

## Contents

1. Getting started
2. Role-based use
3. Workflow use cases
4. Security and privacy
5. Offline troubleshooting
6. Accessibility
7. Regenerating screenshots

## 1. Getting started

The app opens on **Server setup**. Enter the clinic HTTPS address and optional TLS certificate pins, then continue to sign-in. You can also open the synthetic demo without a server.

![Figure 1: Server setup with HTTPS URL and optional TLS certificate pins](screenshots/01_server_setup.png)

*Figure 1. Server setup. Release builds require HTTPS. Optional pins are SHA-256 values of the clinic TLS certificate.*

On **Patient sign-in**, enter the single-use enrollment code from your operator. The app stores short-lived access and refresh tokens in the device Keychain or Keystore and refreshes them when the access token expires. A pasted patient access token still works. Synthetic demonstration, not clinical decision support.

![Figure 2: Patient sign-in with server URL, access token and patient id](screenshots/02_sign_in.png)

*Figure 2. Patient sign-in. Tokens stay in the device keystore and are never written to logs.*

After the first successful open, set a 4–12 digit PIN. The app locks when idle or backgrounded. Unlock with the PIN or biometrics.

![Figure 3: PIN and biometric lock screen](screenshots/03_pin_lock.png)

*Figure 3. Visittray locked. Enter the PIN or use biometrics. Session data stays on this device.*

## 2. Role-based use

### Patient (mobile)

**Can see**

- Upcoming and past visits for the configured synthetic patient id
- Chronological clinic messages stored as documents
- Released results, synthetic condition-flag notices, and clinician-approved learning items
- Content-free notifications such as "A new learning item is available"
- Check-in tasks and the offline sync queue
- Security settings and the standing non-clinical disclaimer

**Can do**

- Configure the clinic server, TLS pins and optional AI URL
- Sign in with an operator-issued bearer token
- Check in for a visit and send a message, including while offline
- Resolve a sync conflict by keeping the local item or the clinic copy
- Set a PIN, choose an idle timeout, and lock the app
- Request a read-only AI visit summary only after opting in and tapping the request button

**Denied**

- Staff directory search, review-queue filing, and the audit trail
- Changing clinic records except by posting a message or check-in document when the token has `write`
- AI actions that send messages or complete check-in

### Operator / clinic staff

Staff continue to use the web console and API. They issue the patient token, start the HTTPS API, and decide whether the AI kill switch is on. The mobile app never elevates a `read` token to `write`.

## 3. Workflow use cases

### Review upcoming and past visits

1. Open **Visits**. Upcoming appointments appear first; past appointments appear below.
2. Each card shows the synthetic appointment id, start time, and instructions from `GET /appointments`.

![Figure 4: Visits list with upcoming and past synthetic appointments](screenshots/04_visits_list.png)

*Figure 4. Visits list. Upcoming visits are APT-DEMO-001 and APT-DEMO-002; APT-DEMO-000 is a past synthetic visit.*

3. Choose **View visit** to read the full instructions.

![Figure 5: Visit detail for APT-DEMO-001](screenshots/05_visit_detail.png)

*Figure 5. Visit detail. Start check-in from this screen when you are ready.*

### Read messages and open a conversation

1. Open **Messages**. Clinic notes appear in chronological order with a delivery state.
2. Tap a message to open the conversation view.

![Figure 6: Messages list with delivery state](screenshots/06_messages_list.png)

*Figure 6. Messages list. Each card shows the summary, body and delivery state.*

![Figure 7: Conversation view for a synthetic clinic reminder](screenshots/07_conversation.png)

*Figure 7. Conversation view. The clinic reminder is synthetic and marked synced.*

### Compose a message, including offline

1. Choose **New message**.
2. Write the note and choose **Send**. If the phone is offline, the item stays **queued** and retries later. Nothing is dropped.

![Figure 8: New message composer with queued sync state](screenshots/08_message_composer.png)

*Figure 8. Message composer. The sync-state indicator shows queued while the outbox waits to send.*

### Patient check-in

1. From a visit card or visit detail, choose **Check in**.
2. Add arrival notes, tick the confirmation box, and choose **Submit check-in**.
3. The app queues a `patient-check-in` document with a client request id.

![Figure 9: Patient check-in with confirmation](screenshots/09_check_in.png)

*Figure 9. Check-in workflow. Submit stays disabled until the confirmation box is ticked.*

### Offline outbox and conflict resolution

If the clinic record changed while a check-in was offline, the queue marks the item **conflict**. Choose **Keep mine** to retry against the new clinic copy, or **Keep clinic** to accept the server state. The app never silently discards or duplicates the item.

![Figure 10: Sync queue with a conflict and a queued message](screenshots/10_outbox_conflict.png)

*Figure 10. Offline outbox. The conflict card offers Keep mine and Keep clinic. A queued message remains visible.*

### Optional read-only AI

AI is off by default. Open **Settings**, enable the helper only when the operator has started the AI web service with `REPO_AI_ENABLED=1` and without `REPO_AI_DISABLED=1`. Then open **Visit summary helper** and tap **Request advisory visit summary**.

![Figure 11: Read-only AI advisory summary](screenshots/12_ai_advisory.png)

*Figure 11. Advisory state. The summary is read-only. Nothing is changed and no message is sent.*

If you have not opted in, or the clinic AI kill switch is off, the helper shows the disabled state.

![Figure 12: AI assistance off](screenshots/13_ai_disabled.png)

*Figure 12. AI-disabled state. The helper explains that it stays off until you opt in and the backend AI switch is on.*

## 4. Security and privacy

Open **Settings** to change the PIN, idle timeout, and lock-on-background behaviour.

![Figure 13: Security and privacy settings](screenshots/11_security_settings.png)

*Figure 13. Security settings. Idle timeout, lock-on-background, optional AI, and the non-clinical disclaimer are shown together.*

- Tokens and the SQLCipher database key stay in the Keychain or Keystore.
- Release builds require HTTPS. Optional certificate pins reject a mismatched clinic certificate.
- The app locks after the idle timeout and, when enabled, as soon as it goes to the background.
- Screenshots and cloud backups are blocked on device.
- Logs never include tokens, names, or message bodies.

## 5. Offline troubleshooting

| What you see | What it means and what to do |
|---|---|
| Delivery: queued | The message or check-in is stored on the phone and will retry. Leave the app signed in. |
| Delivery: failed | The clinic service could not be reached or rejected the item. Choose **Retry failed sync items**. |
| conflict | The clinic copy changed while you were offline. Choose **Keep mine** or **Keep clinic**. |
| Your session ended | Sign in again. Unsent items stay in the queue. |
| AI assistance is off | Opt in only if the operator enabled the AI service. The rest of the app works without AI. |
| Cleartext HTTP rejected | Use an HTTPS clinic URL. Loopback HTTP is for debug only. |

## 6. Accessibility

- Text scales with the system Dynamic Type / font-size setting, up to 200%.
- TalkBack and VoiceOver use the visible labels on buttons, fields and the disclaimer banner.
- Tap targets are at least 48 dp / 44 pt.
- Focus order follows the visual order: disclaimer, content, then the bottom navigation.
- High-contrast clinical colours are used for body text, buttons and error messages.

## 7. Regenerating screenshots

From the repository root:

```bash
cd mobile
flutter pub get
flutter test test/screenshot_manual_test.dart
```

The test loads Roboto through `FontLoader`, renders each screen from the real Flutter widgets, and writes PNGs to `mobile/docs/screenshots/`. `flutter test` in CI also runs this capture so the screens stay reproducible.

---

Copyright 2026 Roy Woods. Synthetic example data only.
