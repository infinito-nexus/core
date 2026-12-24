# covers: library/kubernetes_stack.py
from __future__ import annotations

import importlib.util
import json
import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING, Any

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from types import ModuleType

MODULE_PATH = PROJECT_ROOT / "library" / "kubernetes_stack.py"
LABELS = {"infinito.nexus/role": "web-app-x"}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "library_kubernetes_stack", str(MODULE_PATH)
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load: {MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MOD = _load()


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


class Cluster:
    """Answers the kubectl calls of the module and records them.

    Args:
        owned: whether the namespace carries the labels of the role; None when
            it does not exist.
        stuck: the reason a service does not start, by its name.
        failed: the Jobs that use up their attempts once they are created.
        growing: the storage classes whose volumes can grow.
    """

    def __init__(
        self,
        *,
        owned: bool | None = None,
        stuck: dict[str, str] | None = None,
        failed: tuple = (),
        growing: tuple = (),
    ) -> None:
        self.owned = owned
        self.stuck = stuck or {}
        self.failed = failed
        self.growing = growing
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
        self.held[key] = {"asked": item, "generation": generation, "failed": failed}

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
        if arguments[0] in ("job", "persistentvolumeclaim", "service"):
            found = [
                self._reported(key)
                for key in self.held
                if key[0].lower() == arguments[0]
            ]
            return json.dumps({"items": found})
        if "," in arguments[0]:
            return "\n".join(
                f"{kind} {name} {entry['generation']} 7"
                for (kind, name), entry in self.held.items()
                if kind != "Namespace"
            )
        names = [item for item in arguments if "/" in item]
        items = [self._reported(self._key(name)) for name in names]
        return json.dumps(items[0] if len(items) == 1 else {"items": items})


BASE = [_object("Namespace", "web-app-x"), _object("Secret", "app-env")]
WAVES = [[_job("migrate-1")], [_deployment("app"), _deployment("worker")]]


class TestDeploy(unittest.TestCase):
    def deploy(
        self,
        cluster: Cluster,
        base: list | None = None,
        waves: list | None = None,
        *,
        recreate: bool = False,
    ) -> tuple[list[str], list[str], list[str]]:
        manifests = {
            "base": BASE if base is None else base,
            "waves": WAVES if waves is None else waves,
        }
        clock = mock.Mock(monotonic=mock.Mock(side_effect=range(0, 9000, 10)))
        with mock.patch.object(_MOD, "time", clock):
            return _MOD.deploy(
                _MOD.Stack(cluster, "web-app-x", LABELS), manifests, 600, 60, recreate
            )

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

    def test_what_is_gone_is_deleted_except_a_volume(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster, [*BASE, _claim("2G")])
        changed, deleted, _unmet = self.deploy(cluster, waves=[[_deployment("app")]])
        self.assertEqual([], changed)
        self.assertEqual(["Deployment/worker", "Job/migrate-1"], deleted)
        self.assertIn(("PersistentVolumeClaim", "data"), cluster.held)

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
                self.assertEqual(size, _MOD.stored(held["spec"])[0])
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
        with self.assertRaisesRegex(_MOD.StackError, "belongs to someone else"):
            self.deploy(cluster)
        self.assertEqual([], cluster.steps)

    def test_a_failed_job_stops_the_next_wave(self) -> None:
        cluster = Cluster(failed=("migrate-1",))
        with self.assertRaisesRegex(_MOD.StackError, "Job/migrate-1 failed: why"):
            self.deploy(cluster)
        self.assertNotIn(["app", "worker"], cluster.steps)

    def test_the_next_deploy_runs_a_failed_job_again(self) -> None:
        cluster = Cluster(owned=True, failed=("migrate-1",))
        with self.assertRaises(_MOD.StackError):
            self.deploy(cluster)
        cluster.failed = ()
        changed, deleted, _unmet = self.deploy(cluster)
        self.assertIn("Job/migrate-1", changed)
        self.assertEqual([], deleted)

    def test_a_stuck_container_ends_the_wait_and_names_the_reason(self) -> None:
        cluster = Cluster(stuck={"app": "ImagePullBackOff"})
        with self.assertRaisesRegex(
            _MOD.StackError, "within 70 seconds\napp-1: ImagePullBackOff: no"
        ):
            self.deploy(cluster)

    def test_a_slow_container_gets_the_whole_time(self) -> None:
        cluster = Cluster(stuck={"app": "ContainerCreating"})
        with self.assertRaisesRegex(_MOD.StackError, "within 600 seconds"):
            self.deploy(cluster)

    def test_a_stuck_pod_of_a_later_wave_does_not_end_the_wait(self) -> None:
        cluster = Cluster(stuck={"db": "ContainerCreating", "app": "CrashLoopBackOff"})
        with self.assertRaisesRegex(
            _MOD.StackError, "within 600 seconds\n(.*\n)*app-1: CrashLoopBackOff"
        ):
            self.deploy(cluster, waves=[[_deployment("db")], [_deployment("app")]])

    def test_recreate_restarts_what_did_not_change(self) -> None:
        cluster = Cluster(owned=True)
        self.deploy(cluster)
        changed, _deleted, _unmet = self.deploy(cluster, recreate=True)
        self.assertEqual(["Deployment/app", "Deployment/worker"], changed)


class TestIsRunning(unittest.TestCase):
    def test_a_parked_job_holds_nobody_up(self) -> None:
        job = _object("Job", "install-1", spec={"suspend": True}, status={})
        self.assertTrue(_MOD.is_running(job))
        job["spec"]["suspend"] = False
        self.assertFalse(_MOD.is_running(job))

    @staticmethod
    def _deployed(generation: int, replicas: int) -> dict:
        return {
            "kind": "Deployment",
            "metadata": {"name": "app", "generation": generation},
            "spec": {"replicas": 1},
            "status": {
                "observedGeneration": 2,
                "replicas": replicas,
                "updatedReplicas": 1,
                "availableReplicas": 1,
            },
        }

    def test_a_replica_of_the_old_template_does_not_count(self) -> None:
        self.assertFalse(_MOD.is_running(self._deployed(generation=2, replicas=2)))
        self.assertTrue(_MOD.is_running(self._deployed(generation=2, replicas=1)))

    def test_a_status_from_before_the_change_does_not_count(self) -> None:
        self.assertFalse(_MOD.is_running(self._deployed(generation=3, replicas=1)))

    def test_one_copy_per_server_counts_every_server(self) -> None:
        item = {
            "kind": "DaemonSet",
            "metadata": {"name": "edge", "generation": 1},
            "status": {
                "observedGeneration": 1,
                "desiredNumberScheduled": 3,
                "updatedNumberScheduled": 3,
                "numberAvailable": 2,
            },
        }
        self.assertFalse(_MOD.is_running(item))
        item["status"]["numberAvailable"] = 3
        self.assertTrue(_MOD.is_running(item))

    def test_a_copy_per_server_on_no_server_does_not_run(self) -> None:
        item = {
            "kind": "DaemonSet",
            "metadata": {"name": "edge", "generation": 1},
            "status": {"observedGeneration": 1, "desiredNumberScheduled": 0},
        }
        self.assertFalse(_MOD.is_running(item))


class TestCurrent(unittest.TestCase):
    def test_a_pod_the_update_has_yet_to_replace_does_not_count(self) -> None:
        old, new, other = _pod("app", "a", 1), _pod("app", "b", 2), _pod("db", "c", 3)
        mark = {"service": "app"}.items()
        for pods, counted in (
            ([new, other, old], [new]),
            ([old, other], [old]),
            ([other], []),
        ):
            with self.subTest(pods=len(pods)):
                self.assertEqual(counted, _MOD.current(pods, mark))


class TestTroubles(unittest.TestCase):
    def test_a_pod_without_a_server_names_what_is_missing(self) -> None:
        condition = {
            "type": "PodScheduled",
            "status": "False",
            "message": "0/4 nodes are available: 4 Insufficient memory.",
        }
        pod = {"metadata": {"name": "x-1"}, "status": {"conditions": [condition]}}
        self.assertEqual(
            [("x-1: 0/4 nodes are available: 4 Insufficient memory.", False)],
            _MOD.troubles([pod]),
        )

    def test_a_failing_step_before_the_app_is_named(self) -> None:
        def waits(reason: str, **more: dict) -> list[dict]:
            return [{"state": {"waiting": {"reason": reason}}, **more}]

        ended = {"terminated": {"exitCode": 1, "message": "cp: no space left\n"}}
        status = {
            "initContainerStatuses": waits("CrashLoopBackOff", lastState=ended),
            "containerStatuses": waits("PodInitializing"),
        }
        found = _MOD.troubles([{"metadata": {"name": "x-1"}, "status": status}])
        self.assertEqual([True, False], [stuck for _, stuck in found])
        self.assertRegex(found[0][0], "CrashLoopBackOff.*1.*cp: no space left$")


if __name__ == "__main__":
    unittest.main()
