# covers: roles/svc-k8s-api/filter_plugins/kubernetes_roles.py roles/svc-k8s-api/files/rights.yaml roles/svc-k8s-api/templates/namespaces.yaml.j2 roles/svc-k8s-api/vars/main.yml
from __future__ import annotations

import importlib.util
import unittest
from typing import Any

import jinja2

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_all_str
from utils.kubernetes.model import Context
from utils.kubernetes.render import render
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-k8s-api"
_SPEC = importlib.util.spec_from_file_location(
    "svc_k8s_api_namespace_filters",
    str(ROLE / "filter_plugins" / "kubernetes_roles.py"),
)
_FILTERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_FILTERS)
APP = "web-app-x"
RIGHTS = load_yaml(str(ROLE / "files" / "rights.yaml"))["items"]
VARS = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
SERVICE = {
    "image": "app:1",
    "user": "1000:1000",
    "cpus": 1,
    "mem_limit": "1g",
    "mem_reservation": "512m",
}


def _value(name: str) -> Any:
    """
    Args:
        name: a variable of the role that is read out of its rights file.

    Returns:
        Its value.
    """
    expression = VARS[name].removeprefix("{{").removesuffix("}}")
    compiled = jinja2.Environment(autoescape=True).compile_expression(expression)
    return compiled(K8S_API_RIGHTS=RIGHTS)


class TestNamespaces(unittest.TestCase):
    def setUp(self) -> None:
        environment = jinja2.Environment(
            autoescape=True, trim_blocks=True, undefined=jinja2.StrictUndefined
        )
        environment.filters.update(_FILTERS.FilterModule().filters())
        template = read_text(str(ROLE / "templates" / "namespaces.yaml.j2"))
        rendered = environment.from_string(template).render(
            K8S_API_NAMESPACES=[APP, "svc-ai-tika"],
            K8S_API_ACCOUNT=_value("K8S_API_ACCOUNT"),
        )
        self.items = [item for item in load_yaml_all_str(rendered) if item]

    def test_a_namespace_carries_every_label_the_deploy_asks_for(self) -> None:
        asked = render(
            {"services": {"app": SERVICE}},
            Context(
                role=APP,
                volumes={},
                written=lambda _path: None,
                pids_limit=4096,
                node_loss_seconds=60,
                entry="svc-prx-openresty",
                closed_ranges=(),
                dns_rule={},
            ),
        ).base[0]
        (given,) = [
            item
            for item in self.items
            if item["kind"] == "Namespace" and item["metadata"]["name"] == APP
        ]
        self.assertEqual(asked["metadata"]["labels"], given["metadata"]["labels"])

    def test_each_namespace_binds_the_account_of_the_rights_file(self) -> None:
        given = {(item["kind"], item["metadata"]["name"]) for item in RIGHTS}
        (account,) = [
            item["metadata"] for item in RIGHTS if item["kind"] == "ServiceAccount"
        ]
        bindings = [item for item in self.items if item["kind"] == "RoleBinding"]
        self.assertEqual(2, len(bindings))
        for binding in bindings:
            self.assertIn(("ClusterRole", binding["roleRef"]["name"]), given)
            (subject,) = binding["subjects"]
            self.assertEqual(
                (account["name"], account["namespace"]),
                (subject["name"], subject["namespace"]),
            )

    def test_the_check_runs_where_the_rights_file_lets_it_create_a_pod(self) -> None:
        (role,) = [item for item in RIGHTS if item["kind"] == "Role"]
        self.assertEqual("create", *role["rules"][0]["verbs"])
        self.assertEqual(
            role["metadata"]["namespace"], _value("K8S_API_CHECK_NAMESPACE")
        )


if __name__ == "__main__":
    unittest.main()
