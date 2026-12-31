# covers: roles/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import base64
import unittest
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

from ._inventory import (
    COMMIT,
    FORK_BUILD,
    FORK_IMAGE,
    FORK_MIGRATION,
    UPSTREAM,
    render,
    role_file,
    task,
    tasks,
    with_fork,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

STACK_HOST = "tasks/01_stack_host.yml"
DETECT = "tasks/upgrade/detect.yml"
SCHEMA = "tasks/02_fix-application-schema.yml"
UPSTREAM_MIGRATION = 1210
FORK_IMAGE_REFERENCE = f"{FORK_IMAGE['image']}:{FORK_IMAGE['version']}"
IMAGES = (
    ("upstream", UPSTREAM, UPSTREAM_MIGRATION),
    ("image", FORK_IMAGE, FORK_MIGRATION),
    ("build", FORK_BUILD, FORK_MIGRATION),
)


def hold(conditions: list[str], peertube: Mapping[str, Any], **facts: Any) -> bool:
    """
    Args:
        conditions: the conditions of a task.
        peertube: what the inventory sets below ``services.peertube``.
        facts: the registered results the conditions read.

    Returns:
        Whether every condition is true.
    """
    return all(render(f"{{{{ {entry} }}}}", peertube, **facts) for entry in conditions)


def migrated(peertube: Mapping[str, Any], migration: int) -> str:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        migration: the migration the started server left its database at.

    Returns:
        The message the deploy stops with, ``""`` when it goes on.
    """
    check = task(STACK_HOST, "ansible.builtin.assert")["ansible.builtin.assert"]
    facts = {"_peertube_migrated": {"rows": [[migration]]}}
    if hold(check["that"], peertube, **facts):
        return ""
    return render(check["fail_msg"], peertube, **facts)


def recorded(peertube: Mapping[str, Any]) -> str:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.

    Returns:
        The ``peertube.release`` file a finished deploy leaves.
    """
    *_, last = tasks(STACK_HOST, "ansible.builtin.copy")
    return render(last["ansible.builtin.copy"]["content"], peertube)


class Deploy(NamedTuple):
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        marker: the ``peertube.release`` file of the host.
        migration: the migration of the existing data.
    """

    peertube: Mapping[str, Any]
    marker: str
    migration: int

    def plan(self) -> dict[str, Any]:
        """
        Returns:
            The plan the detection hands to the later tasks.
        """
        step = task(DETECT, "ansible.builtin.set_fact")
        content = base64.b64encode(self.marker.encode()).decode()
        facts = {
            "_peertube_marker_stat": {"stat": {"exists": True}},
            "_peertube_marker": {"content": content},
            "_peertube_app_table": {"rows": [["application"]]},
            "_peertube_data_migration": {"rows": [[self.migration]]},
        }
        return render(
            step["ansible.builtin.set_fact"]["_peertube_upgrade"],
            self.peertube,
            **facts,
            **step["vars"],
        )

    def started(self) -> str:
        """
        Returns:
            What the deploy records before it starts the image, ``""`` when it
            leaves the file alone.
        """
        copy = task(DETECT, "ansible.builtin.copy")
        facts = {"_peertube_upgrade": self.plan()}
        if not hold([copy["when"]], self.peertube, **facts):
            return ""
        return render(copy["ansible.builtin.copy"]["content"], self.peertube, **facts)

    def reached(self, migration: int) -> str:
        """
        Args:
            migration: the migration the started server left its database at.

        Returns:
            What the deploy records before it checks that migration, ``""``
            when it leaves the file alone.
        """
        first, *_ = tasks(STACK_HOST, "ansible.builtin.copy")
        facts = {
            "_peertube_upgrade": self.plan(),
            "_peertube_migrated": {"rows": [[migration]]},
        }
        if not hold(first["when"], self.peertube, **facts):
            return ""
        return render(first["ansible.builtin.copy"]["content"], self.peertube, **facts)

    def health_retries(self) -> int:
        """
        Returns:
            How often the deploy polls the started server before it gives up.
        """
        wait = task(SCHEMA, "ansible.builtin.include_tasks")
        return int(
            render(
                wait["vars"]["peertube_health_retries"],
                self.peertube,
                _peertube_upgrade=self.plan(),
            )
        )


def redeploy(peertube: Mapping[str, Any], migration: int) -> Deploy:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        migration: the migration the image left its data at.

    Returns:
        The deploy of the image that already runs on the host.
    """
    return Deploy(peertube, recorded(peertube), migration)


def after_upstream(peertube: Mapping[str, Any]) -> Deploy:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.

    Returns:
        The deploy on a host that runs the upstream image so far.
    """
    return Deploy(peertube, recorded(UPSTREAM), UPSTREAM_MIGRATION)


class TestSchemaCheck(unittest.TestCase):
    def test_each_image_passes_at_its_own_last_migration(self) -> None:
        for name, peertube, migration in IMAGES:
            with self.subTest(image=name):
                self.assertEqual(migrated(peertube, migration), "")

    def test_an_undeclared_fork_migration_names_the_key_to_set(self) -> None:
        message = migrated({**FORK_IMAGE, "fork": {}}, FORK_MIGRATION)
        self.assertIn("services.peertube.fork.migration_version", message)
        self.assertIn(str(FORK_MIGRATION), message)

    def test_a_server_that_skipped_migrations_stops_the_deploy(self) -> None:
        for name, peertube, _ in IMAGES:
            with self.subTest(image=name):
                self.assertNotEqual(migrated(peertube, UPSTREAM_MIGRATION - 1), "")


class TestReleaseFile(unittest.TestCase):
    def test_the_upstream_image_leaves_its_release_alone_in_the_file(self) -> None:
        for release in ("9.0.1", "8.3.2", "7.3.0"):
            for version in (f"v{release}", f"v{release}-bookworm"):
                with self.subTest(version=version):
                    self.assertEqual(recorded({"version": version}), f"{release}\n")

    def test_a_mirror_of_the_upstream_image_is_the_upstream_image(self) -> None:
        for prefix in ("docker.io", "ghcr.io/owner/repository/mirror/docker.io"):
            with self.subTest(prefix=prefix):
                mirror = {**UPSTREAM, "image": f"{prefix}/chocobozzz/peertube"}
                self.assertEqual(recorded(mirror), recorded(UPSTREAM))
                self.assertFalse(after_upstream(mirror).plan()["replace_assets"])

    def test_an_image_that_only_ends_alike_is_a_fork(self) -> None:
        for image in ("notchocobozzz/peertube", "registry.example/peertube"):
            with self.subTest(image=image):
                self.assertIn(image, recorded({**FORK_IMAGE, "image": image}))

    def test_a_fork_adds_its_image_and_its_last_migration(self) -> None:
        for peertube, image in (
            (FORK_IMAGE, FORK_IMAGE_REFERENCE),
            (FORK_BUILD, COMMIT),
        ):
            for migration in (FORK_MIGRATION, UPSTREAM_MIGRATION + 1):
                with self.subTest(image=image, migration=migration):
                    fork = with_fork(peertube, migration_version=migration)
                    self.assertEqual(recorded(fork), f"9.0.1\n{image}\n{migration}\n")

    def test_the_next_deploy_of_the_same_image_finds_nothing_to_replace(self) -> None:
        for name, peertube, migration in IMAGES:
            with self.subTest(image=name):
                again = redeploy(peertube, migration).plan()
                self.assertFalse(again["replace_assets"])

    def test_a_fork_after_the_upstream_image_replaces_the_client(self) -> None:
        self.assertTrue(after_upstream(FORK_BUILD).plan()["replace_assets"])


class TestRecordOfAnUnfinishedDeploy(unittest.TestCase):
    UNDECLARED: ClassVar[dict[str, Any]] = {**FORK_IMAGE, "fork": {}}

    def test_a_fork_is_on_record_before_its_server_starts(self) -> None:
        for name, peertube, _ in IMAGES[1:]:
            with self.subTest(image=name):
                self.assertEqual(
                    after_upstream(peertube).started(),
                    f"{recorded(peertube)}incomplete\n",
                )

    def test_a_redeploy_leaves_the_record_alone(self) -> None:
        for name, peertube, migration in IMAGES:
            with self.subTest(image=name):
                self.assertEqual(redeploy(peertube, migration).started(), "")

    def test_a_number_nobody_declared_is_recorded(self) -> None:
        for migration in (FORK_MIGRATION, UPSTREAM_MIGRATION + 1):
            with self.subTest(migration=migration):
                self.assertEqual(
                    after_upstream(self.UNDECLARED).reached(migration),
                    f"9.0.1\n{FORK_IMAGE_REFERENCE}\n{migration}\nincomplete\n",
                )

    def test_an_expected_number_is_not_recorded_twice(self) -> None:
        undeclared = ("undeclared", self.UNDECLARED, UPSTREAM_MIGRATION)
        for name, peertube, migration in (*IMAGES, undeclared):
            with self.subTest(image=name):
                self.assertEqual(after_upstream(peertube).reached(migration), "")

    def test_the_number_is_recorded_before_the_deploy_may_stop(self) -> None:
        def position(module: str) -> int:
            return next(
                index
                for index, entry in enumerate(role_file(STACK_HOST))
                if module in entry
            )

        self.assertLess(
            position("ansible.builtin.copy"), position("ansible.builtin.assert")
        )


class TestMigrationWait(unittest.TestCase):
    def test_a_deploy_that_migrates_waits_longer_than_a_redeploy(self) -> None:
        upgrade = Deploy(UPSTREAM, recorded({"version": "v8.3.2"}), 1130)
        again = redeploy(UPSTREAM, UPSTREAM_MIGRATION).health_retries()
        for name, deploy in (
            ("first fork", after_upstream(FORK_BUILD)),
            ("upgrade", upgrade),
        ):
            with self.subTest(deploy=name):
                self.assertGreater(deploy.health_retries(), again)

    def test_the_first_fork_deploy_waits_as_long_as_an_upgrade(self) -> None:
        upgrade = Deploy(UPSTREAM, recorded({"version": "v8.3.2"}), 1130)
        self.assertEqual(
            after_upstream(FORK_BUILD).health_retries(), upgrade.health_retries()
        )

    def test_a_redeploy_of_a_fork_waits_as_long_as_one_of_upstream(self) -> None:
        self.assertEqual(
            {
                redeploy(peertube, migration).health_retries()
                for _, peertube, migration in IMAGES
            },
            {redeploy(UPSTREAM, UPSTREAM_MIGRATION).health_retries()},
        )


if __name__ == "__main__":
    unittest.main()
