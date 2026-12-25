from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = PROJECT_ROOT / "roles" / "svc-cache-package"
SCRIPT = ROLE / "files" / "shell" / "bootstrap.sh"
POLICY = "infinito-idle"
CREATE_POLICY = "POST /rest/internal/cleanup-policies"
CREATE_TASK = "POST /extdirect"
CREATE_PYPI = "POST /rest/v1/repositories/pypi/proxy"
PUT_PYPI = "PUT /rest/v1/repositories/pypi/proxy/pypi-proxy"
CHANGE_PASSWORD = "PUT /rest/v1/security/users/admin/change-password"
CLEANUP = "repository.cleanup"
COMPACT = "blobstore.compact"
LIST_CLEANUP = f"GET /rest/v1/tasks?type={CLEANUP}"
LIST_COMPACT = f"GET /rest/v1/tasks?type={COMPACT}"
COMPACT_NAME = "infinito compact default"
COMPACT_TASK = {COMPACT: COMPACT_NAME}
CLEANUP_TASK = {CLEANUP: "Cleanup service"}
DUPLICATE = f"Task with name '{COMPACT_NAME}' already exists"
DAILY = re.compile(r"^0 \d{1,2} \d{1,2} \* \* \?$")
UPSTREAMS = (
    "pypi-proxy|pypi|https://pypi.org/|||,"  # nocheck: url  upstream list fixture
    "apt-debian|apt|http://deb.debian.org/debian|bookworm||,"  # nocheck: url  fixture
    "raw-githubusercontent|raw|https://raw.githubusercontent.com/|||"  # nocheck: url
)

FIXTURES = Path(__file__).parent / "fixtures"
NOOP = FIXTURES / "noop.sh"
NEXUS = FIXTURES / "_nexus.py"
DOCKER_EXEC = FIXTURES / "docker_exec.sh"
DATA_DIR = "/nexus-data"
PASSWORD = r"""p"a\ss 'w' $HOME #1"""


class NexusCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = read_text(str(SCRIPT))
        self.assertIn(f"{DATA_DIR}/", source)
        self.data = root / "nexus-data"
        self.data.mkdir()
        self.script = root / "bootstrap.sh"
        self.script.write_text(source.replace(f"{DATA_DIR}/", f"{self.data}/"))
        self.bin = root / "bin"
        self.bin.mkdir()
        (self.bin / "curl").symlink_to(NEXUS)
        (self.bin / "docker").symlink_to(DOCKER_EXEC)
        (self.bin / "sleep").symlink_to(NOOP)
        self.admin = root / "admin"
        self.admin.write_text("admin123")
        self.refusals = root / "refusals"
        self.refusals.write_text("0")
        self.tasks = root / "tasks"
        self.tasks.write_text(json.dumps(CLEANUP_TASK | COMPACT_TASK))
        self.log = root / "requests"
        self.done = self.data / ".infinito-bootstrap-done"
        self.stored = self.data / ".infinito-admin-password"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_ADMIN": str(self.admin),
            "STUB_REFUSALS": str(self.refusals),
            "STUB_TASKS": str(self.tasks),
            "STUB_CREATED": "{}",
            "STUB_CREATION": json.dumps({"success": True}),
            "INFINITO_CACHE_MAX_IDLE_DAYS": "30",
            "INFINITO_CACHE_PACKAGE_ADMIN_PASSWORD": PASSWORD,
            "INFINITO_CACHE_PACKAGE_BLOBSTORE_MAX": "40g",
            "INFINITO_CACHE_PACKAGE_CONTAINER": "probe-nexus",
            "INFINITO_CACHE_PACKAGE_EXEC_MODE": "local",
            "INFINITO_CACHE_PACKAGE_MAX_AGE_MIN": "8640",
            "INFINITO_CACHE_PACKAGE_METADATA_MAX_AGE_MIN": "60",
            "INFINITO_CACHE_PACKAGE_PORT": "8081",
            "INFINITO_CACHE_PACKAGE_REST_HOST": "127.0.0.1",
            "INFINITO_CACHE_UPSTREAMS": UPSTREAMS,
        }

    def bootstrap(
        self, status: dict[str, int], **env: str
    ) -> subprocess.CompletedProcess:
        """
        Args:
            status: ``<METHOD> <route>`` to the HTTP status Nexus answers it with.
            env: environment variables that differ from the defaults.
        """
        return subprocess.run(
            ["bash", str(self.script)],
            env={**self.env, "STUB_STATUS": json.dumps(status), **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def requests(self) -> list[dict]:
        if not self.log.exists():
            return []
        text = self.log.read_text()  # nocheck: cache-read tempdir
        return [json.loads(line) for line in text.splitlines()]

    def calls(self) -> list[str]:
        return [request["call"] for request in self.requests()]

    def bodies(self, call: str) -> list[dict]:
        return [r["body"] for r in self.requests() if r["call"] == call]

    def assert_provisioned(self, done: subprocess.CompletedProcess) -> None:
        """
        Args:
            done: a finished bootstrap; it must have succeeded and Nexus must
                have accepted every repository request that was not a retry.
        """
        self.assertEqual(done.returncode, 0, done.stderr)
        accepted = [
            request["body"]["name"]
            for request in self.requests()
            if "/v1/repositories/" in request["call"] and request["status"] < 400
        ]
        self.assertEqual(
            sorted(accepted), ["apt-debian", "pypi-proxy", "raw-githubusercontent"]
        )


class TestBootstrapCleanup(NexusCase):
    def setUp(self) -> None:
        super().setUp()
        self.tasks.write_text(json.dumps(CLEANUP_TASK))

    def refused(
        self, message: str, created: dict[str, str]
    ) -> subprocess.CompletedProcess:
        """
        Args:
            message: why Nexus refuses the compaction task.
            created: the tasks Nexus lists after the refusal, by their type.
        """
        return self.bootstrap(
            {},
            STUB_CREATION=json.dumps({"message": message, "success": False}),
            STUB_CREATED=json.dumps(created),
        )

    def test_a_cleanup_policy_on_last_download_covers_the_idle_window(self) -> None:
        done = self.bootstrap({})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.bodies(CREATE_POLICY),
            [{"name": POLICY, "format": "*", "criteriaLastDownloaded": 30}],
        )

    def test_the_idle_window_follows_the_environment(self) -> None:
        self.bootstrap({}, INFINITO_CACHE_MAX_IDLE_DAYS="7")
        (policy,) = self.bodies(CREATE_POLICY)
        self.assertEqual(policy["criteriaLastDownloaded"], 7)

    def test_the_bootstrap_refuses_to_run_without_an_idle_window(self) -> None:
        done = self.bootstrap({}, INFINITO_CACHE_MAX_IDLE_DAYS="")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.requests(), [])

    def test_every_proxy_repository_is_attached_to_the_policy(self) -> None:
        self.bootstrap({})
        calls = self.calls()
        repos = [r for r in self.requests() if "/v1/repositories/" in r["call"]]
        self.assertEqual(
            sorted(r["body"]["name"] for r in repos),
            ["apt-debian", "pypi-proxy", "raw-githubusercontent"],
        )
        for repo in repos:
            self.assertEqual(repo["body"]["cleanup"], {"policyNames": [POLICY]})
        self.assertLess(calls.index(CREATE_POLICY), calls.index(repos[0]["call"]))

    def test_cleanup_and_compaction_are_scheduled_daily(self) -> None:
        done = self.bootstrap({})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(LIST_CLEANUP, self.calls())
        (body,) = self.bodies(CREATE_TASK)
        self.assertEqual((body["action"], body["method"]), ("coreui_Task", "create"))
        task = body["data"][0]
        self.assertEqual(task["typeId"], COMPACT)
        self.assertEqual(task["properties"]["blobstoreName"], "default")
        self.assertTrue(task["enabled"])
        self.assertEqual(task["schedule"], "advanced")
        self.assertRegex(task["cronExpression"], DAILY)

    def test_the_compaction_request_passes_the_csrf_check(self) -> None:
        self.bootstrap({})
        (headers,) = (r["headers"] for r in self.requests() if r["call"] == CREATE_TASK)
        tokens = [h.split(":", 1)[1].strip() for h in headers if h.startswith("NX-")]
        cookies = [h.split("=", 1)[1] for h in headers if h.startswith("Cookie:")]
        self.assertEqual(len(tokens), 1)
        self.assertEqual(cookies, tokens)

    def test_the_bootstrap_uses_no_route_the_pinned_nexus_lacks(self) -> None:
        self.bootstrap({})
        self.assertIn(CREATE_TASK, self.calls())
        self.assertEqual(self.bodies("POST /rest/v1/tasks"), [])
        self.assertEqual(
            [call for call in self.calls() if "/v1/cleanup-policies" in call], []
        )

    def test_scheduled_tasks_are_not_created_twice(self) -> None:
        self.tasks.write_text(json.dumps(CLEANUP_TASK | COMPACT_TASK))
        done = self.bootstrap({})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLessEqual({LIST_CLEANUP, LIST_COMPACT}, set(self.calls()))
        self.assertNotIn(CREATE_TASK, self.calls())

    def test_a_nexus_without_its_cleanup_task_fails_the_bootstrap(self) -> None:
        self.tasks.write_text("{}")
        self.assertNotEqual(self.bootstrap({}).returncode, 0)
        self.assertIn(LIST_CLEANUP, self.calls())
        self.assertNotIn(CREATE_TASK, self.calls())

    def test_a_refused_compaction_task_fails_the_bootstrap(self) -> None:
        self.assertNotEqual(self.refused("", {}).returncode, 0)
        self.assertEqual(self.calls().count(CREATE_TASK), 1)

    def test_the_task_a_concurrent_bootstrap_created_counts_once_nexus_lists_it(
        self,
    ) -> None:
        done = self.refused(DUPLICATE, COMPACT_TASK)
        self.assertEqual(done.returncode, 0, done.stderr)
        (body,) = self.bodies(CREATE_TASK)
        self.assertEqual(body["data"][0]["name"], COMPACT_NAME)
        self.assertEqual(self.calls().count(LIST_COMPACT), 2)

    def test_a_duplicate_refusal_fails_while_nexus_lists_no_such_task(self) -> None:
        self.assertNotEqual(self.refused(DUPLICATE, {}).returncode, 0)
        self.assertEqual(self.calls().count(CREATE_TASK), 1)

    def test_another_refusal_fails_even_once_nexus_lists_the_task(self) -> None:
        done = self.refused("Invalid cron expression", COMPACT_TASK)
        self.assertNotEqual(done.returncode, 0)

    def test_a_compaction_task_of_another_name_does_not_count(self) -> None:
        other = {COMPACT: "operator compact default"}
        self.tasks.write_text(json.dumps(CLEANUP_TASK | other))
        done = self.bootstrap({})
        self.assertEqual(done.returncode, 0, done.stderr)
        (body,) = self.bodies(CREATE_TASK)
        self.assertEqual(body["data"][0]["name"], COMPACT_NAME)

    def test_an_unanswered_task_listing_fails_before_any_creation(self) -> None:
        done = self.bootstrap({LIST_COMPACT: 500})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(LIST_COMPACT, self.calls())
        self.assertNotIn(CREATE_TASK, self.calls())


class TestAptProxies(NexusCase):
    def test_an_apt_proxy_serves_every_suite_of_its_archive(self) -> None:
        self.bootstrap({})
        self.assertEqual(
            [
                body["apt"]
                for body in self.bodies("POST /rest/v1/repositories/apt/proxy")
            ],
            [
                {
                    "distribution": "bookworm",
                    "flat": False,
                    "enforceDistribution": False,
                }
            ],
        )


class TestAdminPassword(NexusCase):
    def test_the_first_run_replaces_the_default_password_with_any_configured_one(
        self,
    ) -> None:
        self.assert_provisioned(self.bootstrap({}))
        self.assertEqual(
            self.admin.read_text(),  # nocheck: cache-read tempdir
            PASSWORD,
        )

    def test_a_later_run_signs_in_with_the_password_the_first_one_stored(
        self,
    ) -> None:
        self.bootstrap({})
        self.log.unlink()
        done = self.bootstrap({}, INFINITO_CACHE_PACKAGE_ADMIN_PASSWORD="another one")
        self.assert_provisioned(done)
        self.assertNotIn(CHANGE_PASSWORD, self.calls())

    def test_a_bootstrapped_nexus_without_a_stored_password_uses_the_configured_one(
        self,
    ) -> None:
        self.bootstrap({})
        self.stored.unlink()
        self.log.unlink()
        self.assert_provisioned(self.bootstrap({}))

    def test_a_run_that_broke_off_after_the_change_is_completed_by_the_next(
        self,
    ) -> None:
        self.admin.write_text(PASSWORD)
        self.assert_provisioned(self.bootstrap({}))
        self.assertTrue(self.done.exists())

    def test_a_nexus_with_an_unknown_password_is_not_marked_as_bootstrapped(
        self,
    ) -> None:
        self.admin.write_text("set by hand")
        done = self.bootstrap({})
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(list(self.data.iterdir()), [])


class TestConvergence(NexusCase):
    def test_an_existing_repository_gets_the_declared_settings(self) -> None:
        self.assert_provisioned(self.bootstrap({CREATE_PYPI: 400}))
        bodies = {request["call"]: request["body"] for request in self.requests()}
        self.assertEqual(bodies.get(PUT_PYPI), bodies[CREATE_PYPI])

    def test_a_changed_idle_window_reaches_the_existing_policy(self) -> None:
        done = self.bootstrap({CREATE_POLICY: 400}, INFINITO_CACHE_MAX_IDLE_DAYS="7")
        self.assertEqual(done.returncode, 0, done.stderr)
        updates = [
            request["body"]["criteriaLastDownloaded"]
            for request in self.requests()
            if request["call"].startswith("PUT") and POLICY in request["call"]
        ]
        self.assertEqual(updates, [7])

    def test_a_repository_nexus_refuses_fails_the_bootstrap(self) -> None:
        for status in ({CREATE_PYPI: 500}, {CREATE_PYPI: 400, PUT_PYPI: 500}):
            with self.subTest(status=status):
                done = self.bootstrap(status)
                self.assertNotEqual(
                    done.returncode, 0, "the cache lacks a repository it announces"
                )
                self.assertIn("pypi-proxy", done.stderr)

    def test_each_upstream_record_becomes_the_proxy_it_describes(self) -> None:
        self.bootstrap(
            {},
            INFINITO_CACHE_UPSTREAMS="pypi-proxy|pypi|https://pypi.org/|||,"  # nocheck: url  upstream list fixture
            "yum-epel|yum|https://epel.example/||3|,"  # nocheck: url  fixture
            "raw-models|raw|https://models.example/|||-1",  # nocheck: url  fixture
        )
        proxies = {
            request["body"]["name"]: (
                request["body"]["proxy"]["remoteUrl"],
                request["body"]["proxy"]["contentMaxAge"],
                request["body"]["storage"]["strictContentTypeValidation"],
                request["body"].get("yum"),
            )
            for request in self.requests()
            if "/v1/repositories/" in request["call"]
        }
        self.assertEqual(
            proxies,
            {
                "pypi-proxy": ("https://pypi.org/", 8640, True, None),
                "yum-epel": ("https://epel.example/", 8640, True, {"repodataDepth": 3}),
                "raw-models": ("https://models.example/", -1, False, None),
            },
        )


class TestReachingNexus(NexusCase):
    def test_on_the_host_every_request_is_made_inside_the_nexus_container(
        self,
    ) -> None:
        done = self.bootstrap({}, INFINITO_CACHE_PACKAGE_EXEC_MODE="docker")
        self.assert_provisioned(done)
        self.assertEqual(
            {request["container"] for request in self.requests()}, {"probe-nexus"}
        )

    def test_an_unknown_mode_sends_nothing(self) -> None:
        done = self.bootstrap({}, INFINITO_CACHE_PACKAGE_EXEC_MODE="podman")
        self.assertNotEqual(done.returncode, 0, "a mode nobody defined passed")
        self.assertEqual(self.requests(), [])

    def test_a_nexus_that_boots_slowly_is_waited_for(self) -> None:
        self.refusals.write_text("5")
        self.assert_provisioned(self.bootstrap({}))


if __name__ == "__main__":
    unittest.main()
