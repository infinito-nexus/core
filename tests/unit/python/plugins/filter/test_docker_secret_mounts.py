from __future__ import annotations

import unittest
from datetime import UTC, datetime
from pathlib import Path

from jinja2.nativetypes import NativeEnvironment

from plugins.filter.docker.secret_mounts import (
    secret_mount_services,
    secret_volumes,
    stale_secret_mounts,
)
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name

FILE_CHANGED = datetime(2026, 12, 7, 9, 0, tzinfo=UTC).timestamp()
APPLICATION_ID = "web-app-fixture"
PROJECT = entity_name(APPLICATION_ID)
TASK_FILE = Path(PROJECT_ROOT) / "tasks/utils/sync/secret_files.yml"
PROBE_FILE = Path(PROJECT_ROOT) / "tasks/utils/sync/probe.yml"
FRESH = "2026-12-07T10:00:00.123456789Z"
STALE = "2026-12-07T08:59:59.5Z"
API_SOURCE = f"/opt/compose/{PROJECT}/config/api-secret"

VOLUMES = {
    "api_secret": {
        "type": "secret",
        "source": API_SOURCE,
        "mounts": [{"service": "api", "target": "/run/secrets/api"}],
    },
    "worker_secret": {
        "type": "secret",
        "source": f"/opt/compose/{PROJECT}/config/worker-secret",
        "mounts": [
            {"service": "worker", "target": "/run/secrets/worker", "when": False}
        ],
    },
    "relay_conf": {
        "type": "config",
        "source": f"/opt/compose/{PROJECT}/config/relay.conf",
        "mounts": [{"service": "relay", "target": "/etc/relay.conf"}],
    },
}

SHARED = {
    "type": "secret",
    "source": f"/opt/compose/{PROJECT}/config/shared-secret",
    "mounts": [
        {"service": "api", "target": "/run/secrets/shared"},
        {"service": "worker", "target": "/run/secrets/shared"},
    ],
}


def _bind(source: str, destination: str) -> dict:
    return {
        "Type": "bind",
        "Source": source,
        "Destination": destination,
        "Mode": "ro",
        "RW": False,
        "Propagation": "rprivate",
    }


def _volume(name: str, destination: str) -> dict:
    return {
        "Type": "volume",
        "Name": name,
        "Source": f"/var/lib/docker/volumes/{name}/_data",
        "Destination": destination,
        "Driver": "local",
        "Mode": "z",
        "RW": True,
        "Propagation": "",
    }


def _inspect(service: str, started: str, mounts: list[dict], *, project: str) -> dict:
    return {
        "Id": f"{project}-{service}-id",
        "Name": f"/{project}-{service}-1",
        "State": {"Status": "running", "Running": True, "StartedAt": started},
        "Config": {
            "Labels": {
                "com.docker.compose.project": project,
                "com.docker.compose.service": service,
                "com.docker.compose.oneoff": "False",
            }
        },
        "Mounts": mounts,
    }


def _api(started: str, *, project: str) -> dict:
    return _inspect(
        "api",
        started,
        [_volume(f"{PROJECT}_data", "/data"), _bind(API_SOURCE, "/run/secrets/api")],
        project=project,
    )


def _stat(key: str, ctime: float | None) -> dict:
    stat = {"exists": False} if ctime is None else {"exists": True, "ctime": ctime}
    return {"item": {"key": key}, "stat": stat}


def _task_var(path: Path, name: str) -> str:
    return next(
        task["vars"][name] for task in load_yaml_any(str(path)) if "vars" in task
    )


def _task_problems(
    containers: list[dict], volumes: dict, stats: list[dict]
) -> list[str]:
    environment = NativeEnvironment()
    environment.filters.update(
        stale_secret_mounts=stale_secret_mounts, entity_name=entity_name
    )
    project = environment.from_string(
        _task_var(PROBE_FILE, "sync_secret_project")
    ).render(sync_application_id=APPLICATION_ID)
    expression = _task_var(TASK_FILE, "sync_secret_problems")
    return environment.from_string(expression).render(
        sync_secret_project=project,
        sync_secret_volumes=secret_volumes(volumes),
        sync_secret_stats={"results": stats},
        sync_secret_containers={
            "results": [{"container": container} for container in containers]
        },
    )


class TestSecretVolumes(unittest.TestCase):
    def test_only_active_secret_mounts_remain(self):
        self.assertEqual(list(secret_volumes(VOLUMES)), ["api_secret"])

    def test_the_services_that_mount_them(self):
        self.assertEqual(secret_mount_services(secret_volumes(VOLUMES)), ["api"])


class TestStaleSecretMounts(unittest.TestCase):
    def problems(self, containers: list[dict], ctime: float | None = FILE_CHANGED):
        return _task_problems(containers, VOLUMES, [_stat("api_secret", ctime)])

    def test_a_container_started_before_the_file_changed_is_stale(self):
        problems = self.problems([_api(STALE, project=PROJECT)])
        self.assertEqual(len(problems), 1)
        self.assertIn(f"{PROJECT}-api-1", problems[0])

    def test_a_container_started_after_the_file_changed_passes(self):
        self.assertEqual(self.problems([_api(FRESH, project=PROJECT)]), [])

    def test_a_container_mounting_something_else_does_not_count(self):
        other = _inspect(
            "api", FRESH, [_bind(API_SOURCE, "/run/secrets/x")], project=PROJECT
        )
        self.assertEqual(len(self.problems([other])), 1)

    def test_a_missing_secret_file_is_a_problem(self):
        self.assertEqual(
            len(self.problems([_api(FRESH, project=PROJECT)], ctime=None)), 1
        )

    def test_a_fresh_container_mounting_another_source_does_not_count(self):
        other = _inspect(
            "api",
            FRESH,
            [
                _bind(
                    f"/opt/compose/{PROJECT}/config/old-api-secret", "/run/secrets/api"
                )
            ],
            project=PROJECT,
        )
        self.assertEqual(len(self.problems([other])), 1)

    def test_a_volume_at_the_secret_target_does_not_count(self):
        other = _inspect(
            "api", FRESH, [_volume("api_secret", "/run/secrets/api")], project=PROJECT
        )
        self.assertEqual(len(self.problems([other])), 1)

    def test_a_declared_source_with_redundant_separators_still_matches(self):
        volumes = {
            "api_secret": {
                **VOLUMES["api_secret"],
                "source": f"/opt/compose//{PROJECT}/./config/api-secret",
            }
        }
        problems = _task_problems(
            [_api(FRESH, project=PROJECT)], volumes, [_stat("api_secret", FILE_CHANGED)]
        )
        self.assertEqual(problems, [])

    def test_a_container_of_another_project_does_not_count(self):
        foreign = _api(FRESH, project="otherstack")
        self.assertEqual(len(self.problems([foreign])), 1)

    def test_a_stale_container_of_another_project_does_not_fail_the_role(self):
        foreign = _api(STALE, project="otherstack")
        self.assertEqual(self.problems([_api(FRESH, project=PROJECT), foreign]), [])


class TestEveryDeclaredServiceNeedsItsMount(unittest.TestCase):
    def problems(self, containers: list[dict]) -> list[str]:
        return _task_problems(
            containers, {"shared": SHARED}, [_stat("shared", FILE_CHANGED)]
        )

    def _fresh(self, service: str) -> dict:
        return _inspect(
            service,
            FRESH,
            [_bind(SHARED["source"], "/run/secrets/shared")],
            project=PROJECT,
        )

    def test_both_services_running_fresh_pass(self):
        self.assertEqual(self.problems([self._fresh("api"), self._fresh("worker")]), [])

    def test_a_missing_worker_is_reported_beside_a_fresh_api(self):
        problems = self.problems([self._fresh("api")])
        self.assertEqual(len(problems), 1)
        self.assertIn("worker", problems[0])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
