from __future__ import annotations

import unittest
from datetime import UTC, datetime

from plugins.filter.docker.secret_mounts import (
    secret_mount_services,
    secret_volumes,
    stale_secret_mounts,
)

FILE_CHANGED = datetime(2026, 12, 7, 9, 0, tzinfo=UTC).timestamp()

VOLUMES = {
    "api_secret": {
        "type": "secret",
        "source": "/etc/app/api-secret",
        "mounts": [{"service": "api", "target": "/run/secrets/api"}],
    },
    "worker_secret": {
        "type": "secret",
        "source": "/etc/app/worker-secret",
        "mounts": [
            {"service": "worker", "target": "/run/secrets/worker", "when": False}
        ],
    },
    "relay_conf": {
        "type": "config",
        "source": "/etc/app/relay.conf",
        "mounts": [{"service": "relay", "target": "/etc/relay.conf"}],
    },
}


def _container(name: str, started: str, target: str = "/run/secrets/api") -> dict:
    return {
        "Name": f"/{name}",
        "State": {"StartedAt": started},
        "Mounts": [{"Destination": target}],
    }


def _stat(key: str, ctime: float | None) -> dict:
    stat = {"exists": False} if ctime is None else {"exists": True, "ctime": ctime}
    return {"item": {"key": key}, "stat": stat}


class TestSecretVolumes(unittest.TestCase):
    def test_only_active_secret_mounts_remain(self):
        self.assertEqual(list(secret_volumes(VOLUMES)), ["api_secret"])

    def test_the_services_that_mount_them(self):
        self.assertEqual(secret_mount_services(secret_volumes(VOLUMES)), ["api"])


class TestStaleSecretMounts(unittest.TestCase):
    def setUp(self):
        self.volumes = secret_volumes(VOLUMES)

    def problems(self, containers: list[dict], ctime: float | None = FILE_CHANGED):
        return stale_secret_mounts(
            containers, self.volumes, [_stat("api_secret", ctime)]
        )

    def test_a_container_started_before_the_file_changed_is_stale(self):
        problems = self.problems([_container("app-api", "2026-12-07T08:59:59.5Z")])
        self.assertEqual(len(problems), 1)
        self.assertIn("app-api", problems[0])

    def test_a_container_started_after_the_file_changed_passes(self):
        started = "2026-12-07T09:00:01.123456789Z"
        self.assertEqual(self.problems([_container("app-api", started)]), [])

    def test_a_container_mounting_something_else_does_not_count(self):
        other = _container("other-api", "2026-12-07T10:00:00Z", "/run/secrets/x")
        self.assertEqual(len(self.problems([other])), 1)

    def test_a_missing_secret_file_is_a_problem(self):
        fresh = _container("app-api", "2026-12-07T10:00:00Z")
        self.assertEqual(len(self.problems([fresh], ctime=None)), 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
