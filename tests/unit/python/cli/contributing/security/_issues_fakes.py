from __future__ import annotations

import json
import subprocess

import cli.contributing.security.issues.__main__ as issues_main
from cli.contributing.security.issues.tracker import Lifecycle

MIRROR = issues_main.MIRROR
ROW = {
    "engine": "grype",
    "role": "web-app-roundcube",
    "service": "roundcube",
    "image": "docker.io/roundcube/roundcubemail:1.7.5-apache",
    "mirror": "ghcr.io/o/r/mirror/docker.io/roundcube/roundcubemail",
    "digest": "sha256:abc",
    "id": "CVE-2026-109618",
    "ids": ["CVE-2026-109618"],
    "severity": "CRITICAL",
    "package": "php-cli",
    "installed": "8.4.26",
    "fixed": "8.4.27",
    "suppressed_until": None,
}
SUPPRESSED = {**ROW, "id": "CVE-2026-109619", "suppressed_until": "2026-12-03"}
TITLE = "🛡️ docker.io/roundcube/roundcubemail:1.7.5-apache"
OTHER_IMAGE = "docker.io/library/nginx:1.31.8-alpine"
OLD_IMAGE = "docker.io/roundcube/roundcubemail:1.7.4-apache"
OLD_TITLE = f"🛡️ {OLD_IMAGE}"
SWARM_TITLE = f"🛡️ web-app-roundcube-swarm-mgr-01:5000/{OLD_IMAGE}"
SCAN_ERROR = "x: the mirror served no digest"
NEW_URL = "https://github.invalid/o/r/issues/42\n"


LEGACY_TITLE = f"legacy {TITLE}"
UNCOVERED = {"findings": [], "errors": ["x: the engine failed"], "pinned": []}


def body(rows):
    return issues_main.body(rows, MIRROR)


def report(findings, errors, pinned):
    return {"findings": findings, "errors": errors, "pinned": pinned}


def superseded_by(name):
    return f"Superseded by {name}: this run no longer scans this tag."


def stamped(text, day):
    return f"{text}\n<!-- seen {day} -->"


def lifecycle(day="2", seen=False, stale=None, merge=None):
    return Lifecycle(
        key=lambda name: name.removeprefix("legacy "),
        stamp=lambda text: stamped(text, day),
        seen=lambda _report, _title: seen,
        stale=stale or (lambda _title, _issue: None),
        merge=merge or (lambda kept, _duplicate: kept["body"]),
    )


def tracked(life):
    return MIRROR._replace(lifecycle=life)


def argument(call, flag):
    return call[call.index(flag) + 1]


class FakeGh:
    def __init__(self, open_issues, hang=()):
        self.open_issues = open_issues
        self.hang = [list(verb) for verb in hang]
        self.calls = []

    def __call__(self, args):
        if list(args[:2]) in self.hang:
            raise subprocess.TimeoutExpired(["gh", *args], 120)
        self.calls.append(list(args))
        if args[:2] == ["issue", "list"]:
            return json.dumps(self.open_issues)
        return ""

    def verbs(self):
        return [
            call[:2] for call in self.calls if call[0] == "issue" and call[1] != "list"
        ]

    def closes(self):
        return {
            call[2]: call[call.index("--comment") + 1]
            for call in self.calls
            if call[:2] == ["issue", "close"]
        }


class FilingGh(FakeGh):
    def __call__(self, args):
        out = super().__call__(args)
        return NEW_URL if list(args[:2]) == ["issue", "create"] else out
