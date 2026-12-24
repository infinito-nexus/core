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

ARGUMENT_SPEC = {
    "namespace": {"type": "str", "required": True},
    "labels": {"type": "dict", "required": True},
    "manifests": {"type": "str", "required": True, "no_log": True},
    "timeout": {"type": "int", "required": True},
    "grace": {"type": "int", "required": True},
    "recreate": {"type": "bool", "required": True},
}

CLAIM = "PersistentVolumeClaim"
WORKLOADS = ("DaemonSet", "Deployment", "Job", "StatefulSet")
KINDS = (*WORKLOADS, "NetworkPolicy", CLAIM, "Secret", "Service")
COLUMNS = (
    "custom-columns=KIND:.kind,NAME:.metadata.name,"
    "GENERATION:.metadata.generation,VERSION:.metadata.resourceVersion"
)
STUCK = frozenset(
    {
        "CrashLoopBackOff",
        "CreateContainerConfigError",
        "CreateContainerError",
        "ErrImageNeverPull",
        "ErrImagePull",
        "ImagePullBackOff",
        "InvalidImageName",
        "RunContainerError",
    }
)
SIZES = {
    "": 1,
    **{unit: 1000**power for power, unit in enumerate("kMGTPE", 1)},
    **{f"{unit}i": 1024**power for power, unit in enumerate("KMGTPE", 1)},
}
REVISIONS = ("pod-template-hash", "controller-revision-hash")
POLL_SECONDS = 5


class StackError(Exception):
    pass


def label(item):
    return f"{item['kind']}/{item['metadata']['name']}"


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


def reached(item):
    """
    Args:
        item: an object as the cluster reports it.

    Returns:
        The message of each condition that holds, by its type.
    """
    return {
        condition["type"]: condition.get("message", "")
        for condition in (item.get("status") or {}).get("conditions") or []
        if condition["status"] == "True"
    }


def is_running(item):
    """
    Args:
        item: a workload as the cluster reports it.

    Returns:
        Whether a Job is complete or parked, a DaemonSet runs its current
        template on every server it is meant for, or every replica of another
        workload does.

    Raises:
        StackError: a Job used up its attempts.
    """
    status = item.get("status") or {}
    if item["kind"] == "Job":
        held = reached(item)
        if "Failed" in held:
            raise StackError(f"{label(item)} failed: {held['Failed']}")
        return "Complete" in held or item["spec"].get("suspend", False)
    if item["kind"] == "DaemonSet":
        wanted = status.get("desiredNumberScheduled") or 1
        fields = ("updatedNumberScheduled", "numberAvailable")
    else:
        wanted = item["spec"]["replicas"]
        fields = ("replicas", "updatedReplicas", "availableReplicas")
    return status.get("observedGeneration", 0) >= item["metadata"][
        "generation"
    ] and all(status.get(field, 0) == wanted for field in fields)


def current(pods, mark):
    """
    Args:
        pods: the pods of the role as the cluster reports them.
        mark: the labels the template of one workload gives its pods.

    Returns:
        The pods of that workload that share the template of the newest one,
        without those an update has yet to replace.
    """

    def revision(pod):
        return [pod["metadata"]["labels"].get(name) for name in REVISIONS]

    own = sorted(
        (pod for pod in pods if mark <= pod["metadata"]["labels"].items()),
        key=lambda pod: pod["metadata"]["creationTimestamp"],
    )
    return [pod for pod in own if revision(pod) == revision(own[-1])]


def troubles(pods):
    """
    Args:
        pods: the pods of the role as the cluster reports them.

    Returns:
        ``(line, stuck)`` per container that does not run and per pod without a
        server: the reason in words, and whether waiting alone does not help.
    """
    found = []
    for pod in pods:
        name, status = pod["metadata"]["name"], pod.get("status") or {}
        found.extend(
            (f"{name}: {condition.get('message', condition.get('reason'))}", False)
            for condition in status.get("conditions") or []
            if condition["type"] == "PodScheduled" and condition["status"] == "False"
        )
        for container in [
            *(status.get("initContainerStatuses") or []),
            *(status.get("containerStatuses") or []),
        ]:
            waiting = (container.get("state") or {}).get("waiting")
            if waiting:
                ended = (container.get("lastState") or {}).get("terminated") or {}
                line = f"{name}: {waiting.get('reason')}: {waiting.get('message', '')}"
                if "exitCode" in ended:
                    line += f" (last exit code {ended['exitCode']})"
                if ended.get("message"):
                    line += f": {ended['message'].strip()}"
                found.append((line, waiting.get("reason") in STUCK))
    return found


class Stack:
    """One role in the cluster.

    Args:
        run: calls kubectl with arguments and optional stdin, returns its
            output and raises ``StackError`` when it fails.
        namespace: the namespace of the role.
        labels: the labels every object of the role carries.
    """

    def __init__(self, run, namespace, labels):
        self.run = run
        self.namespace = namespace
        self.labels = labels
        self.selector = ",".join(f"{key}={value}" for key, value in labels.items())

    def check_owner(self):
        text = self.run(
            ["get", "namespace", self.namespace, "--ignore-not-found", "-o", "json"]
        )
        if not text.strip():
            return
        carried = json.loads(text)["metadata"].get("labels") or {}
        if not self.labels.items() <= carried.items():
            raise StackError(
                f"namespace {self.namespace!r} exists and does not carry the labels "
                f"{self.selector}, so it belongs to someone else"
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
                ",".join(KINDS).lower(),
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
            without ``allowVolumeExpansion``.
        """
        held = {item["metadata"]["name"]: item["spec"] for item in self.listed(CLAIM)}
        wanted, lines = [], []
        for item in base:
            name, asked = item["metadata"]["name"], item.get("spec")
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
        while True:
            reported = json.loads(
                self.run(["get", *names, "--namespace", self.namespace, "-o", "json"])
            )
            waiting = [
                label(item)
                for item in reported.get("items", [reported])
                if not is_running(item)
            ]
            if not waiting:
                return
            pods = self.listed("Pod")
            own = [pod for mark in marks for pod in current(pods, mark)]
            now = time.monotonic()
            if not any(stuck for _line, stuck in troubles(own)):
                stuck_since = None
            elif stuck_since is None:
                stuck_since = now
            if now - started >= timeout or (
                stuck_since is not None and now - stuck_since >= grace
            ):
                names, spent = ", ".join(waiting), int(now - started)
                lines = [f"{names} did not start within {spent} seconds"]
                lines += [line for line, _stuck in troubles(pods)]
                raise StackError("\n".join(lines))
            time.sleep(POLL_SECONDS)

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
    stack.check_owner()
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
    base, unmet = stack.without_settled(manifests["base"])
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
    kubectl = module.get_bin_path("kubectl", required=True, opt_dirs=["/usr/local/bin"])

    def run(arguments, data=None):
        code, output, error = module.run_command([kubectl, *arguments], data=data)
        if code:
            raise StackError(f"kubectl {arguments[0]}: {error.strip()}")
        return output

    params = module.params
    try:
        changed, deleted, unmet = deploy(
            Stack(run, params["namespace"], params["labels"]),
            json.loads(params["manifests"]),
            params["timeout"],
            params["grace"],
            params["recreate"],
        )
    except StackError as exc:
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
