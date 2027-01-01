# covers: utils/kubernetes/backup/helper.py utils/kubernetes/backup/workloads.py

from __future__ import annotations

import json
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

from utils.kubernetes.backup.cluster import Cluster
from utils.kubernetes.backup.helper import Volume, helper, helper_job
from utils.kubernetes.backup.settings import Settings

ROLE = "web-app-demo"
SETTINGS = Settings(
    kubectl=("kubectl",),
    image="busybox:1",
    backups=str(Path("/backups")),
    repository="cluster",
    reserve_percent=0,
    answer_seconds=1,
    start_seconds=1,
    copy_seconds=60,
    pod_resources={"limits": {"memory": "64Mi"}},
    apps=(),
)


def workload(
    outer: dict[str, Any], inner: dict[str, Any], name: str, **mount: Any
) -> dict[str, Any]:
    """
    Args:
        outer: the security context of the pod.
        inner: the one of the container that mounts the claim ``data``.
        name: the Deployment.
        mount: further settings of that mount.
    """
    return {
        "metadata": {"name": name},
        "spec": {
            "template": {
                "spec": {
                    "securityContext": outer,
                    "containers": [
                        {"name": "beside", "securityContext": {"runAsUser": 7}},
                        {
                            "name": "demo",
                            "securityContext": inner,
                            "volumeMounts": [{"name": "files", **mount}],
                        },
                    ],
                    "volumes": [
                        {"name": "cache", "emptyDir": {}},
                        {
                            "name": "files",
                            "persistentVolumeClaim": {"claimName": "data"},
                        },
                    ],
                }
            }
        },
    }


def pod_of(*apps: dict[str, Any], **more: Any) -> dict[str, Any]:
    volume = Volume(ROLE, "data", [*apps])
    given = {"node": "", "is_writing": False, **more}
    job = helper_job(volume, SETTINGS, **given)
    return job["spec"]["template"]["spec"]


class TestHelperJob(unittest.TestCase):
    def test_it_runs_as_the_user_of_the_container_with_the_volume(self) -> None:
        for outer, inner, user in (
            ({"runAsUser": 1000}, {}, 1000),
            ({"runAsUser": 1000}, {"runAsUser": 33}, 33),
            ({}, {}, 65534),
        ):
            with self.subTest(outer=outer, inner=inner):
                context = pod_of(workload(outer, inner, "demo"))["securityContext"]
                self.assertEqual(context["runAsUser"], user)
                self.assertIs(context["runAsNonRoot"], True)

    def test_it_joins_the_group_of_the_volume(self) -> None:
        outer = {"fsGroup": 33, "fsGroupChangePolicy": "OnRootMismatch"}
        context = pod_of(workload(outer, {}, "demo"))["securityContext"]
        self.assertEqual({**context, **outer}, context)

    def test_it_runs_as_the_user_that_writes_to_the_volume(self) -> None:
        reader = workload({"runAsUser": 101}, {}, name="a-reader", readOnly=True)
        writer = workload({"runAsUser": 1000, "fsGroup": 1000}, {}, name="writer")
        for apps in ((reader, writer), (writer, reader)):
            with self.subTest([app["metadata"]["name"] for app in apps]):
                context = pod_of(*apps, is_writing=True)["securityContext"]
                self.assertEqual(
                    (1000, 1000), (context["runAsUser"], context["fsGroup"])
                )
        self.assertEqual(101, pod_of(reader)["securityContext"]["runAsUser"])

    def test_a_volume_nobody_mounts_is_read_by_nobody(self) -> None:
        self.assertEqual(pod_of()["securityContext"]["runAsUser"], 65534)

    def test_it_writes_only_during_a_restore(self) -> None:
        for is_writing in (False, True):
            with self.subTest(is_writing=is_writing):
                (container,) = pod_of(is_writing=is_writing)["containers"]
                (mount,) = container["volumeMounts"]
                self.assertIs(mount["readOnly"], not is_writing)

    def test_it_goes_where_a_running_app_holds_the_volume(self) -> None:
        self.assertNotIn("affinity", pod_of())
        rules = pod_of(node="server-2")["affinity"]["nodeAffinity"]
        ((term,),) = rules.values()
        self.assertEqual(term, "nodeSelectorTerms")
        (match,) = rules["requiredDuringSchedulingIgnoredDuringExecution"][term]
        self.assertEqual(match["matchFields"][0]["values"], ["server-2"])

    def test_any_running_app_with_the_volume_says_where_it_is_held(self) -> None:
        reader = workload({}, {}, name="reader", readOnly=True)
        writer = workload({}, {}, name="writer")
        pods = {"reader": [{"spec": {"nodeName": "server-2"}}], "writer": []}
        cluster = unittest.mock.create_autospec(Cluster, instance=True)
        cluster.pods_of.side_effect = lambda _, app: pods[app["metadata"]["name"]]
        volume = Volume(ROLE, "data", [writer, reader])
        with helper(cluster, volume, SETTINGS, is_writing=False):
            created = json.loads(cluster.run.call_args.args[1])
        held = helper_job(volume, SETTINGS, node="server-2", is_writing=False)
        self.assertEqual(held, created)


if __name__ == "__main__":
    unittest.main()
