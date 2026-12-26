// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    excludeLocalStorageFromBackup()
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
  }

  private func excludeLocalStorageFromBackup() {
    let urls = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)
    for url in urls {
      var values = URLResourceValues()
      values.isExcludedFromBackup = true
      var mutable = url
      try? mutable.setResourceValues(values)
    }
  }
}
