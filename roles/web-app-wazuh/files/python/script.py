#!/usr/bin/env python3
"""Check once a day that Wazuh keeps working.

Usage::

    script.py DIRECTORY DAYS [--finding SETTINGS_JSON]

Every certificate of DIRECTORY has to outlast DAYS. With ``--finding`` a
harmless attack goes to the front proxy of this host, and Wazuh has to find it.
SETTINGS_JSON holds the ``attack`` (its address), the ``application`` it is
aimed at, the ``seconds`` Wazuh may take, the ``pause`` between two looks, the
``container`` of the indexer (its name, or the words of the command that prints
it) and the ``search`` that runs inside it, which reads its query from the
standard input.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

KEY_SUFFIX = "-key.pem"
SECONDS_PER_DAY = 86400
PORTS = {"https": 443, "http": 80}
COMMAND_SECONDS = 60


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


def certificates_last(directory: Path, days: int) -> bool:
    """
    Args:
        directory: where the certificates are.
        days: how long each of them has to last.

    Returns:
        Whether they do. Each one that does not is named.
    """
    certificates = sorted(
        path for path in directory.glob("*.pem") if not path.name.endswith(KEY_SUFFIX)
    )
    if not certificates:
        print(f"ERROR: {directory} holds no certificate.")
        return False
    due = [path for path in certificates if not outlasts(path, days)]
    for path in due:
        print(
            f"ERROR: {path} ends within {days} days ({end_of(path)}). "
            "The next deploy of Wazuh replaces it."
        )
    if not due:
        print(f"OK: {len(certificates)} certificates outlast {days} days.")
    return not due


def run(*argv: str, given: str = "") -> tuple[bool, str]:
    """
    Args:
        argv: the command.
        given: its standard input.

    Returns:
        Whether it worked, and what it printed or the reason why it did not.
    """
    try:
        done = subprocess.run(
            argv,
            input=given,
            capture_output=True,
            text=True,
            check=False,
            timeout=COMMAND_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    good = done.returncode == 0
    return good, (done.stdout if good else done.stderr).strip()


def attack(address: str) -> tuple[bool, str]:
    """
    Args:
        address: what a scanner would ask the front proxy for.

    Returns:
        Whether the front proxy of this host took the request, else the reason.
        curl refuses to resolve a name of the Tor network, even to an address
        it is given.
    """
    parts = urlsplit(address)
    port = parts.port or PORTS[parts.scheme]
    local = f"{parts.hostname}:{port}:127.0.0.1:{port}"
    asked = ("curl", "--silent", "--show-error", "--connect-to", local)
    return run(*asked, "--output", os.devnull, address)


def findings(settings: dict, since: int) -> tuple[int, str]:
    """
    Args:
        settings: what the module says about SETTINGS_JSON.
        since: the time of the attack.

    Returns:
        How many findings Wazuh has about the application since then that name
        a host, and why it could not be asked.
    """
    name, *more = settings["container"]
    if more:
        good, name = run(name, *more)
        if not good:
            return 0, name
    chosen = [
        {"term": {"service.name": settings["application"]}},
        {"range": {"event.start": {"gte": since * 1000}}},
        {"exists": {"field": "wazuh.agent.host.hostname"}},
    ]
    query = json.dumps({"size": 0, "query": {"bool": {"filter": chosen}}})
    asked = ("container", "exec", "-i", name, *settings["search"])
    good, answer = run(*asked, given=query)
    if not good:
        return 0, answer
    try:
        return json.loads(answer)["hits"]["total"]["value"], ""
    except (ValueError, KeyError, TypeError):
        return 0, f"the indexer answered {answer}"


def attack_is_found(settings: dict) -> bool:
    """
    Args:
        settings: what the module says about SETTINGS_JSON.

    Returns:
        Whether Wazuh found the attack in time. The reason is named if not.
    """
    since = int(time.time())
    good, reason = attack(settings["attack"])
    if not good:
        print(f"ERROR: The front proxy did not take {settings['attack']}: {reason}")
        return False
    end = time.monotonic() + settings["seconds"]
    while True:
        found, reason = findings(settings, since)
        if found:
            print(f"OK: Wazuh found {settings['attack']}.")
            return True
        if time.monotonic() >= end:
            print(
                f"ERROR: Wazuh did not find {settings['attack']} within "
                f"{settings['seconds']} s. {reason}".rstrip()
            )
            return False
        time.sleep(settings["pause"])


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check once a day that Wazuh keeps working."
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("days", type=int)
    parser.add_argument("--finding", type=Path)
    args = parser.parse_args()
    good = [certificates_last(args.directory, args.days)]
    if args.finding:
        settings = json.loads(args.finding.read_text(encoding="utf-8"))
        good.append(attack_is_found(settings))
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
