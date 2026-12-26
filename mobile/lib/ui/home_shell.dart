// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../data/outbox.dart';
import '../state/app_controller.dart';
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
    final pages = <Widget>[
      VisitsPage(controller: widget.controller),
      MessagesPage(controller: widget.controller),
      TasksPage(controller: widget.controller),
      SettingsPage(controller: widget.controller),
    ];
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: <Widget>[
            const DisclaimerBanner(),
            if (widget.controller.banner != null)
              MaterialBanner(
                content: Text(widget.controller.banner!),
                actions: <Widget>[
                  TextButton(onPressed: widget.controller.refresh, child: const Text('Retry')),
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

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      onRefresh: controller.refresh,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          Text('Upcoming visits', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text(controller.patient?.displayName ?? 'Patient'),
          const SizedBox(height: 12),
          if (controller.appointments.isEmpty) const Text('No upcoming visits.'),
          ...controller.appointments.map((Appointment a) {
            return Card(
              child: ListTile(
                contentPadding: const EdgeInsets.all(16),
                title: Text(a.startsAt),
                subtitle: Text(a.remarks.isEmpty ? 'No instructions listed.' : a.remarks),
                trailing: Semantics(
                  button: true,
                  label: 'Check in for visit ${a.appointmentId}',
                  child: FilledButton(
                    onPressed: () => controller.submitCheckIn(appointmentId: a.appointmentId, notes: 'Ready for visit'),
                    child: const Text('Check in'),
                  ),
                ),
              ),
            );
          }),
        ],
      ),
    );
  }
}

class MessagesPage extends StatefulWidget {
  const MessagesPage({super.key, required this.controller});
  final AppController controller;

  @override
  State<MessagesPage> createState() => _MessagesPageState();
}

class _MessagesPageState extends State<MessagesPage> {
  final TextEditingController _composer = TextEditingController();

  @override
  void dispose() {
    _composer.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return Column(
      children: <Widget>[
        Expanded(
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: <Widget>[
              Text('Messages', style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 8),
              ...c.messages.map((ClinicalDocument d) {
                final pending = c.outbox.where((OutboxItem o) => d.summary.contains(o.id)).toList();
                final state = pending.isEmpty ? 'synced' : pending.first.state.name;
                return Card(
                  child: ListTile(
                    title: Text(d.summary.replaceAll(RegExp(r'\s*\[vt:[^\]]+\]'), '')),
                    subtitle: Text('${d.text}\nDelivery: $state'),
                    isThreeLine: true,
                  ),
                );
              }),
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: <Widget>[
              Expanded(
                child: TextField(
                  controller: _composer,
                  minLines: 1,
                  maxLines: 4,
                  decoration: const InputDecoration(labelText: 'Write a message'),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(
                onPressed: () async {
                  final text = _composer.text;
                  _composer.clear();
                  await c.sendMessage(text);
                },
                child: const Text('Send'),
              ),
            ],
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
        ...controller.outbox.map((OutboxItem item) {
          return ListTile(
            title: Text('${item.kind.name} · ${item.state.name}'),
            subtitle: Text(item.lastError ?? item.id),
            trailing: item.state == SyncState.conflict
                ? Wrap(
                    children: <Widget>[
                      TextButton(
                        onPressed: () => controller.resolveConflict(item, keepLocal: true),
                        child: const Text('Keep mine'),
                      ),
                      TextButton(
                        onPressed: () => controller.resolveConflict(item, keepLocal: false),
                        child: const Text('Keep clinic'),
                      ),
                    ],
                  )
                : null,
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
        SwitchListTile(
          title: const Text('Enable optional read-only AI helper'),
          subtitle: const Text('Off by default. Hidden when the clinic AI switch is off.'),
          value: c.config.aiOptIn,
          onChanged: (bool v) {
            c.config = c.config.copyWith(aiOptIn: v);
            c.refresh();
          },
        ),
        if (c.config.aiOptIn && c.aiBackendAvailable)
          FilledButton(
            onPressed: () => c.requestAiSummary(humanApproved: true),
            child: const Text('Request advisory visit summary'),
          ),
        if (c.aiSummary != null) Text(c.aiSummary!),
        const SizedBox(height: 12),
        OutlinedButton(onPressed: c.retryFailed, child: const Text('Retry failed sync items')),
        OutlinedButton(onPressed: c.lockNow, child: const Text('Lock now')),
        OutlinedButton(onPressed: c.signOut, child: const Text('Sign out')),
        const SizedBox(height: 16),
        const Text('Idle lock: 5 minutes by default. Backgrounding locks the app immediately.'),
      ],
    );
  }
}
