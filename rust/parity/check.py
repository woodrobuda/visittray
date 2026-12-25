# Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
"""Cross-language differential parity harness. ``python rust/parity/check.py --check``."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GOLDEN = HERE / "goldens" / "service.json"
SOURCE_COMMIT = (HERE / "SOURCE_COMMIT").read_text(encoding="utf-8").strip()
PYTHON_PATHS = ["src/visittray", "tests"]


def _run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    subprocess.run(cmd, cwd=cwd or ROOT, env=env, check=True)  # noqa: S603


def verify_source_commit() -> None:
    import shutil
    git = shutil.which("git") or "git"
    ref = SOURCE_COMMIT
    has_ref = (
        subprocess.run(  # noqa: S603
            [git, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            cwd=ROOT,
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )
    if not has_ref:
        has_origin_main = (
            subprocess.run(  # noqa: S603
                [git, "rev-parse", "--verify", "--quiet", "origin/main^{commit}"],
                cwd=ROOT,
                check=False,
                capture_output=True,
            ).returncode
            == 0
        )
        ref = "origin/main" if has_origin_main else "HEAD"
    subprocess.run(  # noqa: S603
        [git, "diff", "--quiet", ref, "--", *PYTHON_PATHS],
        cwd=ROOT,
        check=True,
    )


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(left: dict, right: dict) -> tuple[int, int, list[str]]:
    gaps = 0
    fails = 0
    notes: list[str] = []
    keys = sorted(set(left) | set(right))
    for key in keys:
        if key not in left or key not in right:
            gaps += 1
            notes.append(f"gap:{key}")
            continue
        if left[key] != right[key]:
            fails += 1
            notes.append(f"fail:{key}")
    return gaps, fails, notes


def generate(write_golden: bool) -> tuple[int, int]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["VISITTRAY_NOW"] = "2026-12-01T12:00:00+00:00"
    with tempfile.TemporaryDirectory() as tmp:
        py_out = Path(tmp) / "python.json"
        rs_out = Path(tmp) / "rust.json"
        _run([sys.executable, str(HERE / "reference.py"), str(py_out)], env=env)
        rust_bin = ROOT / "rust" / "target" / "debug" / "pc-parity"
        if not rust_bin.exists():
            _run(["cargo", "build", "--manifest-path", str(ROOT / "rust" / "Cargo.toml"), "--bin", "pc-parity"])
        _run([str(rust_bin), str(rs_out)], env=env)
        python_dump = load(py_out)
        rust_dump = load(rs_out)
        if write_golden:
            GOLDEN.parent.mkdir(parents=True, exist_ok=True)
            GOLDEN.write_text(json.dumps(python_dump, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        golden = load(GOLDEN) if GOLDEN.exists() else python_dump
        g1, f1, n1 = compare(golden, python_dump)
        g2, f2, n2 = compare(golden, rust_dump)
        g3, f3, n3 = compare(python_dump, rust_dump)
        gaps, fails = g1 + g2 + g3, f1 + f2 + f3
        print(json.dumps({
            "source_commit": SOURCE_COMMIT,
            "gaps": gaps,
            "fails": fails,
            "notes": n1 + n2 + n3,
            "python_keys": len(python_dump),
            "rust_keys": len(rust_dump),
        }, indent=2))
        return gaps, fails


def main() -> int:
    check = "--check" in sys.argv
    write = "--write-golden" in sys.argv
    if check:
        verify_source_commit()
    gaps, fails = generate(write_golden=write or not GOLDEN.exists())
    if check and (gaps or fails):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
