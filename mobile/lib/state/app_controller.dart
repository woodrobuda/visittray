// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../api/ai_client.dart';
import '../api/http_transport.dart';
import '../api/models.dart';
import '../api/visittray_client.dart';
import '../config/app_config.dart';
import '../data/checksum.dart';
import '../data/local_store.dart';
import '../data/outbox.dart';
import '../data/sync_engine.dart';
import '../security/app_lock.dart';
import '../security/input_validation.dart';
import '../security/redacting_logger.dart';
import '../security/secure_vault.dart';
import '../security/tls_policy.dart';

class AppController extends ChangeNotifier {
  AppController({
    required this.config,
    required this.vault,
    required this.store,
    required this.logger,
    required this.lock,
    HttpTransport? transport,
    this.assetLoader,
  }) : transport = transport ??
            IoHttpTransport(
              tls: TlsPolicy(allowCleartext: config.allowCleartext, spkiPins: config.tlsPins),
              logger: logger,
            ) {
    sync = SyncEngine(store: store, logger: logger);
  }

  AppConfig config;
  final SecureVault vault;
  final LocalStore store;
  final RedactingLogger logger;
  final AppLockController lock;
  final HttpTransport transport;
  final Future<String> Function(String asset)? assetLoader;
  late final SyncEngine sync;

  bool signedIn = false;
  bool serverSetupComplete = false;
  bool busy = false;
  bool lockOnBackground = true;
  String? banner;
  Appointment? openVisit;
  ClinicalDocument? openMessage;
  bool composingMessage = false;
  bool checkingIn = false;
  bool showingAi = false;
  String? token;
  String? refreshToken;
  int? patientId;
  int? providerId;
  Person? patient;
  List<Appointment> appointments = <Appointment>[];
  List<ClinicalDocument> documents = <ClinicalDocument>[];
  List<Map<String, dynamic>> learning = <Map<String, dynamic>>[];
  List<Map<String, dynamic>> notices = <Map<String, dynamic>>[];
  Map<String, dynamic>? openLearning;
  List<OutboxItem> outbox = <OutboxItem>[];
  Set<String> completedTasks = <String>{};
  bool aiBackendAvailable = false;
  String? aiSummary;
  bool privacyShield = false;

  List<ClinicalDocument> get messages {
    final items = documents.where((ClinicalDocument d) => d.isPatientMessage || d.documentType == 'visit-summary').toList();
    items.sort((ClinicalDocument a, ClinicalDocument b) => a.createdAt.compareTo(b.createdAt));
    return items;
  }

  List<ClinicalDocument> get checkIns => documents.where((ClinicalDocument d) => d.isCheckIn).toList();

  Future<void> bootstrap() async {
    await store.open();
    await lock.load();
    token = await vault.read(VaultKeys.token);
    refreshToken = await vault.read(VaultKeys.refreshToken);
    patient = await store.readPerson();
    appointments = await store.readAppointments();
    documents = await store.readDocuments();
    outbox = await store.readOutbox();
    completedTasks = await store.readCompletedTasks();
    signedIn = token != null && patient != null;
    if (config.demoMode && !signedIn) {
      await startDemo();
    } else if (signedIn) {
      serverSetupComplete = true;
      await refresh();
    }
    notifyListeners();
  }

  Future<void> startDemo() async {
    final raw = assetLoader != null
        ? await assetLoader!('assets/fixtures/synthetic_demo.json')
        : await rootBundle.loadString('assets/fixtures/synthetic_demo.json');
    final data = json.decode(raw) as Map<String, dynamic>;
    patient = Person.fromJson(Map<String, dynamic>.from(data['patient'] as Map));
    patientId = patient!.personId;
    providerId = (data['provider'] as Map)['person_id'] as int;
    appointments = (data['appointments'] as List<dynamic>)
        .map((dynamic e) => Appointment.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    documents = (data['documents'] as List<dynamic>)
        .map((dynamic e) => ClinicalDocument.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    await store.savePerson(patient!);
    await store.saveAppointments(appointments);
    await store.saveDocuments(documents);
    signedIn = true;
    serverSetupComplete = true;
    config = config.copyWith(demoMode: true);
    banner = 'Synthetic demo is active. No live clinic connection.';
    logger.info('demo_started');
    notifyListeners();
  }

  void completeServerSetup({
    required String serverUrl,
    required String tlsPins,
    String? aiUrl,
  }) {
    try {
      final uri = InputValidation.serverUrl(serverUrl, allowCleartext: config.allowCleartext);
      final pins = tlsPins
          .split(RegExp(r'[\s,]+'))
          .map((String s) => s.trim())
          .where((String s) => s.isNotEmpty)
          .toList();
      config = config.copyWith(
        apiBase: uri,
        tlsPins: pins,
        demoMode: false,
        aiBase: aiUrl == null || aiUrl.trim().isEmpty
            ? null
            : InputValidation.serverUrl(aiUrl, allowCleartext: config.allowCleartext),
        clearAiBase: aiUrl == null || aiUrl.trim().isEmpty,
      );
      serverSetupComplete = true;
      banner = null;
    } on ValidationException catch (err) {
      banner = err.message;
    }
    notifyListeners();
  }

  Future<void> signIn({
    required String serverUrl,
    String rawToken = '',
    String enrollmentCode = '',
    int personId = 0,
    int? clinicProviderId,
    String? aiUrl,
  }) async {
    busy = true;
    banner = null;
    notifyListeners();
    try {
      final uri = InputValidation.serverUrl(serverUrl, allowCleartext: config.allowCleartext);
      config = config.copyWith(
        apiBase: uri,
        demoMode: false,
        aiBase: aiUrl == null || aiUrl.trim().isEmpty
            ? null
            : InputValidation.serverUrl(aiUrl, allowCleartext: config.allowCleartext),
        clearAiBase: aiUrl == null || aiUrl.trim().isEmpty,
      );
      final client = VisittrayClient(
        transport: transport,
        baseUrl: uri,
        token: '',
        onTokens: (String access, String refresh) async {
          token = access;
          refreshToken = refresh;
          await vault.write(VaultKeys.token, access);
          await vault.write(VaultKeys.refreshToken, refresh);
        },
      );
      await client.health();
      if (enrollmentCode.trim().isNotEmpty) {
        final session = await client.enroll(code: enrollmentCode.trim());
        token = session['access_token'] as String;
        refreshToken = session['refresh_token'] as String;
        patientId = session['person_id'] as int;
      } else {
        token = InputValidation.token(rawToken);
        client.token = token!;
        final me = await client.me();
        patientId = (me['subject_person_id'] as int?) ?? personId;
      }
      client.token = token!;
      client.refreshToken = refreshToken;
      patient = await client.getPerson(patientId!);
      providerId = clinicProviderId ?? 2;
      await vault.write(VaultKeys.token, token!);
      if (refreshToken != null) {
        await vault.write(VaultKeys.refreshToken, refreshToken!);
      }
      signedIn = true;
      await refresh();
    } on ValidationException catch (err) {
      banner = err.message;
    } on ApiException catch (err) {
      banner = err.unauthorized ? 'That access token was not accepted.' : 'Could not sign in. Check the server address.';
      logger.warn('sign_in_failed', <String, Object?>{'status': err.status});
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<void> signOut() async {
    await vault.delete(VaultKeys.token);
    await vault.delete(VaultKeys.refreshToken);
    token = null;
    refreshToken = null;
    signedIn = false;
    serverSetupComplete = false;
    openVisit = null;
    openMessage = null;
    composingMessage = false;
    checkingIn = false;
    showingAi = false;
    aiSummary = null;
    logger.info('signed_out');
    notifyListeners();
  }

  VisittrayClient? get _client {
    if (token == null || config.demoMode) {
      return null;
    }
    return VisittrayClient(
      transport: transport,
      baseUrl: config.apiBase,
      token: token!,
      refreshToken: refreshToken,
      onTokens: (String access, String refresh) async {
        token = access;
        refreshToken = refresh;
        await vault.write(VaultKeys.token, access);
        await vault.write(VaultKeys.refreshToken, refresh);
      },
    );
  }

  Future<void> refresh() async {
    final client = _client;
    if (client == null || patientId == null) {
      outbox = await store.readOutbox();
      notifyListeners();
      return;
    }
    try {
      appointments = await client.listAppointments(patientId: patientId!);
      documents = await client.listDocuments(patientId: patientId!);
      learning = await client.listLearning();
      notices = await client.listNotifications();
      await store.saveAppointments(appointments);
      await store.saveDocuments(documents);
      sync.client = client;
      outbox = await sync.syncPending();
      await _probeAi();
      banner = null;
    } on ApiException catch (err) {
      if (err.unauthorized) {
        banner = 'Your session ended. Sign in again. Unsent items stay in the queue.';
        await vault.delete(VaultKeys.token);
        await vault.delete(VaultKeys.refreshToken);
        signedIn = false;
      } else {
        banner = 'Showing the last saved copy. Pull to refresh when you are back online.';
      }
      logger.warn('refresh_failed', <String, Object?>{'status': err.status});
    }
    notifyListeners();
  }

  Future<void> sendMessage(String text) async {
    final body = InputValidation.text(text, 'message', maxLength: 4000, required: true);
    final id = clientRequestId();
    final item = OutboxItem(
      id: id,
      kind: OutboxKind.message,
      createdAt: DateTime.now().toUtc().toIso8601String(),
      payload: <String, dynamic>{
        'patient_id': patientId ?? patient?.personId ?? 1,
        'provider_id': providerId ?? 2,
        'document_type': 'patient-message',
        'summary': stampSummary('Patient message', id),
        'text': body,
      },
      baseChecksum: resourceChecksum(documents.map((ClinicalDocument d) => d.toJson()).toList()),
    );
    await store.upsertOutbox(item);
    documents = <ClinicalDocument>[
      ClinicalDocument(
        documentId: -outbox.length - 1,
        patientId: item.payload['patient_id'] as int,
        providerId: item.payload['provider_id'] as int,
        createdAt: item.createdAt,
        documentType: 'patient-message',
        summary: item.payload['summary'] as String,
        text: body,
      ),
      ...documents,
    ];
    await store.saveDocuments(documents);
    outbox = await store.readOutbox();
    notifyListeners();
    if (!config.demoMode) {
      sync.client = _client;
      outbox = await sync.syncPending();
      documents = await store.readDocuments();
    } else {
      item.state = SyncState.synced;
      await store.upsertOutbox(item);
      outbox = await store.readOutbox();
    }
    notifyListeners();
  }

  Future<void> submitCheckIn({required String appointmentId, required String notes}) async {
    final id = clientRequestId();
    final item = OutboxItem(
      id: id,
      kind: OutboxKind.checkIn,
      createdAt: DateTime.now().toUtc().toIso8601String(),
      payload: <String, dynamic>{
        'patient_id': patientId ?? patient?.personId ?? 1,
        'provider_id': providerId ?? 2,
        'document_type': 'patient-check-in',
        'summary': stampSummary('Check-in $appointmentId', id),
        'text': InputValidation.text(notes, 'notes', maxLength: 2000),
      },
      baseChecksum: resourceChecksum(documents.map((ClinicalDocument d) => d.toJson()).toList()),
    );
    await store.upsertOutbox(item);
    completedTasks.add('checkin-$appointmentId');
    await store.saveCompletedTasks(completedTasks);
    outbox = await store.readOutbox();
    notifyListeners();
    if (!config.demoMode) {
      sync.client = _client;
      outbox = await sync.syncPending();
    } else {
      item.state = SyncState.synced;
      await store.upsertOutbox(item);
      outbox = await store.readOutbox();
    }
    notifyListeners();
  }

  Future<void> toggleTask(String taskId) async {
    if (completedTasks.contains(taskId)) {
      completedTasks.remove(taskId);
    } else {
      completedTasks.add(taskId);
    }
    await store.saveCompletedTasks(completedTasks);
    notifyListeners();
  }

  Future<void> resolveConflict(OutboxItem item, {required bool keepLocal}) async {
    await sync.resolveConflict(item, keepLocal: keepLocal);
    outbox = await store.readOutbox();
    documents = await store.readDocuments();
    notifyListeners();
  }

  Future<void> retryFailed() async {
    for (final item in await store.readOutbox()) {
      if (item.state == SyncState.failed) {
        item.state = SyncState.queued;
        item.nextAttemptAt = null;
        await store.upsertOutbox(item);
      }
    }
    sync.client = _client;
    outbox = await sync.syncPending();
    notifyListeners();
  }

  Future<void> _probeAi() async {
    aiBackendAvailable = false;
    if (!config.aiOptIn || config.aiBase == null || token == null) {
      return;
    }
    final ai = AiClient(transport: transport, baseUrl: config.aiBase!, token: token!);
    final health = await ai.probe();
    aiBackendAvailable = health.available && health.backendEnabled;
  }

  Future<void> requestAiSummary({required bool humanApproved}) async {
    if (!humanApproved) {
      banner = 'AI summaries stay hidden until you approve a read-only request.';
      notifyListeners();
      return;
    }
    if (!config.aiOptIn || !aiBackendAvailable || token == null || config.aiBase == null) {
      banner = 'AI assistance is off.';
      notifyListeners();
      return;
    }
    final ai = AiClient(transport: transport, baseUrl: config.aiBase!, token: token!);
    aiSummary = await ai.summarize(
      prompt: 'Provide a read-only advisory summary of upcoming appointments and visit status. Do not propose sending messages.',
    );
    notifyListeners();
  }

  void setPrivacyShield(bool visible) {
    privacyShield = visible;
    notifyListeners();
  }

  void onBackgrounded() {
    lock.onBackgrounded();
    privacyShield = true;
    notifyListeners();
  }

  void onResumed() {
    privacyShield = false;
    lock.evaluateIdle();
    notifyListeners();
  }

  void touch() {
    lock.touch();
    lock.evaluateIdle();
    notifyListeners();
  }

  void lockNow() {
    lock.lock();
    notifyListeners();
  }

  void setIdleTimeout(Duration timeout) {
    config = config.copyWith(idleTimeout: timeout);
    lock.idleTimeout = timeout;
    notifyListeners();
  }

  void openVisitDetail(Appointment appointment) {
    openVisit = appointment;
    checkingIn = false;
    notifyListeners();
  }

  void closeVisitDetail() {
    openVisit = null;
    checkingIn = false;
    notifyListeners();
  }

  void beginCheckIn(Appointment appointment) {
    openVisit = appointment;
    checkingIn = true;
    notifyListeners();
  }

  Future<void> openLearningItem(Map<String, dynamic> item) async {
    final client = _client;
    if (client == null) {
      openLearning = item;
      notifyListeners();
      return;
    }
    openLearning = await client.getLearning(item['item_id'] as int);
    notifyListeners();
    await client.recordLearningRead(item['item_id'] as int);
  }

  void closeLearning() {
    openLearning = null;
    notifyListeners();
  }

  void openConversation(ClinicalDocument document) {
    openMessage = document;
    composingMessage = false;
    notifyListeners();
    final client = _client;
    if (client != null && document.documentId > 0) {
      client.recordReadEvent(document.documentId).catchError((Object _) {});
    }
  }

  void closeConversation() {
    openMessage = null;
    composingMessage = false;
    notifyListeners();
  }

  void beginCompose() {
    composingMessage = true;
    notifyListeners();
  }

  void openAiScreen() {
    showingAi = true;
    notifyListeners();
  }

  void closeAiScreen() {
    showingAi = false;
    notifyListeners();
  }

  List<Appointment> get upcomingVisits {
    final now = DateTime.now().toUtc();
    return appointments.where((Appointment a) {
      final starts = DateTime.tryParse(a.startsAt)?.toUtc();
      return starts == null || !starts.isBefore(now);
    }).toList();
  }

  List<Appointment> get pastVisits {
    final now = DateTime.now().toUtc();
    return appointments.where((Appointment a) {
      final starts = DateTime.tryParse(a.startsAt)?.toUtc();
      return starts != null && starts.isBefore(now);
    }).toList();
  }
}
