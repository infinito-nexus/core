# covers: roles/svc-k8s-api/files/rights.yaml library/kubernetes_cluster.py
from __future__ import annotations

import unittest
from typing import Any

from tests.utils.kubernetes_modules import load_module
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml

RIGHTS_FILE = PROJECT_ROOT / "roles" / "svc-k8s-api" / "files" / "rights.yaml"
WHOLE_CLUSTER = ("infinito-runtime-classes", "infinito-storage-classes")
_MOD = load_module("kubernetes_cluster")


def _granted(*items: dict[str, Any]) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for rule in (rule for item in items for rule in item["rules"]):
        for group in rule["apiGroups"]:
            for resource in rule["resources"]:
                found.setdefault((group, resource), set()).update(rule["verbs"])
    return found


class TestRights(unittest.TestCase):
    def setUp(self) -> None:
        self.items = {
            (item["kind"], item["metadata"]["name"]): item
            for item in load_yaml(str(RIGHTS_FILE))["items"]
        }

    def test_the_file_grants_what_the_check_asks_for_and_no_more(self) -> None:
        deploy = self.items["ClusterRole", "infinito-deploy"]
        classes = [self.items["ClusterRole", name] for name in WHOLE_CLUSTER]
        extra = self.items["Role", "infinito-check"]
        self.assertEqual(
            {key: set(verbs) for key, verbs in _MOD.RIGHTS.items()},
            _granted(deploy, *classes),
        )
        self.assertEqual(
            {key: set(verbs) for key, verbs in _MOD.CHECK_RIGHTS.items()},
            _granted(deploy, *classes, extra),
        )

    def test_only_the_names_of_classes_are_open_in_the_whole_cluster(self) -> None:
        bound = [
            item["roleRef"]["name"]
            for (kind, _name), item in self.items.items()
            if kind == "ClusterRoleBinding"
        ]
        self.assertEqual(sorted(WHOLE_CLUSTER), sorted(bound))
        rights = _granted(*(self.items["ClusterRole", name] for name in bound))
        self.assertEqual(set(_MOD.WHOLE_CLUSTER), set(rights))
        for resource, verbs in rights.items():
            with self.subTest(resource):
                self.assertLessEqual(verbs, {"get", "list"})

    def test_the_account_holds_no_right_in_its_own_namespace(self) -> None:
        (home,) = [
            item["metadata"]["namespace"]
            for (kind, _name), item in self.items.items()
            if kind == "ServiceAccount"
        ]
        bound = {
            item["metadata"]["namespace"]
            for (kind, _name), item in self.items.items()
            if kind == "RoleBinding"
        }
        self.assertEqual({"infinito-check"}, bound)
        self.assertNotIn(home, bound)

    def test_the_account_cannot_change_a_namespace(self) -> None:
        rights = _granted(self.items["ClusterRole", "infinito-deploy"])
        self.assertEqual({"get"}, rights["", "namespaces"])


if __name__ == "__main__":
    unittest.main()
