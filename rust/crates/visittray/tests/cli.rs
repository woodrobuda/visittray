// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
use std::process::Command;

use tempfile::tempdir;

fn bin() -> Command {
    Command::new(env!("CARGO_BIN_EXE_visittray"))
}

#[test]
fn cli_tokens_and_bind_refusal() {
    let dir = tempdir().unwrap();
    let db = dir.path().join("c.sqlite3");
    let created = bin()
        .args([
            "--database",
            db.to_str().unwrap(),
            "create-token",
            "--actor",
            "clerk1",
            "--role",
            "write",
        ])
        .output()
        .unwrap();
    assert!(created.status.success());
    let token = String::from_utf8_lossy(&created.stdout).trim().to_string();
    assert!(!token.is_empty());
    let listed = bin()
        .args(["--database", db.to_str().unwrap(), "list-tokens"])
        .output()
        .unwrap();
    assert!(listed.status.success());
    assert!(!String::from_utf8_lossy(&listed.stdout).contains(&token));
    let revoked = bin()
        .args(["--database", db.to_str().unwrap(), "revoke-token", "1"])
        .output()
        .unwrap();
    assert!(revoked.status.success());
    let again = bin()
        .args(["--database", db.to_str().unwrap(), "revoke-token", "1"])
        .output()
        .unwrap();
    assert_eq!(again.status.code(), Some(2));
    let serve = bin()
        .args(["--database", db.to_str().unwrap(), "serve", "--host", "0.0.0.0"])
        .output()
        .unwrap();
    assert_eq!(serve.status.code(), Some(2));
}
