"""Apply the manifests of one role and wait until they run.

A workload that is gone from the manifests ends before the new ones start, so
that two never share a volume. Everything else that is gone is deleted last.

Args:
    namespace: the namespace of the role.
    labels: the labels every object of the role carries; an existing namespace
        without them belongs to someone else and is refused.
    manifests: JSON text of ``{"base": [...], "waves": [[...], ...]}``. The base
        starts with the namespace; each wave runs before the next is applied.
    timeout: seconds one wave may take, and the end of what is gone.
    grace: seconds a container may stay in a state it does not leave by itself.
    recreate: whether pods that did not change start anew as well.
    kubeconfig: path of the access file of a customer's cluster. Without it
        kubectl finds its own.

Returns:
    changed: whether an object was created, changed or deleted.
    changed_objects: ``Kind/name`` of each object created or changed.
    deleted_objects: ``Kind/name`` of each object deleted. A volume claim that
        is gone from the manifests is kept.
    warnings: a line for each volume that stays smaller than asked, or in
        another class.
"""

import json
import time

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.kubernetes.cluster import (
    ADMISSION_POLICY,
    RESTORE_MARK,
    ClusterError,
    caller,
    default_class,
)
from ansible.module_utils.kubernetes.status import (
    current,
    is_running,
    label,
    reached,
    troubles,
)

ARGUMENT_SPEC = {
    "namespace": {"type": "str", "required": True},
    "labels": {"type": "dict", "required": True},
    "manifests": {"type": "str", "required": True, "no_log": True},
    "timeout": {"type": "int", "required": True},
    "grace": {"type": "int", "required": True},
    "recreate": {"type": "bool", "required": True},
    "kubeconfig": {"type": "path"},
}

CLAIM = "PersistentVolumeClaim"
WORKLOADS = ("DaemonSet", "Deployment", "Job", "StatefulSet")
KINDS = (*WORKLOADS, "NetworkPolicy", CLAIM, "Secret", "Service")
CLUSTER_KINDS = (ADMISSION_POLICY, f"{ADMISSION_POLICY}Binding")
COLUMNS = (
    "custom-columns=KIND:.kind,NAME:.metadata.name,"
    "GENERATION:.metadata.generation,VERSION:.metadata.resourceVersion"
)
SIZES = {
    "": 1,
    **{unit: 1000**power for power, unit in enumerate("kMGTPE", 1)},
    **{f"{unit}i": 1024**power for power, unit in enumerate("KMGTPE", 1)},
}
POLL_SECONDS = 5


def stored(claim):
    """
    Args:
        claim: the ``spec`` of a volume claim.

    Returns:
        Its size as written, and in bytes.
    """
    size = claim["resources"]["requests"]["storage"]
    number = size.rstrip("kKMGTPEi")
    return size, float(number) * SIZES[size[len(number) :]]


def without_namespace(base, carried):
    """
    Args:
        base: the objects that come before the waves.
        carried: the labels of the namespace, None when it does not exist.

    Returns:
        ``base`` without a namespace that is as it should be. On a customer's
        cluster the deploy account may not change it, because the level of Pod
        Security is one of its labels.
    """

    def settled(item):
        asked = item["metadata"].get("labels")
        return bool(asked and carried) and asked.items() <= carried.items()

    return [item for item in base if item["kind"] != "Namespace" or not settled(item)]


class Stack:
    """One role in the cluster.

    Args:
        run: calls kubectl with arguments and optional stdin, returns its
            output and raises ``ClusterError`` when it fails.
        namespace: the namespace of the role.
        labels: the labels every object of the role carries.
        kinds: the kinds the deploy account may read and change.
    """

    def __init__(self, run, namespace, labels, kinds):
        self.run = run
        self.namespace = namespace
        self.labels = labels
        self.kinds = kinds
        self.selector = ",".join(f"{key}={value}" for key, value in labels.items())

    def check_owner(self):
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
            raise ClusterError(
                f"namespace {self.namespace!r} exists and does not carry the labels "
                f"{self.selector}, so it belongs to someone else"
            )
        return carried

    def check_restore(self):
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

    def objects(self):
        """
        Returns:
            The version of every object of the role by kind and name. A Secret
            stays out of the output, only its version is asked for.
        """
        table = self.run(
            [
                "get",
                ",".join(self.kinds).lower(),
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
            (kind, name): version if generation == "<none>" else generation
            for kind, name, generation, version in rows
        }

    def listed(self, kind):
        scope = ["--namespace", self.namespace, "--selector", self.selector]
        return json.loads(self.run(["get", kind.lower(), *scope, "-o", "json"]))[
            "items"
        ]

    def without_settled(self, base):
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

    def default_class(self):
        listed = json.loads(self.run(["get", "storageclass", "-o", "json"]))["items"]
        name = default_class(listed)
        if name is None:
            raise ClusterError(
                "the inventory names no storage class, and the cluster has no default"
            )
        return name

    def reshaped(self, base):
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

    def grows(self, storage_class):
        text = self.run(["get", "storageclass", storage_class, "-o", "json"])
        return json.loads(text).get("allowVolumeExpansion", False)

    def apply(self, manifests):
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

    def restart(self, wave):
        names = [label(item).lower() for item in wave if item["kind"] != "Job"]
        if names:
            self.run(["rollout", "restart", "--namespace", self.namespace, *names])

    def wait(self, wave, timeout, grace):
        names = [label(item).lower() for item in wave]
        marks = [
            item["spec"]["template"]["metadata"]["labels"].items() for item in wave
        ]
        started = time.monotonic()
        stuck_since = None
        waiting, pods = [label(item) for item in wave], []
        while True:
            waiting, pods, lost = self.look(names, waiting, pods)
            if not waiting:
                return
            now = time.monotonic()
            own = [pod for mark in marks for pod in current(pods, mark)]
            if not any(stuck for _line, stuck in troubles(own)):
                stuck_since = None
            elif stuck_since is None:
                stuck_since = now
            if now - started >= timeout or (
                not lost and stuck_since is not None and now - stuck_since >= grace
            ):
                names, spent = ", ".join(waiting), int(now - started)
                lines = [f"{names} did not start within {spent} seconds"]
                lines += [line for line, _stuck in troubles(pods)]
                lines += [f"the last look failed: {lost}"] if lost else []
                raise ClusterError("\n".join(lines))
            time.sleep(POLL_SECONDS)

    def look(self, names, waiting, pods):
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
        waiting = [label(item) for item in items if not is_running(item)]
        try:
            return waiting, self.listed("Pod") if waiting else [], ""
        except ClusterError as error:
            return waiting, pods, str(error)

    def delete(self, gone, timeout):
        if gone:
            self.run(
                [
                    "delete",
                    "--namespace",
                    self.namespace,
                    "--ignore-not-found",
                    "--cascade=foreground",
                    f"--timeout={timeout}s",
                    *(f"{kind}/{name}".lower() for kind, name in gone),
                ]
            )


def deploy(stack, manifests, timeout, grace, recreate):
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
        item["kind"] in {*CLUSTER_KINDS} - {*stack.kinds} for item in manifests["base"]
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
    gone = sorted(key for key in before.keys() - asked if key[0] != CLAIM)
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


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=False)
    kubeconfig = module.params["kubeconfig"]
    kinds = KINDS if kubeconfig else (*KINDS, *CLUSTER_KINDS)

    params = module.params
    try:
        changed, deleted, unmet = deploy(
            Stack(
                caller(module, kubeconfig), params["namespace"], params["labels"], kinds
            ),
            json.loads(params["manifests"]),
            params["timeout"],
            params["grace"],
            params["recreate"],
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


if __name__ == "__main__":
    main()
