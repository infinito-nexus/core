from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT

_DEPLOY_DIRS = ("roles", "tasks", "playbooks", "group_vars", "templates")
_SUFFIXES = frozenset({".yml", ".yaml", ".j2", ".sh", ".py"})
_LATEST_RE = re.compile(r"github\.com/(?:repos/)?[\w.-]+/[\w.-]+/releases/latest\b")


def _offenders() -> list[str]:
    offenders: list[str] = []
    for top in _DEPLOY_DIRS:
        for path in sorted((PROJECT_ROOT / top).rglob("*")):
            if path.suffix not in _SUFFIXES or not path.is_file():
                continue
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            for number, line in enumerate(read_text(str(path)).splitlines(), 1):
                if _LATEST_RE.search(line):
                    offenders.append(f"{rel}:{number}: {line.strip()[:100]}")
    return offenders


class TestNoLatestReleaseLookup(unittest.TestCase):
    def test_no_deploy_time_latest_release_lookup(self) -> None:
        offenders = _offenders()
        self.assertEqual(
            offenders,
            [],
            "Deploy-time code resolves a GitHub releases/latest: the "
            "unauthenticated API budget of 60 calls per hour per egress IP "
            "fails the deploy with 403 rate limit exceeded, and two deploys "
            "of one commit can install different versions. Pin the version "
            "in meta/services.yml with an `update:` source and read it "
            "through lookup('config', ...):\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
