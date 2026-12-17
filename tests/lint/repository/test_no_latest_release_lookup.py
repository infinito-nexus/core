from __future__ import annotations

import re
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import iter_project_files, read_text
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

from . import PROJECT_ROOT

_DEPLOY_DIRS = frozenset({"roles", "tasks", "playbooks", "group_vars", "templates"})
_SUFFIXES = (".yml", ".yaml", ".j2", ".sh", ".py")
_LATEST_RE = re.compile(r"github\.com/(?:repos/)?[\w.-]+/[\w.-]+/releases/latest\b")


def _offenders() -> list[str]:
    offenders: list[str] = []
    for path in iter_project_files(extensions=_SUFFIXES, exclude_tests=True):
        rel = Path(path).relative_to(PROJECT_ROOT).as_posix()
        if rel.split("/", 1)[0] not in _DEPLOY_DIRS:
            continue
        for number, line in enumerate(read_text(path).splitlines(), 1):
            if _LATEST_RE.search(line):
                offenders.append(f"{rel}:{number}: {line.strip()[:100]}")
    return sorted(offenders)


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


class TestUnreadableDeployFileFailsTheScan(unittest.TestCase):
    def test_a_deploy_file_that_is_not_utf8_is_reported_not_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            broken = root / "roles" / "demo" / ROLE_FILE_TASKS_MAIN
            broken.parent.mkdir(parents=True)
            broken.write_bytes(b"url: github.com/o/r/releases/latest \xff\xfe\n")
            with (
                unittest.mock.patch(f"{__name__}.PROJECT_ROOT", root),
                unittest.mock.patch(
                    "utils.cache.files._all_project_files",
                    return_value=(str(broken),),
                ),
                self.assertRaises(UnicodeDecodeError),
            ):
                _offenders()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
