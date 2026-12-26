// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
import Flutter
import UIKit

class SceneDelegate: FlutterSceneDelegate {
  private var privacyShield: UIView?

  override func sceneWillResignActive(_ scene: UIScene) {
    super.sceneWillResignActive(scene)
    guard let window = window else { return }
    let shield = UIView(frame: window.bounds)
    shield.backgroundColor = UIColor(red: 0.03, green: 0.22, blue: 0.30, alpha: 1)
    shield.autoresizingMask = [.flexibleWidth, .flexibleHeight]
    window.addSubview(shield)
    privacyShield = shield
  }

  override func sceneDidBecomeActive(_ scene: UIScene) {
    privacyShield?.removeFromSuperview()
    privacyShield = nil
    super.sceneDidBecomeActive(scene)
  }
}
