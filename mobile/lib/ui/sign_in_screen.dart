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
  final TextEditingController _token = TextEditingController();
  final TextEditingController _patient = TextEditingController(text: '1');
  final TextEditingController _ai = TextEditingController();

  @override
  void dispose() {
    _url.dispose();
    _token.dispose();
    _patient.dispose();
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
          const Text('Use the access token and patient id issued by your operator. Tokens stay in the device keystore.'),
          const SizedBox(height: 16),
          TextField(controller: _url, decoration: const InputDecoration(labelText: 'Server URL')),
          const SizedBox(height: 12),
          TextField(
            controller: _token,
            obscureText: true,
            decoration: const InputDecoration(labelText: 'Access token'),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _patient,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'Patient id'),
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
                      personId: int.tryParse(_patient.text) ?? 0,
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
