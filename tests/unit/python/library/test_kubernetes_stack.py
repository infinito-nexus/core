# covers: library/kubernetes_stack.py utils/kubernetes/cluster.py utils/kubernetes/stack.py utils/kubernetes/status.py
from __future__ import annotations

import json
import unittest
import unittest.mock as mock
from typing import Any

from utils.kubernetes import stack as module
from utils.kubernetes.cluster import RESTORE_MARK, ClusterError

LABELS = {"infinito.nexus/role": "web-app-x"}
UNCOUNTED = ("PersistentVolumeClaim", "Secret", "Service")


def _object(kind: str, name: str, **fields: Any) -> dict[str, Any]:
    return {"kind": kind, "metadata": {"name": name}, **fields}


def _template(name: str) -> dict[str, Any]:
    return {"metadata": {"labels": {"service": name}}}


def _deployment(name: str, image: str = "app:1") -> dict[str, Any]:
    spec = {"replicas": 1, "image": image, "template": _template(name)}
    return _object("Deployment", name, spec=spec)


def _job(name: str) -> dict[str, Any]:
    return _object("Job", name, spec={"template": _template(name)})


def _claim(size: str, storage_class: str = "fast") -> dict[str, Any]:
    spec = {
        "storageClassName": storage_class,
        "resources": {"requests": {"storage": size}},
    }
    return _object("PersistentVolumeClaim", "data", spec=spec)


def _pod(service: str, revision: str, minute: int) -> dict[str, Any]:
    return {
        "metadata": {
            "name": f"{service}-1",
            "labels": {"service": service, "pod-template-hash": revision},
            "creationTimestamp": f"2026-12-23T20:{minute:02}:00Z",
        }
    }


ASKED = {**LABELS, "pod-security.kubernetes.io/enforce": "baseline"}


class TestNamespace(unittest.TestCase):
    def _kept(self, carried: dict[str, str] | None) -> int:
        item = _object("Namespace", "web-app-x")
        item["metadata"]["labels"] = ASKED
        return len(module.without_namespace([item], carried))

    def test_a_namespace_that_is_as_it_should_be_is_left_alone(self) -> None:
        self.assertEqual(0, self._kept({**ASKED, "owner": "customer"}))

    def test_a_namespace_that_is_missing_or_differs_is_applied(self) -> None:
        self.assertEqual(1, self._kept(None))
        self.assertEqual(1, self._kept(LABELS))


class TestDefaultClass(unittest.TestCase):
    def _class(self, default: str, held: list[dict[str, Any]]) -> str:
        note = {"storageclass.kubernetes.io/is-default-class": default}
        plain = {"metadata": {"name": "slow"}}
        chosen = {"metadata": {"name": "fast", "annotations": note}}

        def run(call: list[str]) -> str:
            classes = call[1] == "storageclass"
            return json.dumps({"items": [plain, chosen] if classes else held})

        claim = _claim("2G", "")
        module.Stack(run, "web-app-x", LABELS, module.KINDS).without_settled([claim])
        return claim["spec"]["storageClassName"]

    def test_an_empty_class_becomes_the_default_one(self) -> None:
        self.assertEqual("fast", self._class("true", []))

    def test_a_volume_that_exists_keeps_its_class(self) -> None:
        self.assertEqual("slow", self._class("true", [_claim("2G", "slow")]))

    def test_a_cluster_without_a_default_class_is_refused(self) -> None:
        with self.assertRaisesRegex(ClusterError, "no default"):
            self._class("false", [])


class Cluster:
    """Answers the kubectl calls of the module and records them.

    Args:
        owned: whether the namespace carries the labels of the role; None when
            it does not exist.
        stuck: the reason a service does not start, by its name.
        failed: the Jobs that use up their attempts once they are created.
        growing: the storage classes whose volumes can grow.
        restoring: the Deployments that an unfinished restore holds.
    """

    def __init__(
        self,
        *,
        owned: bool | None = None,
        stuck: dict[str, str] | None = None,
        failed: tuple = (),
        growing: tuple = (),
        restoring: tuple = (),
    ) -> None:
        self.owned = owned
        self.stuck = stuck or {}
        self.failed = failed
        self.growing = growing
        self.restoring = restoring
        self.steps: list[list[str]] = []
        self.held: dict[tuple[str, str], dict[str, Any]] = {}

    def __call__(self, arguments: list[str], data: str | None = None) -> str:
        return getattr(self, arguments[0])(arguments[1:], data)

    def _put(self, item: dict[str, Any]) -> None:
        key = (item["kind"], item["metadata"]["name"])
        before = self.held.get(key)
        same = before is not None and before["asked"] == item
        generation = before["generation"] + (not same) if before else 1
        failed = before["failed"] if before else key[1] in self.failed
        self.held[key] = {
            "asked": item,
            "generation": generation,
            "failed": failed,
            "version": before["version"] + (not same) if before else 1,
        }
        if item["kind"] in module.WORKLOADS:
            for (kind, _name), entry in self.held.items():
                entry["version"] += kind == module.CLAIM

    def _column(self, key: tuple[str, str], path: str) -> str:
        """
        Args:
            key: the kind and the name of an object.
            path: one of the module's columns.

        Returns:
            What kubectl prints for it. A pod that starts binds the claims, so
            their version moves then.
        """
        entry = self.held[key]
        counted = {} if key[0] in UNCOUNTED else {"generation": entry["generation"]}
        found: Any = {
            **entry["asked"],
            "metadata": {
                "name": key[1],
                "resourceVersion": entry["version"],
                **counted,
            },
        }
        for part in path.strip(".").split("."):
            found = found.get(part) if isinstance(found, dict) else None
        return "<none>" if found is None else str(found)

    def apply(self, _arguments: list[str], data: str) -> str:
        items = json.loads(data)["items"]
        self.steps.append([item["metadata"]["name"] for item in items])
        for item in items:
            self._put(item)
        return ""

    def rollout(self, arguments: list[str], _data: None) -> str:
        for name in arguments[3:]:
            self.held[("Deployment", name.partition("/")[2])]["generation"] += 1
        return ""

    def delete(self, arguments: list[str], _data: None) -> str:
        names = [item for item in arguments if "/" in item]
        self.steps.append([f"-{name}" for name in names])
        for name in names:
            del self.held[self._key(name)]
        return ""

    def _key(self, name: str) -> tuple[str, str]:
        kind, _, short = name.partition("/")
        return next(k for k in self.held if (k[0].lower(), k[1]) == (kind, short))

    def _reported(self, key: tuple[str, str]) -> dict[str, Any]:
        entry, short = self.held[key], key[1]
        item = dict(entry["asked"])
        item["metadata"] = {"name": short, "generation": entry["generation"]}
        if key[0] == "Job":
            state = "Failed" if entry["failed"] else "Complete"
            item["status"] = {
                "conditions": [{"type": state, "status": "True", "message": "why"}]
            }
        elif key[0] == "Deployment":
            if short in self.restoring:
                item["metadata"]["annotations"] = {RESTORE_MARK: "1"}
            count = 0 if short in self.stuck else 1
            item["status"] = {
                "observedGeneration": entry["generation"],
                "replicas": 1,
                "updatedReplicas": 1,
                "availableReplicas": count,
            }
        return item

    def get(self, arguments: list[str], _data: None) -> str:
        if arguments[0] == "namespace":
            if self.owned is None:
                return ""
            labels = LABELS if self.owned else {}
            return json.dumps({"metadata": {"name": "web-app-x", "labels": labels}})
        if arguments[0] == "pod":
            pods = [
                {
                    "metadata": _pod(name, "a", 0)["metadata"],
                    "status": {
                        "containerStatuses": [
                            {"state": {"waiting": {"reason": reason, "message": "no"}}}
                        ]
                    },
                }
                for name, reason in self.stuck.items()
            ]
            return json.dumps({"items": pods})
        if arguments[0] == "storageclass":
            growing = arguments[1] in self.growing
            return json.dumps({"allowVolumeExpansion": True} if growing else {})
        if arguments[0] in ("deployment", "job", "persistentvolumeclaim", "service"):
            found = [
                self._reported(key)
                for key in self.held
                if key[0].lower() == arguments[0]
            ]
            return json.dumps({"items": found})
        if "," in arguments[0]:
            columns = arguments[-1].partition("=")[2].split(",")
            return "\n".join(
                " ".join(self._column(key, path.partition(":")[2]) for path in columns)
                for key in self.held
                if key[0].lower() in arguments[0].split(",")
            )
        names = [item for item in arguments if "/" in item]
        items = [self._reported(self._key(name)) for name in names]
        return json.dumps(items[0] if len(items) == 1 else {"items": items})


class Electing(Cluster):
    """A cluster without a leader for a while, whose services run afterwards.

    Args:
        lost: the first argument of the read that fails.
        times: how often it fails.
    """

    def __init__(self, lost: str, times: int) -> None:
        super().__init__(stuck={"app": "ContainerCreating"})
        self.lost = lost
        self.times = times

    def get(self, arguments: list[str], data: None) -> str:
        if arguments[0] == self.lost and self.times:
            self.times -= 1
            self.stuck = self.stuck if self.times else {}
            raise ClusterError("kubectl get: etcdserver: leader changed")
        return super().get(arguments, data)


BASE = [_object("Namespace", "web-app-x"), _object("Secret", "app-env")]
WAVES = [[_job("migrate-1")], [_deployment("app"), _deployment("worker")]]
POLICY = [_object(kind, "exception") for kind in module.CLUSTER_KINDS]


class TestDeploy(unittest.TestCase):
    def deploy(
        self,
        cluster: Cluster,
        base: list | None = None,
        waves: list | None = None,
        *,
        recreate: bool = False,
        kinds: tuple = (*module.KINDS, *module.CLUSTER_KINDS),
    ) -> tuple[list[str], list[str], list[str]]:
        manifests = {
            "base": BASE if base is None else base,
            "waves": WAVES if waves is None else waves,
        }
        clock = mock.Mock(monotonic=mock.Mock(side_effect=range(0, 9000, 10)))
        with mock.patch.object(module, "time", clock):
            stack = module.Stack(cluster, "web-app-x", LABELS, kinds)
            return module.deploy(stack, manifests, 600, 60, recreate)

    def test_the_waves_start_one_after_the_other(self) -> None:
        cluster = Cluster()
        changed, deleted, unmet = self.deploy(cluster)
        self.assertEqual(
            [["web-app-x", "app-env"], ["migrate-1"], ["app", "worker"]],
            cluster.steps,
        )
        self.assertEqual(
            ["Deployment/app", "Deployment/worker", "Job/migrate-1", "Secret/app-env"],
            changed,
        )
        self.assertEqual(([], []), (deleted, unmet))

    def test_the_same_input_changes_nothing(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster)
        self.assertEqual(([], [], []), self.deploy(cluster))

    def test_a_volume_whose_status_alone_moved_is_no_change(self) -> None:
        cluster = Cluster(owned=True, growing=("fast",))
        self.deploy(cluster, [*BASE, _claim("2G")])
        for size, reported in (("2G", []), ("3G", ["PersistentVolumeClaim/data"])):
            with self.subTest(size=size):
                changed, _deleted, _unmet = self.deploy(cluster, [*BASE, _claim(size)])
                self.assertEqual(reported, changed)

    def test_what_is_gone_is_deleted_except_a_volume(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster, [*BASE, _claim("2G")])
        changed, deleted, _unmet = self.deploy(cluster, waves=[[_deployment("app")]])
        self.assertEqual([], changed)
        self.assertEqual(["Deployment/worker", "Job/migrate-1"], deleted)
        self.assertIn(("PersistentVolumeClaim", "data"), cluster.held)

    def test_an_exception_that_is_gone_takes_its_policy_along(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster, [*BASE, *POLICY])
        _changed, deleted, _unmet = self.deploy(cluster)
        self.assertEqual([f"{item['kind']}/exception" for item in POLICY], deleted)

    def test_an_account_of_one_namespace_never_asks_for_a_cluster_policy(self) -> None:
        cluster = Cluster(owned=True)
        asked = mock.Mock(side_effect=cluster)
        self.deploy(asked, kinds=module.KINDS)
        words = " ".join(word for call in asked.call_args_list for word in call[0][0])
        self.assertNotIn("validatingadmissionpolicy", words)

    def test_such_an_account_deploys_no_exception_and_changes_nothing(self) -> None:
        cluster = Cluster(owned=True)
        with self.assertRaisesRegex(ClusterError, "as root by an exception"):
            self.deploy(cluster, [*BASE, *POLICY], kinds=module.KINDS)
        self.assertEqual({}, cluster.held)

    def test_a_renamed_service_ends_before_its_successor_starts(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster, waves=[[_deployment("db")]])
        cluster.steps.clear()
        self.deploy(cluster, BASE[:1], [[_deployment("database")]])
        self.assertEqual(
            [["web-app-x"], ["-deployment/db"], ["database"], ["-secret/app-env"]],
            cluster.steps,
        )

    def test_a_service_that_gains_or_loses_its_address_is_new(self) -> None:
        headless, own = {"clusterIP": "None"}, {"clusterIP": "192.0.2.7"}
        for held, asked, recreated in (
            (own, headless, True),
            (headless, {}, True),
            (own, {}, False),
            (headless, headless, False),
        ):
            with self.subTest(held=held, asked=asked):
                cluster = Cluster(owned=True)
                self.deploy(cluster, [*BASE, _object("Service", "app", spec=held)])
                cluster.steps.clear()
                self.deploy(cluster, [*BASE, _object("Service", "app", spec=asked)])
                self.assertEqual(recreated, cluster.steps[0] == ["-service/app"])

    def test_a_volume_grows_only_where_the_class_can(self) -> None:
        for growing, asked, size, lines in (
            (("fast",), "3000000000", "3000000000", 0),
            ((), "3000000000", "2G", 1),
            (("fast",), "1000000000", "2G", 0),
            ((), "2000000000", "2G", 0),
        ):
            with self.subTest(growing=growing, asked=asked):
                cluster = Cluster(owned=True, growing=growing)
                self.deploy(cluster, [*BASE, _claim("2G")])
                _changed, _deleted, unmet = self.deploy(cluster, [*BASE, _claim(asked)])
                held = cluster.held[("PersistentVolumeClaim", "data")]["asked"]
                self.assertEqual(size, module.stored(held["spec"])[0])
                self.assertEqual(lines, len(unmet))

    def test_a_volume_that_exists_keeps_its_class(self) -> None:
        cluster = Cluster(owned=True, growing=("fast", "slow"))
        self.deploy(cluster, [*BASE, _claim("2G")])
        _changed, _deleted, unmet = self.deploy(cluster, [*BASE, _claim("2G", "slow")])
        held = cluster.held[("PersistentVolumeClaim", "data")]["asked"]
        self.assertEqual("fast", held["spec"]["storageClassName"])
        self.assertRegex(unmet[0], "web-app-x/data stays 2G in class fast")

    def test_a_foreign_namespace_is_left_alone(self) -> None:
        cluster = Cluster(owned=False)
        with self.assertRaisesRegex(ClusterError, "belongs to someone else"):
            self.deploy(cluster)
        self.assertEqual([], cluster.steps)

    def test_an_app_that_a_restore_holds_is_left_alone(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster)
        cluster.steps.clear()
        cluster.restoring = ("app",)
        with self.assertRaisesRegex(ClusterError, "did not finish and holds app"):
            self.deploy(cluster)
        self.assertEqual([], cluster.steps)

    def test_a_restore_that_starts_meanwhile_stops_the_next_wave(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster)
        cluster.steps.clear()
        apply = cluster.apply

        def restored(arguments: list[str], data: str) -> str:
            apply(arguments, data)
            cluster.restoring = ("app",)
            return ""

        with (
            mock.patch.object(cluster, "apply", restored),
            self.assertRaisesRegex(ClusterError, "did not finish and holds app"),
        ):
            self.deploy(cluster)
        self.assertNotIn(["app", "worker"], cluster.steps)

    def test_a_failed_job_stops_the_next_wave(self) -> None:
        cluster = Cluster(failed=("migrate-1",))
        with self.assertRaisesRegex(ClusterError, "Job/migrate-1 failed: why"):
            self.deploy(cluster)
        self.assertNotIn(["app", "worker"], cluster.steps)

    def test_the_next_deploy_runs_a_failed_job_again(self) -> None:
        cluster = Cluster(owned=True, failed=("migrate-1",))
        with self.assertRaises(ClusterError):
            self.deploy(cluster)
        cluster.failed = ()
        changed, deleted, _unmet = self.deploy(cluster)
        self.assertIn("Job/migrate-1", changed)
        self.assertEqual([], deleted)

    def test_a_stuck_container_ends_the_wait_and_names_the_reason(self) -> None:
        cluster = Cluster(stuck={"app": "ImagePullBackOff"})
        with self.assertRaisesRegex(
            ClusterError, "within 70 seconds\napp-1: ImagePullBackOff: no"
        ):
            self.deploy(cluster)

    def test_a_slow_container_gets_the_whole_time(self) -> None:
        cluster = Cluster(stuck={"app": "ContainerCreating"})
        with self.assertRaisesRegex(ClusterError, "within 600 seconds"):
            self.deploy(cluster)

    def test_a_stuck_pod_of_a_later_wave_does_not_end_the_wait(self) -> None:
        cluster = Cluster(stuck={"db": "ContainerCreating", "app": "CrashLoopBackOff"})
        with self.assertRaisesRegex(
            ClusterError, "within 600 seconds\n(.*\n)*app-1: CrashLoopBackOff"
        ):
            self.deploy(cluster, waves=[[_deployment("db")], [_deployment("app")]])

    def test_a_read_that_fails_once_does_not_end_the_wait(self) -> None:
        for lost in ("deployment/app", "pod"):
            with self.subTest(lost):
                changed, _deleted, _unmet = self.deploy(
                    Electing(lost, 1), waves=[[_deployment("app")]]
                )
                self.assertIn("Deployment/app", changed)

    def test_a_read_that_fails_to_the_end_stands_in_the_message(self) -> None:
        for lost in ("deployment/app", "pod"):
            with (
                self.subTest(lost),
                self.assertRaisesRegex(
                    ClusterError,
                    "^Deployment/app did not start within 600 seconds\n"
                    "the last look failed: kubectl get: etcdserver: leader changed$",
                ),
            ):
                self.deploy(Electing(lost, 999), waves=[[_deployment("app")]])

    def test_recreate_restarts_what_did_not_change(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster)
        changed, _deleted, _unmet = self.deploy(cluster, recreate=True)
        self.assertEqual(["Deployment/app", "Deployment/worker"], changed)


if __name__ == "__main__":
    unittest.main()
