// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../data/outbox.dart';
import '../state/app_controller.dart';
import 'detail_screens.dart';
import 'disclaimer_banner.dart';

class HomeShell extends StatefulWidget {
  const HomeShell({super.key, required this.controller});
  final AppController controller;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    if (c.showingAi) {
      return AiAdvisoryPage(controller: c);
    }
    if (c.checkingIn && c.openVisit != null) {
      return CheckInPage(controller: c, appointment: c.openVisit!);
    }
    if (c.openVisit != null) {
      return VisitDetailPage(controller: c, appointment: c.openVisit!);
    }
    if (c.composingMessage) {
      return ComposerPage(controller: c);
    }
    if (c.openMessage != null) {
      return ConversationPage(controller: c, document: c.openMessage!);
    }
    if (c.openLearning != null) {
      return LearningDetailPage(controller: c);
    }

    final pages = <Widget>[
      VisitsPage(controller: c),
      MessagesPage(controller: c),
      LearningPage(controller: c),
      TasksPage(controller: c),
      SettingsPage(controller: c),
    ];
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: <Widget>[
            const DisclaimerBanner(),
            if (c.banner != null)
              MaterialBanner(
                content: Text(c.banner!),
                actions: <Widget>[
                  TextButton(onPressed: c.refresh, child: const Text('Retry')),
                ],
              ),
            Expanded(child: pages[_index]),
          ],
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (int i) => setState(() => _index = i),
        destinations: const <NavigationDestination>[
          NavigationDestination(icon: Icon(Icons.event), label: 'Visits'),
          NavigationDestination(icon: Icon(Icons.chat_bubble_outline), label: 'Messages'),
          NavigationDestination(icon: Icon(Icons.menu_book_outlined), label: 'Learning'),
          NavigationDestination(icon: Icon(Icons.checklist), label: 'Tasks'),
          NavigationDestination(icon: Icon(Icons.security), label: 'Settings'),
        ],
      ),
    );
  }
}

class VisitsPage extends StatelessWidget {
  const VisitsPage({super.key, required this.controller});
  final AppController controller;

  Widget _card(BuildContext context, Appointment a) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(a.appointmentId, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 4),
            Text(a.startsAt),
            const SizedBox(height: 8),
            Text(a.remarks.isEmpty ? 'No instructions listed.' : a.remarks),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: <Widget>[
                OutlinedButton(
                  onPressed: () => controller.openVisitDetail(a),
                  child: const Text('View visit'),
                ),
                FilledButton(
                  onPressed: () => controller.beginCheckIn(a),
                  child: const Text('Check in'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final upcoming = controller.upcomingVisits;
    final past = controller.pastVisits;
    return RefreshIndicator(
      onRefresh: controller.refresh,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          Text('Upcoming visits', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text(controller.patient?.displayName ?? 'Patient'),
          const SizedBox(height: 12),
          if (upcoming.isEmpty) const Text('No upcoming visits.'),
          ...upcoming.map((Appointment a) => _card(context, a)),
          const SizedBox(height: 16),
          Text('Past visits', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          if (past.isEmpty) const Text('No past visits.'),
          ...past.map((Appointment a) => _card(context, a)),
        ],
      ),
    );
  }
}

class MessagesPage extends StatelessWidget {
  const MessagesPage({super.key, required this.controller});
  final AppController controller;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: <Widget>[
        Expanded(
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: <Widget>[
              Text('Messages', style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 8),
              ...controller.messages.map((ClinicalDocument d) {
                final pending = controller.outbox.where((OutboxItem o) => d.summary.contains(o.id)).toList();
                final state = pending.isEmpty ? 'synced' : pending.first.state.name;
                return Card(
                  child: ListTile(
                    title: Text(d.summary.replaceAll(RegExp(r'\s*\[vt:[^\]]+\]'), '')),
                    subtitle: Text('${d.text}\nDelivery: $state'),
                    isThreeLine: true,
                    onTap: () => controller.openConversation(d),
                  ),
                );
              }),
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.all(12),
          child: FilledButton(
            onPressed: controller.beginCompose,
            child: const Text('New message'),
          ),
        ),
      ],
    );
  }
}

class TasksPage extends StatelessWidget {
  const TasksPage({super.key, required this.controller});
  final AppController controller;

  @override
  Widget build(BuildContext context) {
    final tasks = <String>[
      ...controller.appointments.map((Appointment a) => 'checkin-${a.appointmentId}'),
      ...controller.documents
          .where((ClinicalDocument d) => d.request?.status == 'pending')
          .map((ClinicalDocument d) => 'review-doc-${d.documentId}'),
    ];
    return ListView(
      padding: const EdgeInsets.all(16),
      children: <Widget>[
        Text('Tasks and check-in', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        const Text('Complete items before a visit. Undo is available if you tap again.'),
        ...tasks.map((String id) {
          final done = controller.completedTasks.contains(id);
          return CheckboxListTile(
            value: done,
            onChanged: (_) => controller.toggleTask(id),
            title: Text(id.startsWith('checkin-') ? 'Check in for ${id.substring(8)}' : 'Review pending document request'),
            controlAffinity: ListTileControlAffinity.leading,
          );
        }),
        const Divider(),
        Text('Sync queue', style: Theme.of(context).textTheme.titleMedium),
        if (controller.outbox.isEmpty) const Text('No queued items.'),
        ...controller.outbox.map((OutboxItem item) {
          return Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  Text('${item.kind.name} · ${item.state.name}'),
                  Text(item.lastError ?? item.id),
                  if (item.state == SyncState.conflict)
                    Wrap(
                      spacing: 8,
                      children: <Widget>[
                        FilledButton(
                          onPressed: () => controller.resolveConflict(item, keepLocal: true),
                          child: const Text('Keep mine'),
                        ),
                        OutlinedButton(
                          onPressed: () => controller.resolveConflict(item, keepLocal: false),
                          child: const Text('Keep clinic'),
                        ),
                      ],
                    ),
                ],
              ),
            ),
          );
        }),
      ],
    );
  }
}

class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key, required this.controller});
  final AppController controller;

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  final TextEditingController _pin = TextEditingController();

  @override
  void dispose() {
    _pin.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: <Widget>[
        Text('Settings and security', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        Text('Server: ${c.config.demoMode ? 'synthetic demo' : c.config.apiBase}'),
        Text('TLS pins: ${c.config.tlsPins.isEmpty ? 'none configured' : c.config.tlsPins.join(', ')}'),
        const SizedBox(height: 12),
        TextField(
          controller: _pin,
          obscureText: true,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(labelText: 'Set or change PIN'),
        ),
        const SizedBox(height: 8),
        FilledButton(
          onPressed: () async {
            await c.lock.setPin(_pin.text);
            c.touch();
          },
          child: const Text('Save PIN lock'),
        ),
        const SizedBox(height: 8),
        Text('Idle timeout: ${c.config.idleTimeout.inMinutes} minutes'),
        Wrap(
          spacing: 8,
          children: <Widget>[
            OutlinedButton(onPressed: () => c.setIdleTimeout(const Duration(minutes: 2)), child: const Text('2 min')),
            OutlinedButton(onPressed: () => c.setIdleTimeout(const Duration(minutes: 5)), child: const Text('5 min')),
            OutlinedButton(onPressed: () => c.setIdleTimeout(const Duration(minutes: 15)), child: const Text('15 min')),
          ],
        ),
        SwitchListTile(
          title: const Text('Lock when the app goes to the background'),
          value: c.lockOnBackground,
          onChanged: (bool v) {
            c.lockOnBackground = v;
            c.touch();
          },
        ),
        SwitchListTile(
          title: const Text('Enable optional read-only AI helper'),
          subtitle: const Text('Off by default. Hidden when the clinic AI switch is off.'),
          value: c.config.aiOptIn,
          onChanged: (bool v) {
            c.config = c.config.copyWith(aiOptIn: v);
            c.refresh();
          },
        ),
        OutlinedButton(onPressed: c.openAiScreen, child: const Text('Open visit summary helper')),
        const SizedBox(height: 12),
        OutlinedButton(onPressed: c.retryFailed, child: const Text('Retry failed sync items')),
        OutlinedButton(onPressed: c.lockNow, child: const Text('Lock now')),
        OutlinedButton(onPressed: c.signOut, child: const Text('Sign out')),
        const SizedBox(height: 16),
        const Text('Non-clinical / research use only. Synthetic data only. Screenshots and backups are blocked on device.'),
      ],
    );
  }
}

class LearningPage extends StatelessWidget {
  const LearningPage({super.key, required this.controller});
  final AppController controller;

  @override
  Widget build(BuildContext context) {
    final results = controller.documents
        .where((ClinicalDocument d) =>
            d.documentType == 'lab-summary' || d.documentType == 'diagnosis-notice' || d.documentType == 'visit-summary')
        .toList();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: <Widget>[
        Text('Released items', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        const Text('Synthetic demonstration, not clinical decision support.'),
        const SizedBox(height: 12),
        if (controller.notices.isNotEmpty)
          ...controller.notices.map((Map<String, dynamic> n) => ListTile(
                title: Text(n['text'] as String? ?? 'A new item is available'),
                subtitle: const Text('Content-free notice'),
              )),
        Text('Results and notices', style: Theme.of(context).textTheme.titleMedium),
        if (results.isEmpty) const Text('No released results yet.'),
        ...results.map((ClinicalDocument d) => ListTile(
              title: Text(d.summary.isEmpty ? d.documentType : d.summary),
              subtitle: Text(d.documentType == 'diagnosis-notice'
                  ? 'Synthetic demonstration, not clinical decision support'
                  : d.documentType),
              onTap: () => controller.openConversation(d),
            )),
        const SizedBox(height: 12),
        Text('Learning', style: Theme.of(context).textTheme.titleMedium),
        if (controller.learning.isEmpty) const Text('No learning items yet.'),
        ...controller.learning.map((Map<String, dynamic> item) => ListTile(
              title: Text(item['title'] as String? ?? 'Learning item'),
              subtitle: Text(item['notice'] as String? ?? 'Synthetic demonstration, not clinical decision support'),
              onTap: () => controller.openLearningItem(item),
            )),
      ],
    );
  }
}

class LearningDetailPage extends StatelessWidget {
  const LearningDetailPage({super.key, required this.controller});
  final AppController controller;

  @override
  Widget build(BuildContext context) {
    final item = controller.openLearning ?? <String, dynamic>{};
    return Scaffold(
      appBar: AppBar(
        title: Text(item['title'] as String? ?? 'Learning'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          tooltip: 'Back to learning',
          onPressed: controller.closeLearning,
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          const Text('Synthetic demonstration, not clinical decision support.'),
          const SizedBox(height: 8),
          const Text('Observed access only. Does not indicate understanding.'),
          const SizedBox(height: 16),
          Text(item['body'] as String? ?? ''),
        ],
      ),
    );
  }
}
