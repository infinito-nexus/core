#!/usr/bin/env python3
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

KEY_SUFFIX = "-key.pem"
SECONDS_PER_DAY = 86400


def end_of(certificate: Path) -> str:
    """
    Returns:
        The end of the certificate as openssl prints it.
    """
    return subprocess.run(
        ["openssl", "x509", "-in", str(certificate), "-noout", "-enddate"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def outlasts(certificate: Path, days: int) -> bool:
    return (
        subprocess.run(
            [
                "openssl",
                "x509",
                "-in",
                str(certificate),
                "-noout",
                "-checkend",
                str(days * SECONDS_PER_DAY),
            ],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Report every certificate of a directory that is about to end."
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("days", type=int)
    args = parser.parse_args()

    certificates = sorted(
        path
        for path in args.directory.glob("*.pem")
        if not path.name.endswith(KEY_SUFFIX)
    )
    if not certificates:
        print(f"ERROR: {args.directory} holds no certificate.")
        return 1
    due = [path for path in certificates if not outlasts(path, args.days)]
    for path in due:
        print(
            f"ERROR: {path} ends within {args.days} days ({end_of(path)}). "
            "The next deploy of Wazuh replaces it."
        )
    if not due:
        print(f"OK: {len(certificates)} certificates outlast {args.days} days.")
    return 1 if due else 0


if __name__ == "__main__":
    sys.exit(main())
