import importlib.util
import unittest
from typing import ClassVar

from ansible.errors import AnsibleFilterError

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-peertube"


def _load_module():
    plugin_path = ROLE_DIR / "filter_plugins" / "peertube_upgrade.py"
    spec = importlib.util.spec_from_file_location("peertube_upgrade", plugin_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_mod = _load_module()
LAST_MIGRATION_VERSIONS = _mod.LAST_MIGRATION_VERSIONS
peertube_release = _mod.peertube_release
peertube_migration_version = _mod.peertube_migration_version
peertube_pin = _mod.peertube_pin
peertube_reached_record = _mod.peertube_reached_record
peertube_fork_problems = _mod.peertube_fork_problems
peertube_upgrade_plan = _mod.peertube_upgrade_plan
peertube_migration_scripts = _mod.peertube_migration_scripts
FilterModule = _mod.FilterModule


def _key(release):
    return tuple(int(part) for part in release.split("."))


def _service(version, **overrides):
    """
    Args:
        version: the pinned ``services.peertube.version``.
        overrides: further keys of the entry the inventory sets.

    Returns:
        The merged ``services.peertube`` entry of a deploy.
    """
    entry = load_yaml(ROLE_DIR / ROLE_FILE_META_SERVICES)["peertube"]
    fork = {**entry["fork"], **overrides.pop("fork", {})}
    return {**entry, "version": version, **overrides, "fork": fork}


def _plan(version, marker, migration, **overrides):
    pin = peertube_pin(_service(version, **overrides))
    return peertube_upgrade_plan(pin, marker, migration)


class TestPinnedReleaseCoverage(unittest.TestCase):
    SCRIPT_RELEASES: ClassVar[tuple[str, ...]] = (
        "6.3.0",
        "7.2.0",
        "8.0.0",
        "8.1.0",
        "8.3.0",
    )

    def _pinned(self):
        services = load_yaml(ROLE_DIR / ROLE_FILE_META_SERVICES)
        return peertube_release(services["peertube"]["version"])

    def test_pinned_release_has_a_migration_version(self):
        self.assertIn(self._pinned(), LAST_MIGRATION_VERSIONS)

    def test_migration_versions_never_decrease_with_the_release(self):
        ordered = sorted(LAST_MIGRATION_VERSIONS, key=_key)
        versions = [LAST_MIGRATION_VERSIONS[release] for release in ordered]
        self.assertEqual(versions, sorted(versions))

    def test_every_script_release_up_to_the_pin_raises_the_migration(self):
        pinned = _key(self._pinned())
        ordered = sorted(LAST_MIGRATION_VERSIONS, key=_key)
        for script_release in self.SCRIPT_RELEASES:
            if _key(script_release) > pinned:
                continue
            with self.subTest(script_release=script_release):
                self.assertIn(script_release, LAST_MIGRATION_VERSIONS)
                index = ordered.index(script_release)
                self.assertGreater(
                    LAST_MIGRATION_VERSIONS[script_release],
                    LAST_MIGRATION_VERSIONS[ordered[index - 1]],
                )


class TestPeertubeRelease(unittest.TestCase):
    def test_strips_the_tag_prefix(self):
        self.assertEqual(peertube_release("v8.3.1"), "8.3.1")

    def test_strips_the_distribution_suffix(self):
        self.assertEqual(peertube_release("v7.3.0-bookworm"), "7.3.0")

    def test_keeps_a_recorded_release(self):
        self.assertEqual(peertube_release(" 8.3.1\n"), "8.3.1")

    def test_rejects_a_rolling_tag(self):
        with self.assertRaises(AnsibleFilterError):
            peertube_release("production-bookworm")


class TestPeertubeMigrationVersion(unittest.TestCase):
    def test_returns_the_last_migration_of_the_release(self):
        self.assertEqual(peertube_migration_version("v8.3.1"), 1130)

    def test_rejects_a_release_missing_from_the_table(self):
        with self.assertRaises(AnsibleFilterError):
            peertube_migration_version("v99.0.0")


class TestPeertubeUpgradePlan(unittest.TestCase):
    def test_fresh_install_has_no_data(self):
        plan = _plan("v8.3.1", "", "")
        self.assertEqual(plan["data"], "")

    def test_fresh_install_runs_no_upgrade(self):
        self.assertFalse(_plan("v8.3.1", "", "")["upgrade"])

    def test_fresh_install_keeps_the_seeded_assets(self):
        self.assertFalse(_plan("v8.3.1", "", "")["replace_assets"])

    def test_unmarked_data_is_placed_by_its_migration(self):
        self.assertEqual(_plan("v8.3.1", "", "925")["data"], "7.3.0")

    def test_unmarked_older_data_needs_an_upgrade(self):
        self.assertTrue(_plan("v8.3.1", "", "925")["upgrade"])

    def test_unmarked_data_gets_new_assets(self):
        self.assertTrue(_plan("v8.3.1", "", "1130")["replace_assets"])

    def test_redeploy_of_the_pinned_release_changes_nothing(self):
        plan = _plan("v8.3.1", "8.3.1", "1130")
        self.assertEqual(
            (plan["data"], plan["upgrade"], plan["replace_assets"]),
            ("8.3.1", False, False),
        )

    def test_patch_release_with_the_same_migration_replaces_assets(self):
        plan = _plan("v8.2.4", "8.2.3", "1040")
        self.assertEqual(
            (plan["data"], plan["upgrade"], plan["replace_assets"]),
            ("8.2.3", True, True),
        )

    def test_shared_migration_is_placed_at_the_pin_not_beyond(self):
        self.assertEqual(_plan("v8.2.3", "", "1040")["data"], "8.2.3")

    def test_restored_older_data_outranks_the_marker(self):
        self.assertEqual(_plan("v8.3.1", "8.3.1", "925")["data"], "7.3.0")

    def test_interrupted_upgrade_resumes_from_the_marker(self):
        self.assertEqual(_plan("v8.3.1", "7.3.0", "1130")["data"], "7.3.0")

    def test_unreadable_database_falls_back_to_the_marker(self):
        self.assertEqual(_plan("v8.3.1", "8.0.2", None)["data"], "8.0.2")

    def test_unreadable_database_without_marker_keeps_the_assets(self):
        self.assertFalse(_plan("v8.3.1", "", None)["replace_assets"])

    def test_emptied_database_runs_no_scripts(self):
        self.assertFalse(_plan("v8.3.1", "7.3.0", "")["upgrade"])

    def test_emptied_database_still_replaces_stale_assets(self):
        self.assertTrue(_plan("v8.3.1", "7.3.0", "")["replace_assets"])

    def test_newer_marker_refuses_the_downgrade(self):
        with self.assertRaises(AnsibleFilterError):
            _plan("v8.2.4", "8.3.1", "1040")

    def test_newer_migration_refuses_the_downgrade(self):
        with self.assertRaises(AnsibleFilterError):
            _plan("v8.2.4", "", "1130")

    def test_data_older_than_the_table_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            _plan("v8.3.1", "", "700")


class TestPeertubeForkUpgradePlan(unittest.TestCase):
    COMMIT = "0123456789abcdef0123456789abcdef01234567"
    OTHER_COMMIT = "76543210fedcba9876543210fedcba9876543210"
    IMAGE: ClassVar[dict] = {
        "image": "registry.example/fork/peertube",
        "fork": {"migration_version": 1225},
    }

    def _build(self, commit, migration_version):
        return {
            "custom": True,
            "fork": {
                "repository": "https://git.example/peertube.git",
                "commit": commit,
                "migration_version": migration_version,
            },
        }

    def _marker(self, version, **overrides):
        return peertube_pin(_service(version, **overrides))["marker"]

    def test_the_upstream_image_records_only_its_release(self):
        self.assertEqual(self._marker("v9.0.1"), "9.0.1")

    def test_the_first_fork_deploy_replaces_the_upstream_assets(self):
        for name, fork in (
            ("image", self.IMAGE),
            ("build", self._build(self.COMMIT, 1225)),
        ):
            with self.subTest(way=name):
                plan = _plan("v9.0.1", "9.0.1", "1210", **fork)
                self.assertEqual(
                    (plan["data"], plan["upgrade"], plan["replace_assets"]),
                    ("9.0.1", False, True),
                )

    def test_the_first_fork_deploy_may_migrate_at_the_same_release(self):
        self.assertTrue(_plan("v9.0.1", "9.0.1", "1210", **self.IMAGE)["migrate"])

    def test_a_redeploy_of_the_same_fork_changes_nothing(self):
        for name, fork in (
            ("image", self.IMAGE),
            ("build", self._build(self.COMMIT, 1225)),
        ):
            with self.subTest(way=name):
                marker = self._marker("v9.0.1", **fork)
                plan = _plan("v9.0.1", marker, "1225", **fork)
                self.assertEqual(
                    (plan["migrate"], plan["upgrade"], plan["replace_assets"]),
                    (False, False, False),
                )

    def test_another_commit_of_the_fork_replaces_the_assets(self):
        marker = self._marker("v9.0.1", **self._build(self.COMMIT, 1225))
        plan = _plan("v9.0.1", marker, "1225", **self._build(self.OTHER_COMMIT, 1225))
        self.assertTrue(plan["replace_assets"])

    def test_another_tag_of_the_fork_replaces_the_assets(self):
        marker = self._marker("v9.0.1-one", **self.IMAGE)
        plan = _plan("v9.0.1-two", marker, "1225", **self.IMAGE)
        self.assertTrue(plan["replace_assets"])

    def test_a_fork_without_migrations_gives_way_to_upstream(self):
        marker = self._marker("v9.0.1", **self._build(self.COMMIT, ""))
        plan = _plan("v9.0.1", marker, "1210")
        self.assertEqual((plan["upgrade"], plan["replace_assets"]), (False, True))

    def test_data_above_the_declared_migration_is_refused(self):
        with self.assertRaisesRegex(
            AnsibleFilterError, r"services\.peertube\.fork\.migration_version"
        ):
            _plan("v9.0.1", "9.0.1", "1226", **self.IMAGE)

    def test_a_newer_upstream_release_refuses_data_of_a_fork(self):
        marker = self._marker("v8.3.1", image="fork", fork={"migration_version": 1140})
        for migration in ("1140", None):
            with (
                self.subTest(migration=migration),
                self.assertRaisesRegex(
                    AnsibleFilterError,
                    r"services\.peertube\.fork\.migration_version",
                ),
            ):
                _plan("v9.0.1", marker, migration)

    def test_a_restore_from_before_the_fork_upgrades_to_upstream(self):
        marker = self._marker("v8.3.1", image="fork", fork={"migration_version": 1140})
        plan = _plan("v9.0.1", marker, "1130")
        self.assertEqual((plan["upgrade"], plan["marker"]), (True, "8.3.1"))

    def test_an_interrupted_fork_upgrade_keeps_what_the_fork_left(self):
        marker = self._marker("v8.3.1", image="fork", fork={"migration_version": 1140})
        plan = _plan("v9.0.1", marker, "1140", **self.IMAGE)
        self.assertTrue(plan["upgrade"])
        resumed = _plan("v9.0.1", plan["marker"], "1225", **self.IMAGE)
        self.assertEqual((resumed["data"], resumed["upgrade"]), ("8.3.1", True))
        with self.assertRaises(AnsibleFilterError):
            _plan("v9.0.1", plan["marker"], "1140")

    def _refuses(self, version, marker, migration, **overrides):
        with self.assertRaisesRegex(
            AnsibleFilterError, r"services\.peertube\.fork\.migration_version"
        ):
            _plan(version, marker, migration, **overrides)

    def test_a_first_fork_deploy_that_stops_leaves_the_fork_on_record(self):
        for name, marker, migration in (
            ("upstream data", "8.3.1", "1130"),
            ("no data", "", ""),
        ):
            with self.subTest(before=name):
                started = _plan(
                    "v8.3.1",
                    marker,
                    migration,
                    image="fork",
                    fork={"migration_version": 1140},
                )
                self.assertEqual(
                    started["marker"].split(),
                    ["8.3.1", "fork:v8.3.1", "1140", "incomplete"],
                )
                for reached in ("1140", "1135", None):
                    with self.subTest(reached=reached):
                        self._refuses("v9.0.1", started["marker"], reached)

    def test_only_a_stopped_deploy_without_a_database_may_lose_its_record(self):
        for name, overrides in (
            ("declared", self.IMAGE),
            ("undeclared", {"image": self.IMAGE["image"]}),
        ):
            stopped = _plan("v9.0.1", "", "", **overrides)["marker"]
            finished = self._marker("v9.0.1", **self.IMAGE)
            for marker, migration in (
                (stopped, None),
                (stopped, "1225"),
                (finished, None),
            ):
                with (
                    self.subTest(fork=name, marker=marker, migration=migration),
                    self.assertRaises(AnsibleFilterError) as refusal,
                ):
                    _plan("v9.0.1", marker, migration)
                self.assertEqual(
                    "delete peertube.release" in str(refusal.exception),
                    marker == stopped and migration is None,
                )

    def test_an_interrupted_upgrade_to_a_fork_stays_with_the_fork(self):
        started = _plan("v9.0.1", "8.3.1", "1130", **self.IMAGE)
        for reached in ("1180", "1210", "1225"):
            with self.subTest(reached=reached):
                self._refuses("v9.0.1", started["marker"], reached)
                resumed = _plan("v9.0.1", started["marker"], reached, **self.IMAGE)
                self.assertEqual((resumed["data"], resumed["upgrade"]), ("8.3.1", True))

    def test_a_fork_that_never_migrated_the_data_gives_way_to_upstream(self):
        started = _plan(
            "v8.3.1", "8.3.1", "1130", image="fork", fork={"migration_version": 1140}
        )
        plan = _plan("v9.0.1", started["marker"], "1130")
        self.assertEqual((plan["data"], plan["upgrade"]), ("8.3.1", True))

    def test_an_undeclared_fork_that_stops_is_found_by_its_data(self):
        started = _plan("v8.3.1", "8.3.1", "1130", image="fork")
        self._refuses("v9.0.1", started["marker"], "1140")
        self._refuses("v8.3.1", started["marker"], "1140", image="fork")

    def test_an_interrupted_upgrade_to_an_undeclared_fork_resumes(self):
        started = _plan("v9.0.1", "8.3.1", "1130", image="fork")
        for reached in ("1180", "1210", None):
            with self.subTest(reached=reached):
                resumed = _plan("v9.0.1", started["marker"], reached, image="fork")
                self.assertEqual((resumed["data"], resumed["upgrade"]), ("8.3.1", True))

    def test_an_undeclared_fork_that_stops_is_refused_without_the_database(self):
        started = _plan("v8.3.1", "8.3.1", "1130", image="fork")
        for name, version, overrides in (
            ("newer upstream", "v9.0.1", {}),
            ("same upstream", "v8.3.1", {}),
            ("another fork", "v8.3.1", {"image": "other"}),
        ):
            with self.subTest(next=name):
                self._refuses(version, started["marker"], None, **overrides)

    def test_an_undeclared_fork_that_completed_gives_way_without_the_database(self):
        marker = self._marker("v8.3.1", image="fork")
        plan = _plan("v9.0.1", marker, None)
        self.assertEqual((plan["data"], plan["upgrade"]), ("8.3.1", True))

    def test_the_number_the_server_reached_counts_without_the_database(self):
        pin = peertube_pin(_service("v8.3.1", image="fork"))
        reached = peertube_reached_record(pin, "8.3.1", 1140)
        for migration in ("1140", None):
            with self.subTest(migration=migration):
                self._refuses("v9.0.1", reached, migration)
        declared = _plan(
            "v8.3.1", reached, "1140", image="fork", fork={"migration_version": 1140}
        )
        self.assertTrue(declared["replace_assets"])

    def test_older_data_of_the_same_fork_is_still_data_of_a_fork(self):
        marker = self._marker("v8.3.1", image="fork", fork={"migration_version": 1140})
        for migration in ("1135", "1128"):
            with self.subTest(migration=migration):
                self._refuses("v9.0.1", marker, migration)

    def test_a_fork_may_end_at_the_last_migration_of_its_new_release(self):
        marker = self._marker("v8.3.1", image="fork", fork={"migration_version": 1140})
        moved = {"image": "fork", "fork": {"migration_version": 1210}}
        plan = _plan("v9.0.1", marker, "1140", **moved)
        self.assertEqual((plan["data"], plan["upgrade"]), ("8.3.1", True))
        self._refuses("v9.0.1", self._marker("v9.0.1", **moved), "1210")

    def test_a_deploy_that_stopped_replaces_the_client_in_both_directions(self):
        fork = self._build(self.COMMIT, "")
        to_fork = _plan("v9.0.1", "9.0.1", "1210", **fork)["marker"]
        to_upstream = _plan("v9.0.1", self._marker("v9.0.1", **fork), "1210")["marker"]
        for name, marker in (("fork", to_fork), ("upstream", to_upstream)):
            for target, image in (("fork", fork), ("upstream", {})):
                with self.subTest(stopped=name, next=target):
                    plan = _plan("v9.0.1", marker, "1210", **image)
                    self.assertTrue(plan["replace_assets"])
                    self.assertTrue(plan["migrate"])

    def test_only_a_changed_deploy_records_something_before_the_start(self):
        fork = self._build(self.COMMIT, 1225)
        for name, plan in (
            ("upstream", _plan("v9.0.1", "9.0.1", "1210")),
            ("first upstream", _plan("v9.0.1", "", "")),
            (
                "undeclared fork",
                _plan("v9.0.1", self._marker("v9.0.1", image="f"), "1210", image="f"),
            ),
            ("fork", _plan("v9.0.1", self._marker("v9.0.1", **fork), "1225", **fork)),
        ):
            with self.subTest(redeploy=name):
                self.assertEqual(plan["marker"], "")

    def test_an_upstream_upgrade_records_the_release_of_the_data(self):
        self.assertEqual(_plan("v8.3.1", "8.0.2", "970")["marker"], "8.0.2")


class TestPeertubeMigrationScripts(unittest.TestCase):
    LISTING: ClassVar[list[str]] = [
        "peertube-4.0.js",
        "peertube-8.3.js",
        "peertube-7.2.js",
        "peertube-8.1.js",
        "peertube-8.0.js",
        "peertube-8.0.js.map",
        "peertube-5.0.js",
    ]

    def test_runs_the_scripts_above_the_data_in_release_order(self):
        self.assertEqual(
            peertube_migration_scripts(self.LISTING, "7.3.0", "8.3.1"),
            ["peertube-8.0.js", "peertube-8.1.js", "peertube-8.3.js"],
        )

    def test_skips_the_script_of_the_release_the_data_is_on(self):
        self.assertEqual(
            peertube_migration_scripts(self.LISTING, "8.1.0", "8.3.1"),
            ["peertube-8.3.js"],
        )

    def test_stops_at_the_pinned_release(self):
        self.assertEqual(
            peertube_migration_scripts(self.LISTING, "7.3.0", "8.2.4"),
            ["peertube-8.0.js", "peertube-8.1.js"],
        )

    def test_accepts_a_patch_level_script(self):
        self.assertEqual(
            peertube_migration_scripts(["peertube-8.4.1.js"], "8.4.0", "8.4.1"),
            ["peertube-8.4.1.js"],
        )

    def test_plan_of_unmarked_7_3_data_selects_the_v8_scripts(self):
        plan = _plan("v8.3.1", "", "925")
        self.assertEqual(
            peertube_migration_scripts(self.LISTING, plan["data"], plan["pinned"]),
            ["peertube-8.0.js", "peertube-8.1.js", "peertube-8.3.js"],
        )


class TestFilterModule(unittest.TestCase):
    def test_registers_every_filter(self):
        self.assertEqual(
            set(FilterModule().filters()),
            {
                "peertube_fork_problems",
                "peertube_pin",
                "peertube_reached_record",
                "peertube_upgrade_plan",
                "peertube_migration_scripts",
            },
        )


if __name__ == "__main__":
    unittest.main()
