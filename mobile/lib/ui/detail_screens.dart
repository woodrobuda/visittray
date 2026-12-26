// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../data/outbox.dart';
import '../state/app_controller.dart';

class VisitDetailPage extends StatelessWidget {
  const VisitDetailPage({super.key, required this.controller, required this.appointment});
  final AppController controller;
  final Appointment appointment;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Visit detail'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          tooltip: 'Back to visits',
          onPressed: controller.closeVisitDetail,
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          Text(appointment.appointmentId, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text('Starts: ${appointment.startsAt}'),
          const SizedBox(height: 8),
          Text(appointment.remarks.isEmpty ? 'No instructions listed.' : appointment.remarks),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: () => controller.beginCheckIn(appointment),
            child: const Text('Start check-in'),
          ),
        ],
      ),
    );
  }
}

class CheckInPage extends StatefulWidget {
  const CheckInPage({super.key, required this.controller, required this.appointment});
  final AppController controller;
  final Appointment appointment;

  @override
  State<CheckInPage> createState() => _CheckInPageState();
}

class _CheckInPageState extends State<CheckInPage> {
  final TextEditingController _notes = TextEditingController(text: 'Ready for visit');
  bool _confirmed = false;

  @override
  void dispose() {
    _notes.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Patient check-in'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          tooltip: 'Back to visit',
          onPressed: () => widget.controller.openVisitDetail(widget.appointment),
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          Text('Check in for ${widget.appointment.appointmentId}', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text(widget.appointment.remarks),
          const SizedBox(height: 16),
          TextField(
            controller: _notes,
            maxLines: 3,
            decoration: const InputDecoration(labelText: 'Arrival notes'),
          ),
          CheckboxListTile(
            value: _confirmed,
            onChanged: (bool? v) => setState(() => _confirmed = v ?? false),
            title: const Text('I confirm this synthetic check-in'),
            controlAffinity: ListTileControlAffinity.leading,
          ),
          FilledButton(
            onPressed: !_confirmed
                ? null
                : () async {
                    await widget.controller.submitCheckIn(
                      appointmentId: widget.appointment.appointmentId,
                      notes: _notes.text,
                    );
                    widget.controller.closeVisitDetail();
                  },
            child: const Text('Submit check-in'),
          ),
        ],
      ),
    );
  }
}

class ConversationPage extends StatelessWidget {
  const ConversationPage({super.key, required this.controller, required this.document});
  final AppController controller;
  final ClinicalDocument document;

  @override
  Widget build(BuildContext context) {
    final pending = controller.outbox.where((OutboxItem o) => document.summary.contains(o.id)).toList();
    final state = pending.isEmpty ? 'synced' : pending.first.state.name;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Conversation'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          tooltip: 'Back to messages',
          onPressed: controller.closeConversation,
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          Text(document.summary.replaceAll(RegExp(r'\s*\[vt:[^\]]+\]'), ''), style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text(document.createdAt),
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Text(document.text),
            ),
          ),
          const SizedBox(height: 12),
          Text('Delivery: $state'),
        ],
      ),
    );
  }
}

class ComposerPage extends StatefulWidget {
  const ComposerPage({super.key, required this.controller});
  final AppController controller;

  @override
  State<ComposerPage> createState() => _ComposerPageState();
}

class _ComposerPageState extends State<ComposerPage> {
  final TextEditingController _text = TextEditingController();

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final latest = widget.controller.outbox.isEmpty ? null : widget.controller.outbox.last;
    return Scaffold(
      appBar: AppBar(
        title: const Text('New message'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          tooltip: 'Back to messages',
          onPressed: widget.controller.closeConversation,
        ),
      ),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            TextField(
              controller: _text,
              minLines: 4,
              maxLines: 8,
              decoration: const InputDecoration(labelText: 'Message to the clinic'),
            ),
            const SizedBox(height: 12),
            Text('Sync state: ${latest?.state.name ?? 'ready'}'),
            const SizedBox(height: 12),
            FilledButton(
              onPressed: () async {
                await widget.controller.sendMessage(_text.text);
                widget.controller.closeConversation();
              },
              child: const Text('Send'),
            ),
          ],
        ),
      ),
    );
  }
}

class AiAdvisoryPage extends StatelessWidget {
  const AiAdvisoryPage({super.key, required this.controller});
  final AppController controller;

  @override
  Widget build(BuildContext context) {
    final enabled = controller.config.aiOptIn && controller.aiBackendAvailable;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Visit summary helper'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          tooltip: 'Back to settings',
          onPressed: controller.closeAiScreen,
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          const Text('Read-only and advisory. A person must approve any request. AI never sends messages or completes check-in.'),
          const SizedBox(height: 16),
          if (!enabled) ...<Widget>[
            Text('AI assistance is off', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            const Text(
              'The helper stays hidden or disabled when you have not opted in, or when the clinic AI kill switch is off.',
            ),
          ] else ...<Widget>[
            Text('Advisory summary', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            Text(controller.aiSummary ?? 'No summary requested yet.'),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: () => controller.requestAiSummary(humanApproved: true),
              child: const Text('Request advisory visit summary'),
            ),
          ],
        ],
      ),
    );
  }
}
