# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import importlib
import re
import unittest
from pathlib import PurePosixPath

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.upstream.directive import classify

ROLE = "web-app-nextcloud"
VARS = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_VARS_MAIN
PIN_KEY = "NEXTCLOUD_USER_OIDC_PIN"
PIN = load_yaml_any(str(VARS))[PIN_KEY]
RELEASE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _release(version: str) -> tuple[int, int, int]:
    """Args:
        version: a ``<major>.<minor>.<patch>`` release.

    Returns:
        The release as a comparable tuple.
    """
    match = RELEASE.fullmatch(version)
    if match is None:
        raise AssertionError(f"{version!r} is no <major>.<minor>.<patch> release")
    return tuple(int(part) for part in match.groups())


def _pinned_plugins(plugin: str) -> list[str]:
    """Args:
        plugin: the inventory override of ``services.sso.oidc.plugin``.

    Returns:
        ``NEXTCLOUD_PINNED_PLUGINS`` rendered through the role's real vars.
    """
    provider = importlib.import_module(
        "tests.unit.python.roles.web-app-nextcloud.test_user_oidc_provider"
    )
    return provider.render("{{ NEXTCLOUD_PINNED_PLUGINS }}", plugin)


class TestUserOidcPin(unittest.TestCase):
    def test_the_base_version_is_a_release(self) -> None:
        _release(PIN["base_version"])

    def test_the_files_come_from_a_fork_of_the_pull_request_repository(self) -> None:
        reference = classify(PIN["pull_request"])
        self.assertIsNotNone(reference)
        owner, repository = PurePosixPath(PIN["repository"]).parts
        self.assertTrue(owner)
        self.assertEqual(repository, PurePosixPath(reference.project).name)

    def test_the_app_store_update_holds_user_oidc_while_it_is_selected(self) -> None:
        self.assertIn("user_oidc", _pinned_plugins("user_oidc"))

    def test_another_plugin_leaves_user_oidc_to_the_app_store(self) -> None:
        self.assertNotIn("user_oidc", _pinned_plugins("sociallogin"))


if __name__ == "__main__":
    unittest.main()
