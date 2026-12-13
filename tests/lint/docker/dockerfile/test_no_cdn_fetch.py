from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.lint.repository.test_no_external_cdn import _CDN_HOSTS
from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import iter_project_files, read_text

from . import PROJECT_ROOT

_RULE = "cdn-fetch"
_CDN_RE = re.compile(
    r"(?:https?:)?//(?:" + "|".join(re.escape(h) for h in _CDN_HOSTS) + r")\b"
)


class TestNoCdnFetchInDockerfiles(unittest.TestCase):
    def test_dockerfiles_do_not_reference_cdn_hosts(self) -> None:
        offenders: list[str] = []
        for path in sorted(iter_project_files(exclude_tests=True)):
            rel = Path(path).relative_to(PROJECT_ROOT).as_posix()
            if not rel.startswith("roles/") or not Path(rel).name.startswith(
                "Dockerfile"
            ):
                continue
            lines = read_text(path).splitlines()
            for no, line in enumerate(lines, start=1):
                if _CDN_RE.search(line) and not is_suppressed_at(lines, no, _RULE):
                    offenders.append(f"{rel}:{no}: {line.strip()[:100]}")

        self.assertFalse(
            offenders,
            "Dockerfiles fetch from a CDN host; install the artefact as a "
            "package (npm pack / pip) and verify its digest instead, or "
            f"suppress one line with '# nocheck: {_RULE}':\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )


if __name__ == "__main__":
    unittest.main()
