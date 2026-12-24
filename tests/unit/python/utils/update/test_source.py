# covers: meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import read_text
from utils.roles.mapping import ROLE_DIR_META_ADDONS, ROLE_FILE_META_SERVICES
from utils.update import repository, rolling, upstream
from utils.update import source as module

SERVICES = """\
---
app:
  image: example
  version: "1.2.3"
  app_version: 2.0.0
  update:
    - key: app_version
      type: git_tags
      repository: https://example.test/app.git
      match: "v"
      strip: true
    - key: version
      type: npm
      package: example
frozen:
  # nocheck: version-source  Reason: stays where it is
  app_version: 1.0.0
  update:
    key: app_version
    type: npm
    package: frozen
"""


ADDONS = {
    "released": """\
---
enabled: true
version: "v1.2.0"
update:
  monitored: true
  catalog: github-releases
  upstream_id: example/released
config:
  archive: "https://example.test/released/download/v1.2.0/app.tar.gz"
""",
    "declared": """\
---
enabled: true
version: "3.4"
update:
  type: http_regex
  url: https://example.test/metadata.xml
  pattern: '<version>([0-9.]+)</version>'
""",
    "unmonitored": """\
---
enabled: true
version: "1.0.0"
update:
  monitored: false
  catalog: github-releases
  upstream_id: example/unmonitored
""",
    "catalogued": """\
---
enabled: true
version: "1.0.0"
update:
  monitored: true
  catalog: wordpress-org
""",
    "frozen": """\
---
enabled: true
# nocheck: unwatched-version  Reason: bound to a checksum
version: "2.0.0"
update:
  monitored: true
  catalog: github-releases
  upstream_id: example/frozen
""",
}


COMPOUND = """\
---
bundle:
  image: example/part
  version: "v1.10.12-v3.0.23"
  update:
    type: http_regex
    url: https://example.test/tags
    pattern: 'core (?P<core>v[0-9.]+)\\npart (?P<part>v[0-9.]+)'
    template: "{part}-{core}"
"""

SUFFIXED = """\
---
bundle:
  image: example/part
  version: "v1.10.12-v3.0.23"
  update:
    type: http_regex
    url: https://example.test/tags
    pattern: 'part (v[0-9.]+-v[0-9.]+)'
"""

SUPPRESSED = """\
---
first:
  image: example/first
  version: "v1.0.0"
  update:
    type: npm
    package: first
  security:
    suppressions:
      # nocheck: cve stale tag
      - image_tag: "v1.0.0"
        until: 2026-11-30
      # nocheck: cve accepted
      - id: CVE-2026-1234
        until: 2026-11-30
second:
  image: example/second
  version: "v2.0.0"
  update:
    type: npm
    package: second
  security:
    suppressions:
      # nocheck: cve stale tag
      - image_tag: "v2.0.0"
        until: 2026-11-30
"""

STACK = "https://example.test/stack.git"

REF_PINNED = f"""\
---
stack:
  repository: {STACK}
  ref: v3.0.39
  update:
    key: ref
    type: http_regex
    url: https://example.test/tags
    pattern: 'core (v[0-9.]+)'
"""


def _repo(services: str = SERVICES) -> Path:
    tmp = Path(tempfile.mkdtemp())
    config = tmp / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
    config.parent.mkdir(parents=True)
    config.write_text(services, encoding="utf-8")
    return tmp


def _addon_repo(addons: dict[str, str] | None = None) -> Path:
    tmp = Path(tempfile.mkdtemp())
    directory = tmp / "roles" / "web-app-example" / ROLE_DIR_META_ADDONS
    directory.mkdir(parents=True)
    for addon_id, content in (ADDONS if addons is None else addons).items():
        (directory / f"{addon_id}.yml").write_text(content, encoding="utf-8")
    return tmp


class TestCollectEntries(unittest.TestCase):
    def test_each_declared_pin_is_collected_and_a_suppressed_one_is_not(self) -> None:
        entries = module.collect_entries(_repo())

        self.assertEqual(
            [(e.entity, e.key, e.current, e.source["type"]) for e in entries],
            [
                ("app", "app_version", "2.0.0", "git_tags"),
                ("app", "version", "1.2.3", "npm"),
            ],
        )
        self.assertEqual([e.line for e in entries], [5, 4])


class TestCandidates(unittest.TestCase):
    def test_match_selects_a_flavour_and_strip_drops_its_prefix(self) -> None:
        root = _repo()
        entry = next(e for e in module.collect_entries(root) if e.key == "app_version")

        with mock.patch.object(
            module, "git_ls_remote_tags", return_value=["v2.1.0", "2.0.5", "nightly"]
        ):
            self.assertEqual(module.candidates(entry, root), ["2.1.0"])


class TestOutdated(unittest.TestCase):
    def _entry(self, root: Path):
        return next(e for e in module.collect_entries(root) if e.key == "app_version")

    def test_a_newer_version_is_reported_and_written_to_its_own_line(self) -> None:
        root = _repo()
        entry = self._entry(root)

        with mock.patch.object(module, "candidates", return_value=["2.1.0"]):
            updates = module.outdated([entry], root)
        self.assertEqual(
            [(u.entry.key, u.latest) for u in updates], [("app_version", "2.1.0")]
        )

        module.apply_updates(updates)
        config = root / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
        written = config.read_text()  # nocheck: cache-read  just rewritten here
        self.assertIn("app_version: 2.1.0", written)
        self.assertIn('version: "1.2.3"', written)

    def test_an_unchanged_upstream_reports_nothing(self) -> None:
        root = _repo()
        with mock.patch.object(module, "candidates", return_value=["2.0.0", "1.9.9"]):
            self.assertEqual(module.outdated([self._entry(root)], root), [])


class TestRollingSplit(unittest.TestCase):
    def _moved(self, pins: str) -> list[str]:
        root = _repo(
            SERVICES.replace(
                "  app_version: 2.0.0\n",
                "  app_version: 2.0.0 # nocheck: rolling -- release branch tip\n",
            )
        )
        with (
            mock.patch.object(module, "manifest_exists", return_value=True),
            mock.patch.object(module, "candidates", return_value=["2.1.0", "1.2.4"]),
        ):
            return sorted(u.entry.key for u in module.find_outdated_updates(root, pins))

    def test_each_run_moves_only_the_pins_of_its_mode(self) -> None:
        self.assertEqual(
            (self._moved(rolling.FIXED), self._moved(rolling.ROLLING)),
            (["version"], ["app_version"]),
        )


class TestSuppressions(unittest.TestCase):
    def test_a_moved_version_drops_its_image_tag_suppressions_and_every_pin_moves(
        self,
    ) -> None:
        root = _repo(SUPPRESSED)
        latest = {"first": "v1.1.0", "second": "v2.1.0"}
        with (
            mock.patch.object(module, "manifest_exists", return_value=True),
            mock.patch.object(
                module,
                "candidates",
                side_effect=lambda entry, _: [latest[entry.entity]],
            ),
        ):
            updates = module.outdated(module.collect_entries(root), root)
        module.apply_updates(updates)

        config = root / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
        written = config.read_text()  # nocheck: cache-read  just rewritten here
        self.assertIn('version: "v1.1.0"', written)
        self.assertIn('version: "v2.1.0"', written)
        self.assertNotIn("image_tag", written)
        self.assertIn("id: CVE-2026-1234", written)
        self.assertEqual(written.count("security:"), 1)


class TestTemplate(unittest.TestCase):
    def _outdated(self, services: str, published: str) -> list[str]:
        root = _repo(services)
        with (
            mock.patch.object(upstream, "documents", return_value=published),
            mock.patch.object(module, "manifest_exists", return_value=True),
        ):
            updates = module.outdated(module.collect_entries(root), root)
        return [update.latest for update in updates]

    def test_a_template_assembles_the_tag_from_several_upstream_values(self) -> None:
        self.assertEqual(
            self._outdated(COMPOUND, "core v3.0.39\npart v1.11.3\n"),
            ["v1.11.3-v3.0.39"],
        )

    def test_a_templated_tag_moves_when_only_its_suffix_changed(self) -> None:
        self.assertEqual(
            self._outdated(COMPOUND, "core v3.0.39\npart v1.10.12\n"),
            ["v1.10.12-v3.0.39"],
        )

    def test_an_unchanged_or_older_templated_tag_reports_nothing(self) -> None:
        self.assertEqual(self._outdated(COMPOUND, "core v3.0.23\npart v1.10.12\n"), [])
        self.assertEqual(self._outdated(COMPOUND, "core v3.0.23\npart v1.9.0\n"), [])

    def test_without_a_template_a_changed_suffix_is_another_flavour(self) -> None:
        self.assertEqual(self._outdated(SUFFIXED, "part v1.11.3-v3.0.39\n"), [])
        self.assertEqual(
            self._outdated(SUFFIXED, "part v1.11.3-v3.0.23\n"), ["v1.11.3-v3.0.23"]
        )


class TestPulledImage(unittest.TestCase):
    def _outdated(self, exists: bool | None) -> tuple[list[str], mock.MagicMock]:
        root = _repo(COMPOUND)
        with (
            mock.patch.object(
                upstream, "documents", return_value="core v3.0.39\npart v1.11.3\n"
            ),
            mock.patch.object(module, "manifest_exists", return_value=exists) as probe,
        ):
            updates = module.outdated(module.collect_entries(root), root)
        return [update.latest for update in updates], probe

    def test_a_tag_the_image_registry_lacks_is_not_pinned(self) -> None:
        latest, probe = self._outdated(False)
        self.assertEqual(latest, [])
        probe.assert_called_once_with("example/part", "v1.11.3-v3.0.39")

    def test_an_indeterminate_registry_answer_keeps_the_bump(self) -> None:
        self.assertEqual(self._outdated(None)[0], ["v1.11.3-v3.0.39"])

    def test_only_the_version_of_a_pulled_image_carries_the_image(self) -> None:
        entries = {e.key: e.image for e in module.collect_entries(_repo())}
        self.assertEqual(entries, {"app_version": "", "version": "example"})


class TestEntriesSplitByOwner(unittest.TestCase):
    """The service and the addon drift checks each read their own half."""

    def setUp(self) -> None:
        self.root = _repo()
        directory = self.root / "roles" / "web-app-example" / ROLE_DIR_META_ADDONS
        directory.mkdir(parents=True)
        (directory / "released.yml").write_text(ADDONS["released"], encoding="utf-8")

    def test_service_entries_hold_no_addon_pin(self) -> None:
        self.assertEqual(
            [(e.entity, e.addon) for e in module.service_entries(self.root)],
            [("app", False), ("app", False)],
        )

    def test_addon_entries_hold_no_service_pin(self) -> None:
        self.assertEqual(
            [(e.entity, e.addon) for e in module.addon_entries(self.root)],
            [("released", True)],
        )

    def test_collect_entries_is_both_halves_in_order(self) -> None:
        self.assertEqual(
            module.collect_entries(self.root),
            module.service_entries(self.root) + module.addon_entries(self.root),
        )


class TestCheckedOutRef(unittest.TestCase):
    def _outdated(
        self, services: str, listed: str, returncode: int = 0
    ) -> tuple[list[str], list[list[str]], str]:
        root = _repo(services)
        calls: list[list[str]] = []

        def ls_remote(argv: list[str], **_kwargs) -> subprocess.CompletedProcess:
            calls.append(argv)
            return subprocess.CompletedProcess(argv, returncode, listed, "")

        stderr = io.StringIO()
        with (
            mock.patch.object(upstream, "documents", return_value="core v4.0.2\n"),
            mock.patch.object(repository.subprocess, "run", side_effect=ls_remote),
            contextlib.redirect_stderr(stderr),
        ):
            updates = module.outdated(module.collect_entries(root), root)
        return [update.latest for update in updates], calls, stderr.getvalue()

    def test_a_ref_the_repository_lists_as_branch_or_tag_is_proposed(self) -> None:
        for listed in (
            f"{'1' * 40}\trefs/heads/v4.0.2\n",
            f"{'1' * 40}\trefs/tags/v4.0.2\n{'2' * 40}\trefs/tags/v4.0.2^{{}}\n",
        ):
            with self.subTest(listed=listed):
                latest, calls, stderr = self._outdated(REF_PINNED, listed)
                self.assertEqual(latest, ["v4.0.2"])
                self.assertEqual(stderr, "")
                self.assertEqual(
                    calls,
                    [
                        [
                            "git",
                            "ls-remote",
                            STACK,
                            "refs/heads/v4.0.2",
                            "refs/tags/v4.0.2",
                        ]
                    ],
                )

    def test_a_ref_the_repository_does_not_list_is_withheld_and_reported(
        self,
    ) -> None:
        latest, _calls, stderr = self._outdated(
            REF_PINNED, f"{'1' * 40}\trefs/heads/develop\n"
        )
        self.assertEqual(latest, [])
        self.assertIn("WARN web-app-example/stack.ref", stderr)
        self.assertIn("lists no branch or tag of that name", stderr)
        self.assertIn("withholding v3.0.39 -> v4.0.2", stderr)

    def test_a_failed_lookup_withholds_the_ref(self) -> None:
        latest, _calls, stderr = self._outdated(
            REF_PINNED, f"{'1' * 40}\trefs/heads/v4.0.2\n", returncode=128
        )
        self.assertEqual(latest, [])
        self.assertIn("could not be queried", stderr)

    def test_a_pin_other_than_the_ref_never_queries_the_repository(self) -> None:
        services = REF_PINNED.replace("ref: v3.0.39", 'version: "v3.0.39"').replace(
            "key: ref", "key: version"
        )
        latest, calls, _stderr = self._outdated(services, "")
        self.assertEqual(latest, ["v4.0.2"])
        self.assertEqual(calls, [])


class TestAddons(unittest.TestCase):
    def test_only_a_declared_or_github_released_addon_pin_is_collected(self) -> None:
        entries = module.collect_entries(_addon_repo())

        self.assertEqual(
            [
                (e.entity, e.key, e.current, e.source["type"], e.line, e.addon)
                for e in entries
            ],
            [
                ("declared", "version", "3.4", "http_regex", 3, True),
                ("released", "version", "v1.2.0", "git_tags", 3, True),
            ],
        )
        self.assertEqual(
            entries[1].source["repository"], "https://github.com/example/released.git"
        )

    def test_an_addon_pin_moves_together_with_the_archive_that_carries_it(self) -> None:
        root = _addon_repo({"released": ADDONS["released"]})
        with mock.patch.object(module, "candidates", return_value=["v1.3.0"]):
            updates = module.find_outdated_updates(root, rolling.FIXED)
        module.apply_updates(updates)

        addon = (
            root / "roles" / "web-app-example" / ROLE_DIR_META_ADDONS / "released.yml"
        )
        written = addon.read_text()  # nocheck: cache-read  just rewritten here
        self.assertIn('version: "v1.3.0"', written)
        self.assertIn("released/download/v1.3.0/app.tar.gz", written)
        self.assertIn("upstream_id: example/released", written)

    def test_every_version_in_the_archive_moves_with_its_own_prefix(self) -> None:
        root = _addon_repo(
            {
                "prefixed": ADDONS["released"].replace(
                    "v1.2.0/app.tar.gz", "v1.2.0/app-v1.2.0.tar.gz"
                ),
                "bare": ADDONS["released"].replace(
                    "v1.2.0/app.tar.gz", "v1.2.0/app-1.2.0.tar.gz"
                ),
            }
        )
        with mock.patch.object(module, "candidates", return_value=["v2.0.0"]):
            module.apply_updates(module.find_outdated_updates(root, rolling.FIXED))

        directory = root / "roles" / "web-app-example" / ROLE_DIR_META_ADDONS
        prefixed_path = directory / "prefixed.yml"
        bare_path = directory / "bare.yml"
        prefixed = prefixed_path.read_text()  # nocheck: cache-read  just rewritten here
        bare = bare_path.read_text()  # nocheck: cache-read  just rewritten here
        self.assertIn("released/download/v2.0.0/app-v2.0.0.tar.gz", prefixed)
        self.assertIn("released/download/v2.0.0/app-2.0.0.tar.gz", bare)

    def test_a_longer_version_holding_the_pin_stays(self) -> None:
        self.assertEqual(
            module.bump_archive(
                "archive: https://x.test/v1.2.0/app-11.2.0-v1.2.0.1.tar.gz",
                "v1.2.0",
                "v1.3.0",
            ),
            "archive: https://x.test/v1.3.0/app-11.2.0-v1.2.0.1.tar.gz",
        )

    def test_an_archive_that_does_not_carry_the_pin_is_reported(self) -> None:
        drifted = ADDONS["released"].replace('version: "v1.2.0"', 'version: "v1.1.0"')
        root = _addon_repo({"drifted": drifted})

        self.assertEqual(
            module.invalid_declarations(root),
            [
                (
                    "web-app-example/addons/drifted.version: config.archive does "
                    "not carry the pinned version, so a bump would move only one "
                    "of the two"
                ),
            ],
        )

    def test_an_addon_block_that_cannot_resolve_is_reported(self) -> None:
        root = _addon_repo(
            {"broken": "---\nenabled: true\nupdate:\n  type: carrier_pigeon\n"}
        )

        self.assertEqual(
            module.invalid_declarations(root),
            [
                (
                    "web-app-example/addons/broken: update.key 'version' names no "
                    "key of the addon"
                ),
                (
                    "web-app-example/addons/broken.version: unknown update.type "
                    "'carrier_pigeon', expected one of git_tags, registry_tags, npm, "
                    "http_regex, script, nextcloud_app"
                ),
            ],
        )


STORE_LISTING = read_text(
    str(Path(__file__).parent / "fixtures/nextcloud_appstore/apps.json")
)
STORE_ADDON = """\
---
enabled: true
version: "{version}"
update:
  monitored: true
  catalog: nextcloud-appstore
  upstream_id: {app_id}
"""


class TestNextcloudAppstore(unittest.TestCase):
    def _proposed(self, app_id: str, version: str, server: str) -> list[str]:
        """Args:
            app_id: the app the addon pins.
            version: the pinned release.
            server: the Nextcloud image tag the role pins.

        Returns:
            The versions the updater proposes against the fixture listing.
        """
        root = _addon_repo({app_id: STORE_ADDON.format(app_id=app_id, version=version)})
        services = root / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
        services.write_text(
            f"example:\n  image: nextcloud\n  version: {server}\n", encoding="utf-8"
        )
        with mock.patch.object(upstream, "document", return_value=STORE_LISTING):
            updates = module.find_outdated_updates(root, rolling.FIXED)
        return [update.latest for update in updates]

    def test_the_newest_supported_release_is_proposed(self) -> None:
        self.assertEqual(self._proposed("demo", "3.0.0", "34-fpm-alpine"), ["3.1.0"])

    def test_a_newer_release_for_a_later_server_is_not_proposed(self) -> None:
        self.assertEqual(self._proposed("demo", "3.1.0", "34-fpm-alpine"), [])
        self.assertEqual(self._proposed("lagging", "1.4.0", "34-fpm-alpine"), [])

    def test_the_proposal_follows_the_pinned_server(self) -> None:
        self.assertEqual(self._proposed("demo", "3.1.0", "35.0.2-fpm"), ["4.0.0"])

    def test_a_pin_ahead_of_every_supported_release_stays(self) -> None:
        self.assertEqual(self._proposed("demo", "4.0.0", "34-fpm-alpine"), [])

    def test_an_unpinned_or_unmonitored_addon_is_no_source(self) -> None:
        pinned = STORE_ADDON.format(app_id="demo", version="3.0.0")
        root = _addon_repo(
            {
                "unpinned": pinned.replace('version: "3.0.0"\n', ""),
                "unmonitored": pinned.replace("monitored: true", "monitored: false"),
            }
        )
        self.assertEqual(module.collect_entries(root), [])


class TestSemverPins(unittest.TestCase):
    def test_an_update_block_on_a_moving_tag_is_reported(self) -> None:
        root = _repo(SERVICES.replace("app_version: 2.0.0", "app_version: latest"))

        self.assertEqual(
            module.invalid_declarations(root),
            [
                (
                    "web-app-example/app.app_version: 'latest' is not a semver, so "
                    "no upstream version orders above it and the pin never moves"
                ),
            ],
        )

    def test_a_monitored_addon_on_a_moving_tag_is_reported(self) -> None:
        root = _addon_repo(
            {
                "moving": ADDONS["catalogued"].replace('"1.0.0"', '"master"'),
                "pinned": ADDONS["catalogued"],
                "unpinned": ADDONS["catalogued"].replace('version: "1.0.0"\n', ""),
                "unmonitored": ADDONS["unmonitored"].replace('"1.0.0"', '"master"'),
            }
        )

        self.assertEqual(
            module.invalid_declarations(root),
            [
                (
                    "web-app-example/addons/moving.version: 'master' is not a "
                    "semver, so no upstream version orders above it and the pin "
                    "never moves"
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()
