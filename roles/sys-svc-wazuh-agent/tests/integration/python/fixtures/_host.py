#!/usr/bin/env python3
"""
Args:
    FAKE_HOST: JSON file with the ``containers`` (id to ``pid`` and
        ``application``), the ``fields`` of each unit as systemctl prints them,
        and the exit code of curl per host name (``names``).
    FAKE_JOURNAL: file with one JSON object per line of the journal.
    FAKE_FIELD: the field of the journal that names the application.
"""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

JOURNAL = Path(os.environ["FAKE_JOURNAL"])
FIELD = os.environ["FAKE_FIELD"]


def journal():
    """
    Returns:
        The entries of the journal.
    """
    with JOURNAL.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def container(host, words):
    if words[0] == "ps":
        print("\n".join(host["containers"]))
        return 0
    for name in words[words.index("--format") + 2 :]:
        held = host["containers"][name]
        print(f"{held['pid']} {held['application']}")
    return 0


def systemctl(host, words):
    for field in host["fields"].get(words[-1], [""]):
        print(f"LogExtraFields={field}")
    return 0


def _write(entry):
    with JOURNAL.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


def logger(_host, words):
    if words != ["--journald"]:
        return 1
    _write(dict(line.split("=", 1) for line in sys.stdin.read().splitlines()))
    return 0


def curl(host, words):
    url = urlsplit(words[-1])
    port = {"https": 443, "http": 80}[url.scheme]
    here = f"{url.hostname}:{port}:127.0.0.1:{port}"
    if words[words.index("--connect-to") + 1] != here:
        return 6
    code, application = host["names"][url.hostname]
    if code == 0:
        text = f'127.0.0.1 "GET {url.path} HTTP/1.1" 404 "-" "curl" "{application}" "probe" "-"'
        _write({FIELD: "svc-prx-openresty", "MESSAGE": text})
    return code


def journalctl(_host, words):
    wanted = next(word for word in words if word.startswith("--grep="))[7:]
    for entry in journal():
        if wanted in entry["MESSAGE"]:
            print(json.dumps(entry))
    return 0


def systemd_escape(_host, words):
    print(words[-1].replace("-", "\\x2d").replace(" ", "\\x20"))
    return 0


def main():
    with Path(os.environ["FAKE_HOST"]).open(encoding="utf-8") as file:
        held = json.load(file)
    program = {
        "container": container,
        "curl": curl,
        "journalctl": journalctl,
        "logger": logger,
        "systemctl": systemctl,
        "systemd-escape": systemd_escape,
    }[Path(sys.argv[0]).name]
    return program(held, sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
