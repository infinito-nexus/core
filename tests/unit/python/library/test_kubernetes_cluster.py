# covers: library/kubernetes_cluster.py utils/kubernetes/cluster.py
from __future__ import annotations

import json
import unittest
from typing import Any

from tests.utils.kubernetes_modules import load_module
from utils.kubernetes.cluster import DEFAULT_CLASS, ENFORCE_LABEL
from utils.kubernetes.model import namespace_labels

_MOD = load_module("kubernetes_cluster")

CHECK, APP = "infinito-check", "svc-ai-tika"


class Customer:
    """A customer's cluster that answers the kubectl calls of the check.

    Args:
        version: the version the API reports.
        classes: whether each StorageClass is the default one, by its name.
        runtimes: the names of its RuntimeClasses, None where the account may
            not read them.
        level: the level of Pod Security each namespace carries.
        unlabelled: the labels the namespaces of the apps do not carry.
        exists: whether the namespaces exist.
        without: rights the deploy account lacks, as ``(resource, verb)``.
        admin: whether the deploy account may do everything.
    """

    def __init__(self, **changes: Any) -> None:
        self.version = "v1.37.4"
        self.classes = {"fast": True}
        self.runtimes: tuple[str, ...] | None = ()
        self.level = "restricted"
        self.unlabelled: set[str] = set()
        self.exists = True
        self.without: set[tuple[str, str]] = set()
        self.admin = False
        self.__dict__.update(changes)

    def __call__(self, arguments: list[str], data: str | None = None) -> str:
        found = getattr(self, arguments[0])(arguments[1:], data)
        return found if isinstance(found, str) else json.dumps(found)

    def _rules(self, namespace: str) -> list[dict[str, Any]]:
        if self.admin:
            return [{"apiGroups": ["*"], "resources": ["*"], "verbs": ["*"]}]
        rights = _MOD.CHECK_RIGHTS if namespace == CHECK else _MOD.RIGHTS
        if namespace not in (CHECK, APP) or not self.exists:
            rights = {classes: rights[classes] for classes in _MOD.WHOLE_CLUSTER}
        return [
            {
                "apiGroups": [group],
                "resources": [resource],
                "verbs": [
                    verb for verb in verbs if (resource, verb) not in self.without
                ],
            }
            for (group, resource), verbs in rights.items()
        ]

    def version_(self) -> dict[str, Any]:
        return {"serverVersion": {"gitVersion": self.version}}

    def create(self, arguments: list[str], data: str) -> Any:
        item = json.loads(data)
        assert item["kind"] == "SelfSubjectRulesReview"
        if not self.admin and "--validate=false" not in arguments:
            raise _MOD.ClusterError(
                "failed to check CRD: customresourcedefinitions is forbidden"
            )
        rules = self._rules(item["spec"]["namespace"])
        return {"status": {"resourceRules": rules, "incomplete": False}}

    def get(self, arguments: list[str], _data: None) -> Any:
        kind = arguments[0]
        if kind == "namespace" and not self.exists:
            return ""
        if kind == "namespace":
            labels = {
                **namespace_labels(arguments[1], self.level),
                **dict.fromkeys(self.unlabelled),
            }
            carried = {label: value for label, value in labels.items() if value}
            return {"metadata": {"name": arguments[1], "labels": carried}}
        if kind == "runtimeclass":
            if self.runtimes is None:
                raise _MOD.ClusterError("runtimeclasses.node.k8s.io is forbidden")
            return arguments[1] if arguments[1] in self.runtimes else ""
        assert kind == "storageclass"
        return {
            "items": [
                {
                    "metadata": {
                        "name": name,
                        "annotations": {DEFAULT_CLASS: str(default).lower()},
                    }
                }
                for name, default in self.classes.items()
            ]
        }


def _checked(cluster: Customer, **changes: Any) -> dict[str, Any]:
    params = {
        "namespaces": {APP: namespace_labels(APP)},
        "check_namespace": CHECK,
        "minimum_version": "1.35",
        "storage_classes": {"replicated": "fast"},
        "runtimes": {},
        "push_error": "",
        "pids_limit": 4096,
        **changes,
    }

    def run(arguments: list[str], data: str | None = None) -> str:
        if arguments[0] == "version":
            return json.dumps(cluster.version_())
        return cluster(arguments, data)

    return _MOD.check(run, params)


class TestCheck(unittest.TestCase):
    def _lacks(self, cluster: Customer, *parts: str, **changes: Any) -> None:
        found = _checked(cluster, **changes)
        self.assertEqual(1, len(found["missing"]), found["missing"])
        for part in parts:
            self.assertIn(part, found["missing"][0])
        self.assertTrue(found["usable"])

    def test_a_cluster_with_everything_lacks_nothing(self) -> None:
        found = _checked(Customer())
        self.assertEqual([], found["missing"])
        self.assertTrue(found["usable"])
        (note,) = found["notes"]
        self.assertIn("cannot confirm the limit of processes", note)
        self.assertIn("4096", note)

    def test_an_old_version_is_named(self) -> None:
        self._lacks(Customer(version="v1.34.9+k3s1"), "v1.34.9+k3s1", "1.35")

    def test_a_missing_storage_class_is_named_with_those_that_exist(self) -> None:
        self._lacks(
            Customer(classes={"slow": True}),
            "KUBERNETES_STORAGE_CLASSES",
            "'fast'",
            "slow",
        )

    def test_a_missing_default_class_is_named(self) -> None:
        self._lacks(
            Customer(classes={"fast": False}),
            "KUBERNETES_STORAGE_CLASSES",
            "no default class",
            storage_classes={"replicated": ""},
        )

    def test_a_missing_sandbox_is_named_with_the_apps_that_need_it(self) -> None:
        wanted = {"sandbox": ["web-app-y", "web-app-x"]}
        for runtimes, part in (((), "no RuntimeClass 'sandbox'"), (None, "forbidden")):
            with self.subTest(runtimes=runtimes):
                cluster = Customer(runtimes=runtimes)
                self._lacks(cluster, "runtime: ", part, runtimes=wanted)
        self._lacks(Customer(), "web-app-x, web-app-y may only", runtimes=wanted)
        found = _checked(Customer(runtimes=("sandbox",)), runtimes=wanted)
        self.assertEqual([], found["missing"])

    def test_a_registry_that_takes_no_push_is_named(self) -> None:
        self._lacks(
            Customer(),
            "takes no push",
            "registry_push",
            "connection refused",
            push_error="connection refused",
        )

    def test_a_wrong_level_is_named_per_namespace(self) -> None:
        missing = _checked(Customer(level="privileged"))["missing"]
        self.assertEqual(2, len(missing), missing)
        files = ("rights.yaml", "namespaces.yaml")
        for name, file, line in zip((CHECK, APP), files, missing, strict=True):
            self.assertIn(name, line)
            self.assertIn(f"{ENFORCE_LABEL}=restricted (it has privileged)", line)
            self.assertTrue(line.endswith(f"; apply {file} again"), line)

    def test_every_label_the_deploy_needs_is_named(self) -> None:
        for label, value in namespace_labels(APP).items():
            if label == ENFORCE_LABEL:
                continue
            with self.subTest(label=label):
                self._lacks(
                    Customer(unlabelled={label}), APP, f"{label}={value} (it has none)"
                )

    def test_missing_namespaces_are_named_and_nothing_is_tried(self) -> None:
        found = _checked(Customer(exists=False))
        for name, file, line in zip(
            (CHECK, APP),
            ("rights.yaml", "namespaces.yaml"),
            found["missing"][:2],
            strict=True,
        ):
            self.assertIn(f"{name!r} does not exist", line)
            self.assertIn(f"apply {file}", line)
        self.assertFalse(found["usable"])

    def test_a_namespace_that_went_away_is_named(self) -> None:
        missing = _checked(Customer(admin=True, exists=False))["missing"]
        self.assertIn(f"{CHECK!r} does not exist; apply rights.yaml", missing[0])
        self.assertIn(f"{APP!r} does not exist; apply namespaces.yaml", missing[1])

    def test_a_missing_right_is_named_and_nothing_is_tried(self) -> None:
        found = _checked(Customer(without={("secrets", "patch")}))
        for name, line in zip((CHECK, APP), found["missing"][:2], strict=True):
            self.assertIn(f"{name!r} the deploy account may not patch secrets", line)
            self.assertTrue(line.endswith("; apply rights.yaml again"), line)
        self.assertIn("not tried", found["missing"][2])
        self.assertFalse(found["usable"])

    def test_everything_that_is_missing_stands_in_one_list(self) -> None:
        cluster = Customer(version="v1.30.1", classes={}, level="privileged")
        self.assertEqual(
            ["version", "labels", "labels", "storage", "registry"],
            [
                line.partition(":")[0]
                for line in _checked(cluster, push_error="refused")["missing"]
            ],
        )

    def test_an_account_with_too_many_rights_is_named(self) -> None:
        notes = _checked(Customer(admin=True))["notes"]
        self.assertTrue(any("nodes/proxy" in note for note in notes))
        self.assertTrue(any("get secrets in kube-system" in note for note in notes))


class TestAccount(unittest.TestCase):
    def test_a_right_the_cluster_does_not_list_is_asked_for(self) -> None:
        def run(_arguments: list[str], data: str) -> str:
            item = json.loads(data)
            if item["kind"] == "SelfSubjectRulesReview":
                return json.dumps({"status": {"resourceRules": [], "incomplete": True}})
            verb = item["spec"]["resourceAttributes"]["verb"]
            return json.dumps({"status": {"allowed": verb == "get"}})

        held = _MOD.Account(run).held(APP, {("", "secrets"): ("get", "patch")})
        self.assertEqual(["patch secrets"], _MOD.lacks(held))

    def test_a_right_on_one_object_counts_for_this_object_only(self) -> None:
        rule = {
            "apiGroups": [""],
            "resources": ["namespaces"],
            "verbs": ["get"],
            "resourceNames": [APP],
        }
        self.assertTrue(_MOD.covers(rule, "", "namespaces", "get", APP))
        self.assertFalse(_MOD.covers(rule, "", "namespaces", "get", CHECK))


if __name__ == "__main__":
    unittest.main()
