# covers: roles/web-app-hermes/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _render
from tests.integration.infrastructure.kubernetes._translate import SANDBOX, translate
from utils.cache.yaml import load_yaml_all_str, load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-hermes"
SUPERVISOR_HOOKS = "/etc/cont-init.d/"


def _service(mode: str) -> dict:
    text = _render.templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode)
    return load_yaml_str(text)["services"]["hermes"]


def _mounted(service: dict) -> set[str]:
    """
    Args:
        service: hermes in a rendered compose document.

    Returns:
        Every path at which something of the deploy is mounted.
    """
    mounts = [*service.get("volumes", []), *service.get("configs", [])]
    return {
        item["target"] if isinstance(item, dict) else item.split(":")[1]
        for item in mounts
    }


class TestStartModes(unittest.TestCase):
    def test_the_pod_starts_in_the_sandbox_without_root(self) -> None:
        _job, text, refused = translate((ROLE, 0))
        self.assertEqual("", refused)
        pod = next(
            item["spec"]["template"]["spec"]
            for item in load_yaml_all_str(text)
            if item["kind"] == "Deployment" and item["metadata"]["name"] == "hermes"
        )
        (agent,) = pod["containers"]
        mounted = [mount["mountPath"] for mount in agent["volumeMounts"]]
        self.assertIn(agent["command"][0], mounted)
        user = {**pod["securityContext"], **agent["securityContext"]}["runAsUser"]
        self.assertGreater(user, 0)
        self.assertEqual(SANDBOX, pod["runtimeClassName"])
        self.assertIs(pod["shareProcessNamespace"], True)

    def test_a_pod_starts_what_the_deploy_mounts_and_no_supervisor(self) -> None:
        service = _service(KUBERNETES)
        self.assertIn(service["entrypoint"][0], _mounted(service))
        self.assertIs(service["init"], True)
        self.assertFalse(
            [path for path in _mounted(service) if path.startswith(SUPERVISOR_HOOKS)]
        )

    def test_compose_and_swarm_leave_the_start_to_the_image(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode):
                service = _service(mode)
                self.assertFalse({"entrypoint", "init"} & set(service))
                self.assertTrue(
                    [
                        path
                        for path in _mounted(service)
                        if path.startswith(SUPERVISOR_HOOKS)
                    ]
                )


if __name__ == "__main__":
    unittest.main()
