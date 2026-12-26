from __future__ import annotations
import json, subprocess, sys
from pathlib import Path


def main() -> int:
    script, report = sys.argv[1], Path(sys.argv[2])
    proc = subprocess.run([sys.executable, script], check=False)
    report.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "tests_run": 1,
        "tests_passed": 1 if proc.returncode == 0 else 0,
        "tests_failed": 0 if proc.returncode == 0 else 1,
        "tests_errors": 0,
        "tests_skipped": 0,
    }
    report.write_text(json.dumps(payload), encoding="utf-8")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
