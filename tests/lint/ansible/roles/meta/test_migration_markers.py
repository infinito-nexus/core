"""Lint guard for the broken-baseline markers.

Failure modes covered, in the root ``meta/migration.yml`` and every
``roles/<role>/meta/migration.yml``:
  * an entry misses ``tag``, ``reason`` or ``task`` (and ``scope`` in the
    root file), or carries another key;
  * its ``tag`` is no release tag of the repository;
  * its ``tag`` is stale: older than ``BASELINE_FLOOR``, so no baseline is
    drawn from it any more and the entry only misleads;
  * a root entry's ``scope`` is neither ``all`` nor a list of existing roles.
"""

from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.github.variant import baseline, markers
from utils.roles.mapping import ROLE_FILE_META_MIGRATION

from . import PROJECT_ROOT, role_dirs


class TestMigrationMarkers(unittest.TestCase):
    def test_every_broken_baseline_entry_is_valid_and_current(self) -> None:
        known = baseline.all_release_tags()
        if not known:
            self.fail(
                "this checkout carries no release tag, so no broken-baseline "
                "entry can be checked; fetch the tags (git fetch --tags)"
            )
        eligible = baseline.release_tags()
        dirs = role_dirs()
        roles = [role_dir.name for role_dir in dirs]
        files = [(PROJECT_ROOT / ROLE_FILE_META_MIGRATION, True)] + [
            (role_dir / ROLE_FILE_META_MIGRATION, False) for role_dir in dirs
        ]
        problems = [
            problem
            for path, central in files
            if path.is_file()
            for problem in markers.marker_problems(
                load_yaml_any(path, default_if_missing={}),
                source=str(path.relative_to(PROJECT_ROOT)),
                central=central,
                known=known,
                eligible=eligible,
                roles=roles,
            )
        ]
        if problems:
            self.fail(
                "broken-baseline markers are invalid:\n"
                + "\n".join(f"  - {problem}" for problem in problems)
            )


if __name__ == "__main__":
    unittest.main()
