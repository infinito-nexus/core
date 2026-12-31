"""Read what a cluster lacks for a deploy: version, namespaces, rights, storage.

The module changes nothing. ``kubernetes_probe`` tries what cannot be read.

Args:
    kubeconfig: path of the access file of the deploy account.
    namespaces: the namespaces of the roles this inventory deploys, each with
        every label it needs.
    check_namespace: the namespace of the test objects.
    minimum_version: the oldest version that works, as ``major.minor``.
    storage_classes: the StorageClass per kind of volume. An empty name asks for
        the default class of the cluster.
    runtimes: the roles per RuntimeClass their pods start in.
    push_error: why the push to the registry failed, empty when it did not.
    pids_limit: how many processes an app may need in one pod.

Returns:
    missing: a line for everything the cluster lacks. The caller decides what
        follows.
    notes: a line for everything the module cannot confirm.
    usable: whether the test objects may be created.
"""

import json

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.kubernetes.cluster import (
    ENFORCE_LABEL,
    RESTRICTED,
    ClusterError,
    caller,
    default_class,
)

ARGUMENT_SPEC = {
    "kubeconfig": {"type": "path", "required": True},
    "namespaces": {"type": "dict", "required": True},
    "check_namespace": {"type": "str", "required": True},
    "minimum_version": {"type": "str", "required": True},
    "storage_classes": {"type": "dict", "required": True},
    "runtimes": {"type": "dict", "required": True},
    "push_error": {"type": "str", "required": True},
    "pids_limit": {"type": "int", "required": True},
}

READ = ("get", "list", "watch")
CHANGE = (*READ, "create", "patch", "delete")
KEEP = (*READ, "create", "patch")
RUNTIME_CLASSES = ("node.k8s.io", "runtimeclasses")
STORAGE_CLASSES = ("storage.k8s.io", "storageclasses")
WHOLE_CLUSTER = (RUNTIME_CLASSES, STORAGE_CLASSES)
RIGHTS = {
    ("", "namespaces"): ("get",),
    ("", "persistentvolumeclaims"): KEEP,
    ("", "pods"): READ,
    ("", "pods/exec"): ("get", "create"),
    ("", "pods/log"): ("get",),
    ("", "secrets"): CHANGE,
    ("", "services"): CHANGE,
    ("apps", "daemonsets"): CHANGE,
    ("apps", "deployments"): CHANGE,
    ("apps", "statefulsets"): CHANGE,
    ("batch", "jobs"): CHANGE,
    ("networking.k8s.io", "networkpolicies"): CHANGE,
    RUNTIME_CLASSES: ("get",),
    STORAGE_CLASSES: ("get", "list"),
}
CHECK_RIGHTS = {**RIGHTS, ("", "pods"): (*READ, "create")}
TOO_MUCH = {
    ("", "nodes/proxy"): ("get", "create"),
    ("", "secrets"): ("get", "list"),
}
SYSTEM_NAMESPACE = "kube-system"
CHECK_FILE, NAMESPACES_FILE = "rights.yaml", "namespaces.yaml"


def release(version):
    """
    Args:
        version: a version such as ``v1.37.4+k3s1`` or ``1.35``.

    Returns:
        Its major and minor number.
    """
    major, minor = version.removeprefix("v").split(".")[:2]
    return int(major), int("".join(char for char in minor if char.isdigit()))


def covers(rule, group, resource, verb, name):
    """
    Args:
        rule: one entry of ``resourceRules`` as the cluster reports it.
        group: the API group.
        resource: the resource, with its subresource if any.
        verb: the verb.
        name: the object the right is needed for, None for every object.

    Returns:
        Whether the rule grants the verb.
    """
    return all(
        wanted in granted or "*" in granted
        for wanted, granted in (
            (group, rule.get("apiGroups") or []),
            (resource, rule.get("resources") or []),
            (verb, rule.get("verbs") or []),
        )
    ) and (not rule.get("resourceNames") or name in rule["resourceNames"])


class Account:
    """The rights of the account the access file belongs to.

    Args:
        run: calls kubectl with arguments and optional stdin, returns its
            output and raises ``ClusterError`` when it fails.
    """

    def __init__(self, run):
        self.run = run

    def review(self, kind, spec):
        document = {"apiVersion": "authorization.k8s.io/v1", "kind": kind, "spec": spec}
        text = self.run(
            ["create", "--validate=false", "-o", "json", "-f", "-"],
            json.dumps(document),
        )
        return json.loads(text)["status"]

    def allowed(self, namespace, group, resource, verb):
        name, _, part = resource.partition("/")
        attributes = {
            "namespace": namespace,
            "group": group,
            "resource": name,
            "subresource": part,
            "verb": verb,
        }
        return self.review(
            "SelfSubjectAccessReview", {"resourceAttributes": attributes}
        ).get("allowed", False)

    def held(self, namespace, rights):
        """
        Args:
            namespace: where the rights count.
            rights: the verbs per group and resource.

        Returns:
            Whether the account holds each one, by group, resource and verb. A
            cluster that asks another service for rights may list only a part
            of them, so those it does not list are asked for one by one.
        """
        status = self.review("SelfSubjectRulesReview", {"namespace": namespace})
        rules, partial = status.get("resourceRules") or [], status.get("incomplete")
        found = {}
        for (group, resource), verbs in rights.items():
            name = namespace if resource == "namespaces" else None
            for verb in verbs:
                listed = any(
                    covers(rule, group, resource, verb, name) for rule in rules
                )
                found[group, resource, verb] = listed or bool(
                    partial and self.allowed(namespace, group, resource, verb)
                )
        return found


def is_stranger(held):
    """
    Args:
        held: whether the account holds each right, from ``Account.held``.

    Returns:
        Whether it holds none in the namespace itself. The rights to read the
        classes of storage and runtimes count for the whole cluster.
    """
    return not any(
        granted
        for (group, resource, _verb), granted in held.items()
        if (group, resource) not in WHOLE_CLUSTER
    )


def lacks(held):
    """
    Args:
        held: whether the account holds each right, from ``Account.held``.

    Returns:
        The missing verbs per resource, each as one phrase.
    """
    gaps = {}
    for (group, resource, verb), granted in held.items():
        if not granted:
            gaps.setdefault(f"{resource}.{group}".rstrip("."), []).append(verb)
    return [f"{', '.join(verbs)} {resource}" for resource, verbs in gaps.items()]


def classes(run, wanted):
    """
    Args:
        run: calls kubectl.
        wanted: the StorageClass per kind of volume.

    Returns:
        A line per kind of volume without a class.
    """
    items = json.loads(run(["get", "storageclass", "-o", "json"]))["items"]
    names = {item["metadata"]["name"] for item in items}
    lines = []
    for kind, name in sorted(wanted.items()):
        if name and name not in names:
            known = ", ".join(sorted(names)) or "none"
            lines.append(
                f"storage: KUBERNETES_STORAGE_CLASSES names the class {name!r} for "
                f"{kind} volumes, which does not exist; the cluster has: {known}"
            )
        elif not name and default_class(items) is None:
            lines.append(
                f"storage: KUBERNETES_STORAGE_CLASSES names no class for {kind} "
                "volumes, and the cluster has no default class"
            )
    return lines


def sandboxes(run, wanted):
    """
    Args:
        run: calls kubectl.
        wanted: the roles per RuntimeClass their pods start in.

    Returns:
        A line per RuntimeClass the cluster does not have.
    """
    return [
        f"runtime: {', '.join(sorted(roles))} may only start in a sandbox, and the "
        f"cluster has no RuntimeClass {name!r}"
        for name, roles in sorted(wanted.items())
        if not run(["get", "runtimeclass", name, "--ignore-not-found", "-o", "name"])
    ]


def prepared(run, account, namespaces, check_namespace):
    """
    Args:
        run: calls kubectl.
        account: the rights of the deploy account.
        namespaces: the labels each namespace of a role needs, by its name.
        check_namespace: the namespace of the check.

    Returns:
        A line per namespace that is not ready for the deploy, and whether the
        test objects may be created.
    """
    lines, usable = [], True
    wanted = {check_namespace: {ENFORCE_LABEL: RESTRICTED}, **namespaces}
    for name, labels in wanted.items():
        is_check = name == check_namespace
        source = CHECK_FILE if is_check else NAMESPACES_FILE
        try:
            held = account.held(name, CHECK_RIGHTS if is_check else RIGHTS)
        except ClusterError as exc:
            lines.append(f"rights: those in the namespace {name!r} stay unknown: {exc}")
            usable = usable and not is_check
            continue
        if is_stranger(held):
            lines.append(
                f"namespace: {name!r} does not exist, or the deploy account holds no "
                f"right in it; apply {source}"
            )
            usable = usable and not is_check
            continue
        lacking = lacks(held)
        if lacking:
            lines.append(
                f"rights: in the namespace {name!r} the deploy account may not "
                f"{'; '.join(lacking)}; apply {CHECK_FILE} again"
            )
        if any(item.endswith(" namespaces") for item in lacking):
            usable = usable and not is_check
            continue
        if is_check and lacking:
            usable = False
        text = run(["get", "namespace", name, "--ignore-not-found", "-o", "json"])
        if not text.strip():
            lines.append(f"namespace: {name!r} does not exist; apply {source}")
            usable = usable and not is_check
            continue
        carried = json.loads(text)["metadata"].get("labels") or {}
        gaps = [
            f"{label}={value} (it has {carried.get(label) or 'none'})"
            for label, value in labels.items()
            if carried.get(label) != value
        ]
        if gaps:
            lines.append(
                f"labels: the namespace {name!r} needs {', '.join(gaps)}; "
                f"apply {source} again"
            )
    return lines, usable


def excess(account):
    """
    Args:
        account: the rights of the deploy account.

    Returns:
        A line for each right the deploy account should not have.
    """
    try:
        held = account.held(SYSTEM_NAMESPACE, TOO_MUCH)
    except ClusterError as exc:
        return [f"The check cannot tell whether the account has too many rights: {exc}"]
    return [
        f"The deploy account may {verb} {resource} in {SYSTEM_NAMESPACE}. The deploy "
        "does not need this right, take it away."
        for (_group, resource, verb), granted in held.items()
        if granted
    ]


def check(run, params):
    """
    Args:
        run: calls kubectl.
        params: the arguments of the module.

    Returns:
        ``missing``, ``notes`` and ``usable`` as the module returns them.
    """
    server = json.loads(run(["version", "-o", "json"]))["serverVersion"]["gitVersion"]
    missing = []
    if release(server) < release(params["minimum_version"]):
        missing.append(
            f"version: the cluster runs {server}, it needs "
            f"{params['minimum_version']} or newer"
        )
    account = Account(run)
    lines, usable = prepared(
        run, account, params["namespaces"], params["check_namespace"]
    )
    missing += lines
    try:
        missing += classes(run, params["storage_classes"])
    except ClusterError as exc:
        missing.append(f"storage: the classes cannot be read: {exc}")
    try:
        missing += sandboxes(run, params["runtimes"])
    except ClusterError as exc:
        missing.append(f"runtime: the runtime classes cannot be read: {exc}")
    if params["push_error"]:
        missing.append(
            "registry: it takes no push, look at KUBERNETES_REGISTRY and "
            f"registry_push: {params['push_error']}"
        )
    if not usable:
        missing.append(
            "not tried: network policies, names, the way in from outside, the pull "
            "from the registry and Pod Security, because the namespace "
            f"{params['check_namespace']!r} is not ready"
        )
    limit = (
        "The check cannot confirm the limit of processes per pod, the API does not "
        f"show it. Apps need up to {params['pids_limit']}. Ask the administrator of "
        "the cluster for the value of podPidsLimit."
    )
    notes = [limit, *excess(account)]
    return {"missing": missing, "notes": notes, "usable": usable}


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=False)
    params = module.params

    try:
        found = check(caller(module, params["kubeconfig"]), params)
    except ClusterError as exc:
        module.fail_json(msg=f"The check of the cluster stopped: {exc}")
    for line in found["notes"]:
        module.warn(line)
    module.exit_json(changed=False, **found)


if __name__ == "__main__":
    main()
