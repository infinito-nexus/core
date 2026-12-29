from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import PLAYBOOK, play_with_fake_container

STEP = PROJECT_ROOT / "roles/sys-svc-rdbms/tasks/utils/keep_postgres_major.yml"
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "dedicated" / "volume.sh"
APP = "web-app-taiga"
SHOWN = "image tag:"
UPGRADE = {"move_major": False, "versioned_data_since": 18}


def _run(
    majors: list[str], pinned: str, options: str = "null", *, nfs: bool = False
) -> dict[str, Any]:
    """Args:
        majors: the PostgreSQL majors with a cluster in the volume.
        pinned: the PostgreSQL version the deploy pins.
        options: the driver options of the volume as JSON, where ``@DATA@``
            stands for the directory with the clusters.
        nfs: whether the clusters lie in the NFS directory of the node, beside
            an empty local volume.

    Returns:
        The run of the step, followed by a task that prints the version the
        lookup hands to the image.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "roles").symlink_to(PROJECT_ROOT / "roles")
        local = base / "volume"
        local.mkdir()
        data = base / "lib" / "taiga_database" if nfs else local
        for major in majors:
            cluster = data / major / "docker"
            (cluster / "global").mkdir(parents=True)
            (cluster / "PG_VERSION").write_text(f"{major}\n", encoding="utf-8")
            (cluster / "global" / "pg_control").touch()
        (base / "options").write_text(
            options.replace("@DATA@", str(data)), encoding="utf-8"
        )
        tasks = [
            {
                "ansible.builtin.set_fact": {
                    "_database_consumer_id": APP,
                    "dedicated_postgres_majors": {},
                }
            },
            {"ansible.builtin.include_tasks": str(STEP)},
            {
                "ansible.builtin.debug": {
                    "msg": f"{SHOWN} {{{{ lookup('database', '{APP}', 'version') }}}}."
                }
            },
        ]
        extra = {
            "DEPLOYMENT_MODE": "compose",
            "DIR_COMPOSITIONS": f"{base}/compose/",
            "DIR_VAR_LIB": f"{base}/lib",
            "storage": {"backend": "nfs" if nfs else "local"},
            "applications": {
                APP: {"services": {"postgres": {"enabled": True, "shared": False}}},
                "svc-db-postgres": {
                    "services": {
                        "postgres": {
                            "version": pinned,
                            "upgrade": UPGRADE,
                        }
                    }
                },
            },
        }
        return play_with_fake_container(base, FAKE_CONTAINER, tasks, extra)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestAnOwnPostgresKeepsItsMajor(unittest.TestCase):
    def _assert_tag(self, run: dict[str, Any], tag: str) -> None:
        self.assertEqual(0, run["rc"], run["output"])
        self.assertIn(f"{SHOWN} {tag}.", run["output"])

    def test_an_older_volume_keeps_its_major_and_only_gets_read(self) -> None:
        run = _run(["18"], "19")
        self._assert_tag(run, "18")
        self.assertEqual([["volume", "inspect", "taiga_database"]], run["calls"])

    def test_the_variant_of_the_pinned_image_stays(self) -> None:
        self._assert_tag(_run(["18"], "19.1-bookworm"), "18-bookworm")

    def test_an_empty_volume_starts_on_the_pinned_major(self) -> None:
        self._assert_tag(_run([], "19"), "19")

    def test_a_volume_already_on_the_pinned_major_ignores_older_rests(self) -> None:
        self._assert_tag(_run(["18", "19"], "19"), "19")

    def test_a_missing_volume_starts_on_the_pinned_major(self) -> None:
        self._assert_tag(_run([], "19", options="missing"), "19")

    def test_a_bound_volume_is_read_where_it_is_bound(self) -> None:
        options = '{"type": "none", "o": "bind", "device": "@DATA@"}'
        self._assert_tag(_run(["18"], "19", options=options), "18")

    def test_a_bound_directory_that_is_gone_starts_on_the_pinned_major(self) -> None:
        options = '{"type": "none", "o": "bind", "device": "@DATA@/gone"}'
        self._assert_tag(_run(["18"], "19", options=options), "19")

    def test_data_on_nfs_counts_while_the_node_has_no_volume(self) -> None:
        self._assert_tag(_run(["18"], "19", options="missing", nfs=True), "18")

    def test_data_on_nfs_counts_while_the_volume_looks_empty(self) -> None:
        self._assert_tag(_run(["18"], "19", nfs=True), "18")

    def test_a_tag_without_a_major_is_left_alone(self) -> None:
        self._assert_tag(_run(["18"], "latest"), "latest")

    def test_a_major_without_a_matching_image_layout_stops(self) -> None:
        run = _run(["17"], "19")
        self.assertNotEqual(0, run["rc"])
        self.assertIn("was written by PostgreSQL 17", run["output"])


if __name__ == "__main__":
    unittest.main()
