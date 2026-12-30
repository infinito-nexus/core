#!/usr/bin/env python3
"""Pass one alarm of this server on by the ways its level names.

The server sends the mail itself. Node-RED sends the alarm by every other way and
answers whether it arrived. When no way carried the alarm, the program ends with
an error, and systemd starts the direct mail.
"""

from __future__ import annotations

import argparse
import hmac
import json
import socket
import subprocess
import sys
import urllib.request
import uuid
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from http.client import HTTPException
from pathlib import Path
from typing import Any

MAIL = "mail"
PASSED = {"passed": True}


def level_of(unit: str, levels: dict[str, dict[str, Any]]) -> str:
    """
    Args:
        unit: name of the failed unit.
        levels: settings per level; the one level without ``units`` takes every unit no other one names.
    """
    for level, rule in levels.items():
        if any(fnmatchcase(unit, pattern) for pattern in rule.get("units", [])):
            return level
    return next(level for level, rule in levels.items() if "units" not in rule)


def pass_on(alarm: dict[str, str], ways: list[str], settings: dict[str, Any]) -> bool:
    """Hand the alarm to Node-RED and return whether every way carried it."""
    if not ways:
        return False
    body = json.dumps({"id": str(uuid.uuid4()), **alarm, "ways": ways}).encode()
    signature = hmac.new(settings["key"].encode(), body, "sha256").hexdigest()
    request = urllib.request.Request(  # noqa: S310 - https address of this deployment
        settings["url"],
        data=body,
        headers={"Content-Type": "application/json", "X-Alarm-Signature": signature},
        method="POST",
    )
    try:
        with urllib.request.urlopen(  # noqa: S310 - same address
            request, timeout=settings["answer_seconds"]
        ) as answer:
            passed = json.load(answer) == PASSED
    except (OSError, HTTPException, ValueError) as error:
        print(f"Node-RED gave no answer: {error}", file=sys.stderr)
        return False
    if not passed:
        print(f"Not every way carried the alarm: {', '.join(ways)}", file=sys.stderr)
    return passed


def deliver(
    alarm: dict[str, str], ways: list[str], settings: dict[str, Any], mail_unit: str
) -> bool:
    """Send the alarm by its ways, and by the ones left over when the mail fails too."""
    others = [way for way in ways if way != MAIL]
    mail = (
        subprocess.Popen(["systemctl", "start", "--", mail_unit])
        if MAIL in ways
        else None
    )
    passed = pass_on(alarm, others, settings)
    if mail is None:
        return passed
    if mail.wait() == 0 or passed:
        return True
    return pass_on(
        alarm, [way for way in settings["ways"] if way not in others], settings
    )


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--mail-unit", required=True, help="unit that sends the mail")
    parser.add_argument("alarm", help="failed unit, its dashes as slashes by systemd")
    given = parser.parse_args(arguments)

    settings = json.loads(given.settings.read_text(encoding="utf-8"))
    unit = given.alarm.replace("/", "-")
    level = level_of(unit, settings["levels"])
    alarm = {
        "unit": unit,
        "server": socket.gethostname(),
        "level": level,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    ways = settings["levels"][level]["ways"]
    return 0 if deliver(alarm, ways, settings, given.mail_unit) else 1


if __name__ == "__main__":
    sys.exit(main())
