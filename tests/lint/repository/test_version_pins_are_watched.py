"""Every pinned version in a role is watched by something.

Three updaters bump pins: the Docker updater (``image`` plus ``version``), the
repository updater (``repository`` plus ``ref``) and the version-source
resolver (an ``update:`` block naming the upstream). A pin outside all three is
frozen silently, and nothing tells the next reader whether that was a decision
or an oversight.

Scope: every value in ``roles/*/meta/services.yml`` and
``roles/*/meta/addons/*.yml``, at any depth, whose key names a version and
whose content is a semver, a full 40-hex commit SHA or a tag that ends in one,
such as ``main-<commit>``. The repository updater watches a SHA ``ref`` next to
a ``repository`` by moving it to the default branch's tip. Moving tags
(``latest``, ``stable``, a branch name) and short SHAs are not pins and are
ignored. So is every pin of a role whose status lacks the ``version-update``
action in ``meta/lifecycle.yml``: the updaters skip those roles, and the
lifecycle already says nobody bumps them.

Per-line opt-out: ``# nocheck: unwatched-version`` above the pin, with a
reason, for a version that must stay where it is. An existing
``# nocheck: docker-version`` or ``# nocheck: repository-version`` counts as
the same statement: it already says this pin is not to be bumped.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.update.addons import iter_addon_files
from utils.update.base import is_maintained, is_semver
from utils.update.docker import collect_entries as docker_entries
from utils.update.pins import addon_line, scalars
from utils.update.repository import collect_entries as repository_entries
from utils.update.source import collect_entries as source_entries

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

_RULE = "unwatched-version"
_OPT_OUTS = (_RULE, "docker-version", "repository-version")
_VERSION_KEY = re.compile(r"(^|_)(version|release|ref|tag)$")
_NAMES_A_COMMIT = re.compile(r"(^|-)[0-9a-f]{40}$")
_ADDONS = "addons"
NESTED = """\
---
app:
  release: stable
  upstream:
    version: "1.4.0"
  bridges:
    - version: "5.4.9"
  build:
    version: main-{commit}
"""
SOURCE = """\
  update:
    key: {key}
    type: npm
    package: app
"""


def _is_pin(key: str, text: str) -> bool:
    return bool(_VERSION_KEY.search(key.rpartition(".")[2])) and (
        is_semver(text) or bool(_NAMES_A_COMMIT.search(text))
    )


def _watched(repo_root: Path) -> set[tuple[str, str]]:
    """
    Args:
        repo_root: repository root holding ``roles/``.

    Returns:
        ``(role, key)`` of every pin an updater already bumps, the key being
        the path below ``meta/services.yml``, or below ``addons.<id>``.
    """
    watched = {(e.role, f"{e.service}.version") for e in docker_entries(repo_root)}
    watched |= {
        (e.role, ".".join(part.strip("[]") for part in (*e.entity_path, "ref")))
        for e in repository_entries(repo_root)
    }
    watched |= {
        (e.role, ".".join((*((_ADDONS,) if e.addon else ()), e.entity, e.key)))
        for e in source_entries(repo_root)
    }
    return watched


def _files(repo_root: Path) -> Iterator[tuple[str, Path, str]]:
    """
    Args:
        repo_root: repository root holding ``roles/``.

    Yields:
        ``(role, file, prefix)`` of every file that carries pins, the prefix
        being what its keys stand below in :func:`_watched`.
    """
    roles = repo_root / "roles"
    for path in sorted(roles.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        yield path.parts[-3], path, ""
    for role, path in iter_addon_files(roles):
        yield role, path, f"{_ADDONS}.{path.stem}."


def findings(repo_root: Path) -> list[str]:
    """
    Args:
        repo_root: repository root holding ``roles/``.

    Returns:
        One line per pin that no updater bumps and no marker explains.
    """
    watched = _watched(repo_root)
    found: list[str] = []
    for role, path, prefix in _files(repo_root):
        if not is_maintained(repo_root / "roles", role):
            continue
        lines = read_text(str(path)).splitlines()
        for key, value in scalars(load_yaml(str(path)) or {}):
            text = str(value)
            if not _is_pin(key, text) or (role, f"{prefix}{key}") in watched:
                continue
            number = addon_line(lines, key)
            if number and any(
                is_suppressed_at(lines, number, rule) for rule in _OPT_OUTS
            ):
                continue
            found.append(f"- {role}/{prefix}{key} = {text}")
    return sorted(found)


class TestVersionPinsAreWatched(unittest.TestCase):
    def test_every_semver_pin_is_watched_or_opted_out(self) -> None:
        found = findings(PROJECT_ROOT)
        self.assertEqual(
            found,
            [],
            "These versions are pinned but nothing bumps them. Declare the "
            "upstream in the entity that holds the pin:\n\n"
            "    update:\n"
            "      key: <the pinned key, omit for version, "
            "upstream.version for a nested one>\n"
            "      type: git_tags | registry_tags | npm | pypi | http_regex | "
            "script | release_commit\n"
            "      ...\n\n"
            f"or mark the pin with `# nocheck: {_RULE}` and a reason.\n\n"
            + "\n".join(found),
        )


class TestNestedPins(unittest.TestCase):
    def _findings(self, services: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
            config.parent.mkdir(parents=True)
            config.write_text(services, encoding="utf-8")
            return [
                line.removeprefix("- web-app-example/").partition(" ")[0]
                for line in findings(Path(tmp))
            ]

    def setUp(self) -> None:
        self.services = NESTED.format(commit="c" * 40)

    def test_a_pin_at_any_depth_is_reported(self) -> None:
        self.assertEqual(
            self._findings(self.services),
            ["app.bridges.0.version", "app.build.version", "app.upstream.version"],
        )

    def test_a_source_or_a_reason_covers_only_its_own_pin(self) -> None:
        self.assertEqual(
            self._findings(
                self.services.replace(
                    "    - version",
                    f"    # nocheck: {_RULE}  the last release of its line\n    - version",
                )
                + SOURCE.format(key="upstream.version")
            ),
            ["app.build.version"],
        )


if __name__ == "__main__":
    unittest.main()
