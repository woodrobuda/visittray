// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';
import 'package:local_auth/local_auth.dart';

import '../security/input_validation.dart';
import '../state/app_controller.dart';
import 'disclaimer_banner.dart';

class LockScreen extends StatefulWidget {
  const LockScreen({super.key, required this.controller});
  final AppController controller;

  @override
  State<LockScreen> createState() => _LockScreenState();
}

class _LockScreenState extends State<LockScreen> {
  final TextEditingController _pin = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _pin.dispose();
    super.dispose();
  }

  Future<void> _unlockPin() async {
    try {
      final pin = InputValidation.pin(_pin.text);
      final ok = await widget.controller.lock.unlockWithPin(pin);
      if (!ok) {
        setState(() => _error = 'That PIN did not match.');
        return;
      }
      widget.controller.touch();
    } on ValidationException catch (err) {
      setState(() => _error = err.message);
    }
  }

  Future<void> _unlockBiometric() async {
    try {
      final auth = LocalAuthentication();
      final ok = await auth.authenticate(localizedReason: 'Unlock Visittray');
      if (ok) {
        widget.controller.lock.unlockWithBiometricSuccess();
        widget.controller.touch();
      }
    } catch (_) {
      setState(() => _error = 'Biometric unlock is unavailable. Use your PIN.');
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: <Widget>[
            const DisclaimerBanner(),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    Text('Visittray locked', style: Theme.of(context).textTheme.titleLarge),
                    const SizedBox(height: 8),
                    const Text('Enter your PIN to continue. Session data stays on this device.'),
                    const SizedBox(height: 24),
                    TextField(
                      controller: _pin,
                      obscureText: true,
                      keyboardType: TextInputType.number,
                      decoration: const InputDecoration(labelText: 'PIN'),
                      onSubmitted: (_) => _unlockPin(),
                    ),
                    if (_error != null) ...<Widget>[
                      const SizedBox(height: 8),
                      Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                    ],
                    const SizedBox(height: 16),
                    FilledButton(onPressed: _unlockPin, child: const Text('Unlock')),
                    const SizedBox(height: 8),
                    OutlinedButton(onPressed: _unlockBiometric, child: const Text('Use biometrics')),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class PinSetupScreen extends StatefulWidget {
  const PinSetupScreen({super.key, required this.controller});
  final AppController controller;

  @override
  State<PinSetupScreen> createState() => _PinSetupScreenState();
}

class _PinSetupScreenState extends State<PinSetupScreen> {
  final TextEditingController _pin = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _pin.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    try {
      await widget.controller.lock.setPin(InputValidation.pin(_pin.text));
      widget.controller.touch();
    } on ValidationException catch (err) {
      setState(() => _error = err.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Set app lock')),
      body: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            const DisclaimerBanner(),
            const SizedBox(height: 16),
            const Text('Choose a 4–12 digit PIN. Visittray locks when idle or backgrounded.'),
            const SizedBox(height: 16),
            TextField(
              controller: _pin,
              obscureText: true,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'New PIN'),
            ),
            if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            const SizedBox(height: 16),
            FilledButton(onPressed: _save, child: const Text('Save PIN')),
          ],
        ),
      ),
    );
  }
}
