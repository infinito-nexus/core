# covers: roles/web-app-gitlab/meta/** roles/web-app-gitlab/templates/** roles/web-app-gitlab/vars/main.yml utils/kubernetes/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/_translate.py tests/integration/infrastructure/kubernetes/_unpublished.py
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._unpublished import unpublished
from utils.modes import COMPOSE
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-gitlab"
PUBLISHES = "shell"
FRONTS = {"opens-workhorse", "opens-gitlabmcp"}
RAILS = ("webservice", "sidekiq")
COPIED_FROM = "/var/opt/gitlab/config/templates/"
READ_FROM = {
    f"/srv/gitlab/config/{name}.yml"
    for name in (
        "cable",
        "database",
        "gitlab",
        "resque",
        "secrets",
        "sidekiq_queues",
    )
}


def _pods(manifests: list[dict]) -> dict[str, dict]:
    """
    Args:
        manifests: the manifests of a role.

    Returns:
        The container of each Deployment, by the name of its service.
    """
    return {
        item["metadata"]["name"]: item["spec"]["template"]["spec"]["containers"][0]
        for item in manifests
        if item["kind"] == "Deployment"
    }


def _mounts(container: dict) -> set[str]:
    """
    Args:
        container: a container of a pod.

    Returns:
        The paths it mounts.
    """
    return {mount["mountPath"] for mount in container["volumeMounts"]}


def _opened_to_other_roles(manifests: list[dict]) -> set[str]:
    """
    Args:
        manifests: the manifests of a role.

    Returns:
        The network policies that name a namespace.
    """
    return {
        item["metadata"]["name"]
        for item in manifests
        if item["kind"] == "NetworkPolicy"
        for rule in item["spec"].get("ingress", ())
        for source in rule.get("from", ())
        if source.get("namespaceSelector")
    }


class TestThePodsWithoutThePublicPort(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.compose = templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, COMPOSE)
        cls.variants = {
            variant: unpublished((ROLE, variant), PUBLISHES) for variant in range(3)
        }

    def test_the_public_port_is_the_only_reason_to_refuse_the_role(self) -> None:
        for variant, (_, refused) in self.variants.items():
            with self.subTest(variant=variant):
                self.assertEqual("", refused)

    def test_other_roles_reach_the_front_and_the_adapter_alone(self) -> None:
        for variant, (manifests, _) in self.variants.items():
            with self.subTest(variant=variant):
                self.assertEqual(FRONTS, _opened_to_other_roles(manifests))

    def test_the_settings_lie_where_rails_reads_them_after_a_look_at_compose(
        self,
    ) -> None:
        self.assertIn(COPIED_FROM, self.compose)
        for variant, (manifests, _) in self.variants.items():
            pods = _pods(manifests)
            for service in RAILS:
                with self.subTest(variant=variant, service=service):
                    mounts = _mounts(pods[service])
                    self.assertEqual(READ_FROM, READ_FROM & mounts)
                    self.assertEqual(
                        [], [path for path in mounts if path.startswith(COPIED_FROM)]
                    )

    def test_a_restarted_shell_finds_its_settings_without_a_copy(self) -> None:
        for variant, (manifests, _) in self.variants.items():
            with self.subTest(variant=variant):
                mounts = _mounts(_pods(manifests)[PUBLISHES])
                self.assertIn("/srv/gitlab-shell/config.yml", mounts)
                self.assertNotIn("/srv/gitlab-config/config.yml", mounts)


if __name__ == "__main__":
    unittest.main()
