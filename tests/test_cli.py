from visittray.cli import main


def test_cli(tmp_path, capsys):
    db = str(tmp_path / "c.sqlite3")
    assert main(["--database", db, "create-token", "--actor", "clerk1", "--role", "write"]) == 0
    token = capsys.readouterr().out.strip()
    assert main(["--database", db, "list-tokens"]) == 0
    assert token not in capsys.readouterr().out
    assert main(["--database", db, "revoke-token", "1"]) == 0
    assert main(["--database", db, "revoke-token", "1"]) == 2
    assert main(["--database", db, "serve", "--host", "0.0.0.0"]) == 2  # noqa: S104 - asserting refusal
