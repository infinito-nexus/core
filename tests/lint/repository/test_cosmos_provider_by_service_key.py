from __future__ import annotations

import os
import unittest
from typing import TYPE_CHECKING

from utils.cache.files import (
    PROJECT_ROOT,
    is_translation_catalog,
    iter_non_ignored_files,
    read_text,
)
from utils.design.companions import HORIZON, WEATHER
from utils.design.cosmos import SERVICE_KEY
from utils.roles.custom import MANIFEST_FILE, MARKER_FILE, PREFIX
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.tests.layout import is_static_test_path

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

RULE = "cosmos-provider-by-service-key"
PROVIDER = f"{PREFIX}{SERVICE_KEY}"
PROVIDERS = {
    SERVICE_KEY: PROVIDER,
    HORIZON: f"{PREFIX}{HORIZON}",
    WEATHER: f"web-app-{WEATHER}",
}
EXEMPT_FILES = frozenset({"eslint.config.js", MANIFEST_FILE})
EXEMPT_TREES = ("docs/requirements/", "tests/")


def naming(entries: Iterable[tuple[str, str]], provider: str) -> list[str]:
    """
    Args:
        entries: ``(repository-relative POSIX path, content)`` of every file to check.
        provider: the provider role no other file may name.

    Returns:
        The sorted paths outside the exempt files and trees whose content names
        ``provider``. The provider's own tree is exempt, since a role names
        itself; every other role, pulled or in-tree, is checked.
    """
    return sorted(
        rel
        for rel, content in entries
        if rel not in EXEMPT_FILES
        and not rel.startswith((*EXEMPT_TREES, f"roles/{provider}/"))
        and not is_static_test_path(rel)
        and provider in content
    )


def repository() -> Iterator[tuple[str, str]]:
    """
    Returns:
        ``(repository-relative POSIX path, content)`` of every text file the
        project-tree scans read, placed custom roles included.
    """
    for path in iter_non_ignored_files():
        rel = os.path.relpath(path, PROJECT_ROOT).replace(os.sep, "/")
        if is_translation_catalog(rel):
            continue
        try:
            content = read_text(path)
        except (OSError, UnicodeDecodeError):
            continue
        yield rel, content


class TestCosmosProviderByServiceKey(unittest.TestCase):
    def test_no_core_file_names_the_provider_role(self) -> None:  # nocheck: test.text-presence -- policy lint over every non-ignored file of core  # fmt: skip
        files = list(repository())
        for key, provider in PROVIDERS.items():
            with self.subTest(service=key):
                offenders = naming(files, provider)
                self.assertEqual(
                    offenders,
                    [],
                    f"[{RULE}] core reaches the {key} provider only through the "
                    f"service key '{key}' and the service registry, so it keeps "
                    f"working with any role that registers the key and without "
                    f"one; these files name '{provider}' instead: "
                    f"{', '.join(offenders)}",
                )

    def test_the_rule_flags_a_core_file_and_spares_the_exempt_ones(self) -> None:
        for key, provider in PROVIDERS.items():
            planted = f"src: /roles/{provider}/latest/js/{key}.js"
            entries = [
                ("roles/web-svc-html/templates/head.j2", planted),
                ("eslint.config.js", planted),
                (MANIFEST_FILE, planted),
                (f"{EXEMPT_TREES[0]}{key}.md", planted),
                ("tests/unit/python/utils/design/test_cosmos.py", planted),
                (f"roles/{provider}/{MARKER_FILE}", planted),
                (f"roles/{provider}/{ROLE_FILE_VARS_MAIN}", planted),
                (f"roles/{PREFIX}team/{ROLE_FILE_VARS_MAIN}", planted),
                (f"roles/web-app-alt-{key}/{ROLE_FILE_VARS_MAIN}", planted),
                (
                    f"roles/web-svc-design/{ROLE_FILE_META_SERVICES}",
                    f"{key}:\n  enabled: true\n",
                ),
            ]
            with self.subTest(service=key):
                self.assertEqual(
                    naming(entries, provider),
                    [
                        f"roles/web-app-alt-{key}/{ROLE_FILE_VARS_MAIN}",
                        f"roles/{PREFIX}team/{ROLE_FILE_VARS_MAIN}",
                        "roles/web-svc-html/templates/head.j2",
                    ],
                )


if __name__ == "__main__":
    unittest.main()
