from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any

from .cluster import ADMISSION_POLICY, RESTORE_MARK, ClusterError, default_class
from .status import (
    RESTARTED,
    current,
    explained,
    is_renewed,
    is_running,
    label,
    pod_labels,
    reached,
    troubles,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable

CLAIM = "PersistentVolumeClaim"
WORKLOADS = ("DaemonSet", "Deployment", "Job", "StatefulSet")
KINDS = (*WORKLOADS, "NetworkPolicy", CLAIM, "Secret", "Service")
CLUSTER_KINDS = (ADMISSION_POLICY, f"{ADMISSION_POLICY}Binding")
PART_LABEL = "infinito.nexus/part"
COLUMNS = (
    "custom-columns=KIND:.kind,NAME:.metadata.name,"
    "GENERATION:.metadata.generation,VERSION:.metadata.resourceVersion,"
    "STORAGE:.spec.resources.requests.storage,"
    "RESTARTED:.metadata.annotations." + RESTARTED.replace(".", r"\.")
)
SIZES = {
    "": 1,
    **{unit: 1000**power for power, unit in enumerate("kMGTPE", 1)},
    **{f"{unit}i": 1024**power for power, unit in enumerate("KMGTPE", 1)},
}
POLL_SECONDS = 5


def in_bytes(size: str) -> float:
    """
    Args:
        size: a size as Kubernetes writes it.
    """
    number = size.rstrip("kKMGTPEi")
    return float(number) * SIZES[size[len(number) :]]


def stored(claim: dict[str, Any]) -> tuple[str, float]:
    """
    Args:
        claim: the ``spec`` of a volume claim.

    Returns:
        Its size as written, and in bytes.
    """
    size = claim["resources"]["requests"]["storage"]
    return size, in_bytes(size)


def without_namespace(
    base: list[dict[str, Any]], carried: dict[str, str] | None
) -> list[dict[str, Any]]:
    """
    Args:
        base: the objects that come before the waves.
        carried: the labels of the namespace, None when it does not exist.

    Returns:
        ``base`` without a namespace that is as it should be. On a customer's
        cluster the deploy account may not change it, because the level of Pod
        Security is one of its labels.
    """

    def settled(item: dict[str, Any]) -> bool:
        asked = item["metadata"].get("labels")
        return bool(asked and carried) and asked.items() <= carried.items()

    return [item for item in base if item["kind"] != "Namespace" or not settled(item)]


class Stack:
    """
    Args:
        run: calls kubectl with arguments and optional stdin, returns its
            output and raises ``ClusterError`` when it fails.
        namespace: the namespace of the role.
        labels: the labels every object of the role carries.
        kinds: the kinds the deploy account may read and change. A kind of an
            add-on carries its group, as in ``Cluster.postgresql.cnpg.io``.
        part: the value of ``PART_LABEL`` on the objects this deploy owns. The
            empty text stands for the objects without that label, None for all.
        kept: the kinds that stay when they are gone from the manifests.
        lost: the names of the servers that do not answer, and an empty one when
            the cluster has too few. An instance of a database cluster on one of
            them or without a server may be missing.
    """

    def __init__(
        self,
        run: Callable[..., str],
        namespace: str,
        labels: dict[str, str],
        kinds: Iterable[str],
        part: str | None = None,
        kept: Collection[str] = (),
        lost: Collection[str] = (),
    ) -> None:
        self.run = run
        self.namespace = namespace
        self.labels = labels
        self.types = {kind.partition(".")[0]: kind.lower() for kind in kinds}
        self.kept = {CLAIM, *kept}
        self.lost = frozenset(lost)
        self.part = part
        self.selector = ",".join(f"{key}={value}" for key, value in labels.items())
        if part is not None:
            self.selector += f",{PART_LABEL}={part}" if part else f",!{PART_LABEL}"

    def check_owner(self) -> dict[str, str] | None:
        """
        Returns:
            The labels of the namespace, None when it does not exist.
        """
        text = self.run(
            ["get", "namespace", self.namespace, "--ignore-not-found", "-o", "json"]
        )
        if not text.strip():
            return None
        carried = json.loads(text)["metadata"].get("labels") or {}
        if not self.labels.items() <= carried.items():
            wanted = ",".join(f"{key}={value}" for key, value in self.labels.items())
            raise ClusterError(
                f"namespace {self.namespace!r} exists and does not carry the labels "
                f"{wanted}, so it belongs to someone else"
            )
        return carried

    def check_restore(self) -> None:
        """
        Raises:
            ClusterError: a restore broke off and holds a Deployment, which
                would start with half of its data.
        """
        held = [
            item["metadata"]["name"]
            for item in self.listed("Deployment")
            if RESTORE_MARK in (item["metadata"].get("annotations") or {})
        ]
        if held:
            raise ClusterError(
                f"a restore of {self.namespace} did not finish and holds "
                f"{', '.join(held)}. Run it again. To give it up and start with the "
                f"data that is there, remove the annotation {RESTORE_MARK}"
            )

    def objects(self) -> dict[tuple[str, str], tuple[str, ...]]:
        """
        Returns:
            The version of every object of the role by kind and name, with the
            restart it asks for, which the cluster does not count as a version. A
            Secret stays out of the output, only its version is asked for. The
            version of a volume claim moves with its status, so its size stands
            for it, and a change of its labels alone is not seen.
        """
        table = self.run(
            [
                "get",
                ",".join(self.types.values()),
                "--namespace",
                self.namespace,
                "--selector",
                self.selector,
                "--no-headers",
                "-o",
                COLUMNS,
            ]
        )
        rows = (line.split() for line in table.splitlines() if line.strip())
        return {
            (kind, name): (
                generation
                if generation != "<none>"
                else (storage if kind == CLAIM else version),
                *restarted,
            )
            for kind, name, generation, version, storage, *restarted in rows
        }

    def listed(self, kind: str) -> list[dict[str, Any]]:
        scope = ["--namespace", self.namespace, "--selector", self.selector]
        return json.loads(self.run(["get", kind.lower(), *scope, "-o", "json"]))[
            "items"
        ]

    def pods(self) -> list[dict[str, Any]]:
        """
        Returns:
            The pods of the role. Where a deploy owns a part of the namespace,
            all pods in it: the operator of an engine starts pods that carry its
            own labels only.
        """
        if self.part is None:
            return self.listed("Pod")
        call = ["get", "pod", "--namespace", self.namespace, "-o", "json"]
        return json.loads(self.run(call))["items"]

    def without_settled(
        self, base: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """
        Args:
            base: the objects that come before the waves.

        Returns:
            ``base`` without the volume claims that stay as they are, and a line
            for each of those the role wants larger or in another class. The
            cluster refuses a smaller size, another class, and growth in a class
            without ``allowVolumeExpansion``. It takes an empty class for "none",
            so a new claim gets the name of the default one.
        """
        held = {item["metadata"]["name"]: item["spec"] for item in self.listed(CLAIM)}
        wanted, lines = [], []
        for item in base:
            name, asked = item["metadata"]["name"], item.get("spec")
            if item["kind"] == CLAIM and not asked["storageClassName"]:
                own = held.get(name) or {"storageClassName": self.default_class()}
                asked["storageClassName"] = own["storageClassName"]
            if item["kind"] != CLAIM or name not in held:
                wanted.append(item)
                continue
            (size, has), (goal, needs) = stored(held[name]), stored(asked)
            before, after = (spec["storageClassName"] for spec in (held[name], asked))
            if before == after and needs > has and self.grows(after):
                wanted.append(item)
            elif before != after or needs > has:
                lines.append(
                    f"volume {self.namespace}/{name} stays {size} in class {before}: "
                    f"the cluster cannot turn it into {goal} in class {after}"
                )
        return wanted, lines

    def default_class(self) -> str:
        listed = json.loads(self.run(["get", "storageclass", "-o", "json"]))["items"]
        name = default_class(listed)
        if name is None:
            raise ClusterError(
                "the inventory names no storage class, and the cluster has no default"
            )
        return name

    def reshaped(self, base: list[dict[str, Any]]) -> list[tuple[str, str]]:
        """
        Args:
            base: the objects that come before the waves.

        Returns:
            The Services that change between a cluster address and none, which
            the cluster allows on a new object only.
        """
        held = {
            item["metadata"]["name"]: item["spec"].get("clusterIP") == "None"
            for item in self.listed("Service")
        }
        asked = {
            item["metadata"]["name"]: item["spec"].get("clusterIP") == "None"
            for item in base
            if item["kind"] == "Service"
        }
        return [
            ("Service", name)
            for name, headless in asked.items()
            if held.get(name, headless) != headless
        ]

    def grows(self, storage_class: str) -> bool:
        text = self.run(["get", "storageclass", storage_class, "-o", "json"])
        return json.loads(text).get("allowVolumeExpansion", False)

    def apply(self, manifests: list[dict[str, Any]]) -> None:
        if not manifests:
            return
        document = {"apiVersion": "v1", "kind": "List", "items": manifests}
        self.run(
            [
                "apply",
                "--server-side",
                "--force-conflicts",
                "--field-manager=infinito",
                "-f",
                "-",
            ],
            json.dumps(document),
        )

    def named(self, kind: str, name: str) -> str:
        return f"{self.types.get(kind, kind.lower())}/{name}"

    def restart(self, wave: list[dict[str, Any]]) -> None:
        names = [label(item).lower() for item in wave if item["kind"] != "Job"]
        if names:
            self.run(["rollout", "restart", "--namespace", self.namespace, *names])

    def wait(self, wave: list[dict[str, Any]], timeout: int, grace: int) -> None:
        """
        Args:
            wave: the objects that have to run.
            timeout: seconds they may take.
            grace: seconds one of them may stay in a state it does not leave by
                itself.

        Raises:
            ClusterError: they do not run in time. The message names what the
                cluster says about each of them.
        """
        names = [self.named(item["kind"], item["metadata"]["name"]) for item in wave]
        marks = [marked.items() for item in wave if (marked := pod_labels(item))]
        started = time.monotonic()
        stuck_since = None
        waiting: list[dict[str, Any]] = wave
        pods: list[dict[str, Any]] = []
        while True:
            waiting, pods, lost = self.look(names, waiting, pods)
            if not waiting:
                return
            now = time.monotonic()
            own = [pod for mark in marks for pod in current(pods, mark)]
            said = [*explained(waiting), *troubles(own)]
            if not any(stuck for _line, stuck in said):
                stuck_since = None
            elif stuck_since is None:
                stuck_since = now
            if now - started >= timeout or (
                not lost and stuck_since is not None and now - stuck_since >= grace
            ):
                late, spent = ", ".join(map(label, waiting)), int(now - started)
                lines = [f"{late} did not start within {spent} seconds"]
                lines += [
                    line for line, _stuck in (*explained(waiting), *troubles(pods))
                ]
                lines += [f"the last look failed: {lost}"] if lost else []
                raise ClusterError("\n".join(lines))
            time.sleep(POLL_SECONDS)

    def look(
        self,
        names: list[str],
        waiting: list[dict[str, Any]],
        pods: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        """
        Args:
            names: the workloads of a wave as ``kind/name``.
            waiting: those that did not run at the last look.
            pods: the pods of the role at the last look.

        Returns:
            Both as they are now, and an empty text. Where the cluster does not
            answer, what the last look saw and the error: one that elects a new
            leader refuses every read for a moment.

        Raises:
            ClusterError: a Job used up its attempts.
        """
        try:
            reported = json.loads(
                self.run(["get", *names, "--namespace", self.namespace, "-o", "json"])
            )
        except ClusterError as error:
            return waiting, pods, str(error)
        items = reported.get("items", [reported])
        counted = {"Cluster", "StatefulSet"} if self.lost else {"Cluster"}
        clusters = [item for item in items if item["kind"] in counted]
        late = [item for item in items if item not in clusters and not is_running(item)]
        if not late and not clusters:
            return [], [], ""
        try:
            pods = self.pods()
        except ClusterError as error:
            return [*clusters, *late], pods, str(error)
        late += [
            item
            for item in clusters
            if not is_running(item, pods, self.lost)
            or not is_renewed(item, pods, self.lost)
        ]
        return late, pods, ""

    def delete(self, gone: Iterable[tuple[str, str]], timeout: int) -> None:
        names = [self.named(kind, name) for kind, name in gone]
        if names:
            self.run(
                [
                    "delete",
                    "--namespace",
                    self.namespace,
                    "--ignore-not-found",
                    "--cascade=foreground",
                    f"--timeout={timeout}s",
                    *names,
                ]
            )


def deploy(
    stack: Stack,
    manifests: dict[str, Any],
    timeout: int,
    grace: int,
    recreate: bool,
) -> tuple[list[str], list[str], list[str]]:
    """
    Args:
        stack: the role in the cluster.
        manifests: ``base`` and ``waves`` as in the module's arguments.
        timeout: seconds one wave may take, and the end of what is gone.
        grace: seconds a container may stay stuck.
        recreate: whether unchanged pods start anew.

    Returns:
        The changed and the deleted objects, each as ``Kind/name``, and a line
        for each volume that does not become what the role asks for.
    """
    if any(
        item["kind"] in {*CLUSTER_KINDS} - {*stack.types} for item in manifests["base"]
    ):
        raise ClusterError(
            f"{stack.namespace} runs a service as root by an exception. The policy "
            "that limits it counts for the whole cluster, and on a customer's "
            "cluster the deploy account may not create one"
        )
    carried = stack.check_owner()
    stack.check_restore()
    before = stack.objects()
    asked = {
        (item["kind"], item["metadata"]["name"])
        for part in (manifests["base"], *manifests["waves"])
        for item in part
    }
    gone = sorted(key for key in before.keys() - asked if key[0] not in stack.kept)
    failed = {
        ("Job", item["metadata"]["name"])
        for item in stack.listed("Job")
        if "Failed" in reached(item)
    }
    base, unmet = stack.without_settled(without_namespace(manifests["base"], carried))
    stack.delete(stack.reshaped(base), timeout)
    stack.apply(base)
    ended = {key for key in gone if key[0] in WORKLOADS} | failed
    stack.delete(sorted(ended), timeout)
    for wave in manifests["waves"]:
        stack.check_restore()
        stack.apply(wave)
        if recreate:
            stack.restart(wave)
        stack.wait(wave, timeout, grace)
    after = stack.objects()
    stack.delete([key for key in gone if key not in ended], timeout)
    changed = sorted(
        key
        for key in asked & after.keys()
        if key in failed or before.get(key) != after[key]
    )
    return ["/".join(key) for key in changed], ["/".join(key) for key in gone], unmet


def finish(module: Any, stack: Stack, recreate: bool) -> None:
    """
    Args:
        module: the ``AnsibleModule`` that runs, with ``manifests``, ``timeout``
            and ``grace`` among its parameters.
        stack: the role in the cluster.
        recreate: whether unchanged pods start anew.
    """
    params = module.params
    try:
        changed, deleted, unmet = deploy(
            stack,
            json.loads(params["manifests"]),
            params["timeout"],
            params["grace"],
            recreate,
        )
    except ClusterError as exc:
        module.fail_json(msg=str(exc))
    for line in unmet:
        module.warn(line)
    module.exit_json(
        changed=bool(changed or deleted),
        changed_objects=changed,
        deleted_objects=deleted,
    )
