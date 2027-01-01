# covers: roles/svc-k8s-api/filter_plugins/kubernetes_roles.py
from __future__ import annotations

import importlib.util
import unittest

from utils import PROJECT_ROOT
from utils.kubernetes.model import namespace_labels

_SPEC = importlib.util.spec_from_file_location(
    "svc_k8s_api_kubernetes_roles",
    str(PROJECT_ROOT / "roles/svc-k8s-api/filter_plugins/kubernetes_roles.py"),
)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)


class TestKubernetesRoles(unittest.TestCase):
    def test_only_a_role_with_containers_that_is_enabled_gets_a_namespace(self) -> None:
        names = ["svc-k8s-api", "svc-ai-tika", "web-app-bigbluebutton", "no-such-role"]
        self.assertEqual(["svc-ai-tika"], _MOD.customer_roles(names))

    def test_a_role_that_needs_the_own_cluster_gets_none_at_a_customer(self) -> None:
        names = ["svc-ai-tika", "svc-db-postgres"]
        self.assertEqual(["svc-ai-tika"], _MOD.customer_roles(names))

    def test_a_namespace_gets_the_labels_the_deploy_gives_it(self) -> None:
        found = _MOD.kubernetes_namespaces(["web-app-x", "svc-ai-tika"])
        self.assertEqual(["svc-ai-tika", "web-app-x"], list(found))
        self.assertEqual(namespace_labels("web-app-x"), found["web-app-x"])


if __name__ == "__main__":
    unittest.main()
