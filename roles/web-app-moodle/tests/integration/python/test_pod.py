# covers: roles/web-app-moodle/** roles/sys-svc-compose/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-moodle/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.integration.infrastructure.kubernetes import _render, _translate
from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str
from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.policy import close_ports
from utils.kubernetes.render import render

ROLE = "web-app-moodle"
FIXTURES = Path(__file__).parent / "fixtures"
ENTRYPOINT = PROJECT_ROOT / "roles" / ROLE / "files/build/moodle/entrypoint.sh"
CONSUMERS = "web-app-openwebui"
OWNERSHIP = "03_ownership.yml"
PLUGINS = ("04_oidc.yml", "utils/objectfs.yml", "utils/mcp/plugin.yml")


def deployed(*services: str) -> list[dict[str, Any]]:
    """
    Args:
        services: the services the role runs, no two of them on one volume.

    Returns:
        The manifests of its deploy.
    """
    _, _, given = _render.render((ROLE, 0))
    model = load_yaml_str(given["text"])
    model["services"] = {name: model["services"][name] for name in services}
    for service in model["services"].values():
        waits = service.get("depends_on") or {}
        service["depends_on"] = {
            name: waits[name] for name in waits if name in services
        }
    close_ports(ROLE, model)
    context = _translate._context(ROLE, model, given["services"], given["rights"])
    return render(model, context).manifests()


class AppStartCase(StartCase):
    role = ROLE
    env = "templates/env.j2"
    tools = FIXTURES
    command = (str(FIXTURES / "start.sh"), "bash", str(ENTRYPOINT), "php-fpm")

    @unprivileged
    def test_the_entrypoint_of_the_image_starts_php(self) -> None:
        _, done = self.start()
        self.assertEqual("PHP runs\n", done.stdout, done.stderr)


class TestAppRights(AppStartCase, unittest.TestCase):
    service = "moodle"


class TestCronRights(AppStartCase, unittest.TestCase):
    service = "cron"


class TestNginxRights(StartCase, unittest.TestCase):
    role = ROLE
    service = "nginx"
    command = (str(FIXTURES / "nginx"),)

    @unprivileged
    def test_the_pod_starts_nginx_with_the_folders_it_writes(self) -> None:
        _, done = self.start()
        self.assertEqual("nginx serves\n", done.stdout, done.stderr)


class TestDeploy(unittest.TestCase):
    def test_other_roles_reach_nginx_and_never_php(self) -> None:
        reached = set()
        for item in deployed("moodle", "nginx"):
            if item["kind"] != "NetworkPolicy" or CONSUMERS not in str(item):
                continue
            for rule in item["spec"]["podSelector"].get("matchExpressions", ()):
                self.assertEqual(SERVICE_LABEL, rule["key"])
                reached |= set(rule["values"])
        self.assertEqual({"nginx"}, reached)

    def test_the_cron_jobs_run_with_the_settings_of_the_app(self) -> None:
        app, cron = (
            {
                key: item["data"]
                for item in deployed(service, "nginx")
                if item["kind"] == "Secret"
                for key in [item["metadata"]["name"].partition("-env-")[1]]
                if key
            }
            for service in ("moodle", "cron")
        )
        self.assertTrue(app)
        self.assertEqual(app, cron)


class TestTasksInThePod(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        code, data = Path(scratch.name, "html"), Path(scratch.name, "data")
        data.mkdir()
        self.pod = PodTasks(
            self,
            (ROLE, 0),
            "www-data:33",
            {
                "MOODLE_CODE_DIR": str(code),
                "MOODLE_DATA_DIR": str(data),
                "MOODLE_OBJSTORE_LOCAL_CID": f"{ROLE}/moodle",
                "MOODLE_MCP_LOCAL_CID": f"{ROLE}/moodle",
            },
        )
        for name in ("OIDC", "OBJECTFS", "MCP"):
            Path(self.pod.render(f"{{{{ MOODLE_{name}_PLUGIN_DIR }}}}")).mkdir(
                parents=True
            )
        (self.pod.root / "php").symlink_to("/bin/true")

    def test_the_tasks_ask_the_pod_for_no_other_user(self) -> None:
        kept = {OWNERSHIP} & set(self.pod.includes("01_manager_ops.yml"))
        for file in (*kept, *PLUGINS):
            self.pod.succeed(file)


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 0)
    file = "07_rbac.yml"
    user = "www-data:33"


if __name__ == "__main__":
    unittest.main()
