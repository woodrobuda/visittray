// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import '../state/app_controller.dart';
import 'disclaimer_banner.dart';

class ServerSetupScreen extends StatefulWidget {
  const ServerSetupScreen({super.key, required this.controller});
  final AppController controller;

  @override
  State<ServerSetupScreen> createState() => _ServerSetupScreenState();
}

class _ServerSetupScreenState extends State<ServerSetupScreen> {
  late final TextEditingController _url;
  late final TextEditingController _pins;
  late final TextEditingController _ai;

  @override
  void initState() {
    super.initState();
    _url = TextEditingController(text: widget.controller.config.apiBase.toString());
    _pins = TextEditingController(text: widget.controller.config.tlsPins.join(', '));
    _ai = TextEditingController(text: widget.controller.config.aiBase?.toString() ?? '');
  }

  @override
  void dispose() {
    _url.dispose();
    _pins.dispose();
    _ai.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return Scaffold(
      appBar: AppBar(title: const Text('Visittray')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: <Widget>[
          const DisclaimerBanner(),
          const SizedBox(height: 16),
          Text('Server setup', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          const Text(
            'Release builds require HTTPS. Optional certificate pins are SHA-256 values of the clinic TLS certificate.',
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _url,
            decoration: const InputDecoration(labelText: 'Clinic server URL'),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _pins,
            decoration: const InputDecoration(
              labelText: 'TLS certificate pins (optional)',
              hintText: 'sha256 hex or base64, comma separated',
            ),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _ai,
            decoration: const InputDecoration(labelText: 'Optional AI URL'),
          ),
          const SizedBox(height: 8),
          const Text('Cleartext HTTP is limited to loopback debug sessions.'),
          if (c.banner != null) ...<Widget>[
            const SizedBox(height: 12),
            Text(c.banner!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: 16),
          FilledButton(
            onPressed: () => c.completeServerSetup(
              serverUrl: _url.text,
              tlsPins: _pins.text,
              aiUrl: _ai.text,
            ),
            child: const Text('Continue to sign-in'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(onPressed: c.startDemo, child: const Text('Open synthetic demo')),
        ],
      ),
    );
  }
}
