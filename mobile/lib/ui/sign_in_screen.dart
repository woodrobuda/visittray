// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import '../state/app_controller.dart';
import 'disclaimer_banner.dart';

class SignInScreen extends StatefulWidget {
  const SignInScreen({super.key, required this.controller});
  final AppController controller;

  @override
  State<SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<SignInScreen> {
  final TextEditingController _url = TextEditingController(text: 'https://127.0.0.1:8082');
  final TextEditingController _code = TextEditingController();
  final TextEditingController _token = TextEditingController();
  final TextEditingController _ai = TextEditingController();

  @override
  void dispose() {
    _url.dispose();
    _code.dispose();
    _token.dispose();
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
          Text('Patient sign-in', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          const Text(
            'Enter the single-use enrollment code from your operator. '
            'The app stores short-lived tokens in the device keystore and refreshes them when they expire. '
            'Synthetic demonstration, not clinical decision support.',
          ),
          const SizedBox(height: 16),
          TextField(controller: _url, decoration: const InputDecoration(labelText: 'Server URL')),
          const SizedBox(height: 12),
          TextField(
            controller: _code,
            decoration: const InputDecoration(labelText: 'Enrollment code'),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _token,
            obscureText: true,
            decoration: const InputDecoration(labelText: 'Or paste a patient access token'),
          ),
          const SizedBox(height: 12),
          TextField(controller: _ai, decoration: const InputDecoration(labelText: 'Optional AI URL (off unless enabled)')),
          if (c.banner != null) ...<Widget>[
            const SizedBox(height: 12),
            Text(c.banner!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: 16),
          FilledButton(
            onPressed: c.busy
                ? null
                : () => c.signIn(
                      serverUrl: _url.text,
                      rawToken: _token.text,
                      enrollmentCode: _code.text,
                      aiUrl: _ai.text,
                    ),
            child: Text(c.busy ? 'Signing in…' : 'Sign in'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(onPressed: c.startDemo, child: const Text('Open synthetic demo')),
        ],
      ),
    );
  }
}
