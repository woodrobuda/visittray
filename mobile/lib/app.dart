// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

import 'package:material_ui/material_ui.dart';

import 'state/app_controller.dart';
import 'theme/visittray_theme.dart';
import 'ui/home_shell.dart';
import 'ui/lock_screen.dart';
import 'ui/server_setup_screen.dart';
import 'ui/sign_in_screen.dart';

class VisittrayApp extends StatefulWidget {
  const VisittrayApp({super.key, required this.controller});
  final AppController controller;

  @override
  State<VisittrayApp> createState() => _VisittrayAppState();
}

class _VisittrayAppState extends State<VisittrayApp> with WidgetsBindingObserver {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.controller.addListener(_onChange);
    widget.controller.bootstrap();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.controller.removeListener(_onChange);
    super.dispose();
  }

  void _onChange() => setState(() {});

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused || state == AppLifecycleState.inactive) {
      if (widget.controller.lockOnBackground) {
        widget.controller.onBackgrounded();
      } else {
        widget.controller.setPrivacyShield(true);
      }
    } else if (state == AppLifecycleState.resumed) {
      widget.controller.onResumed();
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    Widget home;
    if (!c.signedIn && !c.serverSetupComplete) {
      home = ServerSetupScreen(controller: c);
    } else if (!c.signedIn) {
      home = SignInScreen(controller: c);
    } else if (!c.lock.pinConfigured) {
      home = PinSetupScreen(controller: c);
    } else if (c.lock.locked) {
      home = LockScreen(controller: c);
    } else {
      home = HomeShell(controller: c);
    }
    return MaterialApp(
      title: 'Visittray',
      debugShowCheckedModeBanner: false,
      theme: VisittrayTheme.light(),
      builder: (BuildContext context, Widget? child) {
        final media = MediaQuery.of(context);
        return MediaQuery(
          data: media.copyWith(textScaler: media.textScaler.clamp(maxScaleFactor: 2.0)),
          child: Stack(
            children: <Widget>[
              child ?? const SizedBox.shrink(),
              if (c.privacyShield)
                const Positioned.fill(
                  child: ColoredBox(
                    color: Color(0xFF08384C),
                    child: Center(
                      child: Text('Visittray', style: TextStyle(color: Colors.white, fontSize: 24)),
                    ),
                  ),
                ),
            ],
          ),
        );
      },
      home: home,
    );
  }
}
