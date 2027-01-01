from __future__ import annotations

import json
from base64 import b64encode
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import SERVICE_LABEL, content_name, namespace_labels
from utils.kubernetes.policy import addresses, role_policy
from utils.kubernetes.servers import tolerations
from utils.kubernetes.status import NOWHERE, instances_on
from utils.roles.db.cluster.objects import (
    HOSTNAME,
    SETTINGS_MARK,
    labels_of,
    named,
    tcp,
)
from utils.roles.db.cluster.proxy import PROXY, entry, proxy, write_endpoint
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

DATA = "data"
INTERNAL_MARK = "infinito.nexus/internal"
POD_LABEL = "statefulset.kubernetes.io/pod-name"
WORKLOAD = "StatefulSet"


def instance_names(name: str, instances: int) -> list[str]:
    """
    Args:
        name: the name of the cluster.
        instances: how many instances it has.

    Returns:
        The name of each instance. Its pod and its Service have it, too.
    """
    return [f"{name}-{number}" for number in range(int(instances))]


def links(name: str, instances: int) -> str:
    """
    Args:
        name: the name of the cluster.
        instances: how many instances it has.

    Returns:
        The addresses of the Services of all instances, as the cluster writes
        them into the environment of a pod. No instance needs the name service
        for them: it may run on the server that is lost.
    """
    return " ".join(
        f"$({item.upper().replace('-', '_')}_SERVICE_HOST)"
        for item in instance_names(name, instances)
    )


def held_file(role: str, kind: str, name: str, files: Mapping[str, str]) -> Any:
    """
    Args:
        role: the role id, which is also the namespace.
        kind: ``Secret`` or ``ConfigMap``.
        name: what the files are for.
        files: their text by their names.

    Returns:
        The object that holds them. Its name follows the content, so new files
        start new pods.
    """
    raw = {key: text.encode() for key, text in files.items()}
    data = (
        {key: b64encode(text).decode() for key, text in raw.items()}
        if kind == "Secret"
        else dict(files)
    )
    return named(role, "v1", kind, content_name(name, raw), data=data)


def _notes(item: Mapping[str, Any]) -> dict[str, str]:
    return item["metadata"].get("annotations") or {}


def _own(settings: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [
        item
        for item in settings["held"]
        if item["kind"] == WORKLOAD and item["metadata"]["name"] == settings["name"]
    ]


def _pods(settings: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [item for item in settings["held"] if item["kind"] == "Pod"]


def _inside(settings: Mapping[str, Any]) -> str:
    """
    Returns:
        The mark of the passwords the instances use among themselves.
    """
    words = {key: str(text).encode() for key, text in settings["internal"].items()}
    return content_name("internal", words)


def waits(settings: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """
    Args:
        settings: ``name`` and ``internal`` of :func:`workload`, and as
            ``held`` the StatefulSets and the pods that exist already, and as
            ``lost`` the servers that do not answer.

    Returns:
        The StatefulSet of that name, when an instance is on a lost server and
        every other one runs. Kubernetes renews an instance only while all
        others run, so new settings would keep every deploy waiting. With new
        passwords among the instances it waits in any case, because all of them
        have to end together then, and the lost one cannot.
    """
    lost, found = settings["lost"], []
    for item in _own(settings) if lost else ():
        here, away = instances_on(item, _pods(settings), {*lost, NOWHERE})
        ready = (item.get("status") or {}).get("readyReplicas", 0)
        changed = _notes(item).get(INTERNAL_MARK) != _inside(settings)
        if here and away and (changed or len(here) <= ready):
            found.append(item)
    return found


def workload(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: ``name``, ``instances``, ``storage`` and ``storage_class`` of
            the cluster, the ``user`` as ``uid:gid``, ``node_loss_seconds`` until
            a pod leaves a silent server, ``grace_seconds`` an instance has to
            end, and ``pod`` with its ``containers``, its ``volumes`` and the
            ``serviceAccountName``, which is empty for an instance that does not
            ask the cluster, and ``sysctls`` it sets for its own network, or
            none. ``internal`` are the passwords the instances use
            among themselves. ``held`` and ``lost`` are what :func:`waits` takes.

    Returns:
        The StatefulSet. Each instance runs on a server of its own. All start at
        once, because after a loss of all servers none can wait for another one.
        One that :func:`waits` for a lost server stays as it is.
    """
    name, pod = settings["name"], settings["pod"]
    marks = {SERVICE_LABEL: name}
    uid, _, gid = str(settings["user"]).partition(":")
    account = pod["serviceAccountName"]
    sysctls = [{"name": key, "value": text} for key, text in pod["sysctls"].items()]
    template = {
        "metadata": {"labels": {**labels_of(role), **marks}},
        "spec": {
            "automountServiceAccountToken": bool(account),
            **({"serviceAccountName": account} if account else {}),
            "enableServiceLinks": True,
            "terminationGracePeriodSeconds": int(settings["grace_seconds"]),
            "tolerations": tolerations(settings["node_loss_seconds"]),
            "affinity": {
                "podAntiAffinity": {
                    "requiredDuringSchedulingIgnoredDuringExecution": [
                        {
                            "labelSelector": {"matchLabels": marks},
                            "topologyKey": HOSTNAME,
                        }
                    ]
                }
            },
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": int(uid),
                "runAsGroup": int(gid),
                "fsGroup": int(gid),
                "fsGroupChangePolicy": "OnRootMismatch",
                "seccompProfile": {"type": "RuntimeDefault"},
                **({"sysctls": sysctls} if sysctls else {}),
            },
            "containers": list(pod["containers"]),
            "volumes": list(pod["volumes"]),
        },
    }
    spec = {
        "serviceName": name,
        "replicas": int(settings["instances"]),
        "podManagementPolicy": "Parallel",
        "updateStrategy": {"type": "RollingUpdate"},
        "selector": {"matchLabels": marks},
        "template": template,
        "volumeClaimTemplates": [
            {
                "metadata": {"name": DATA, "labels": {**labels_of(role), **marks}},
                "spec": {
                    "accessModes": ["ReadWriteOnce"],
                    "storageClassName": settings["storage_class"],
                    "resources": {
                        "requests": {"storage": str(to_bytes(settings["storage"]))}
                    },
                },
            }
        ],
    }
    found = named(role, "apps/v1", WORKLOAD, name, spec=spec)
    asked = json.dumps(spec, sort_keys=True).encode()
    found["metadata"]["annotations"] = {
        SETTINGS_MARK: content_name(name, {"settings": asked}),
        INTERNAL_MARK: _inside(settings),
    }
    for item in waits(settings):
        found["spec"] = item["spec"]
        found["metadata"]["annotations"] = {
            key: _notes(item)[key] for key in (SETTINGS_MARK, INTERNAL_MARK)
        }
    return found


def held_back(role: str, settings: Mapping[str, Any]) -> list[str]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`workload` takes.

    Returns:
        A line when the cluster does not get its new settings by this deploy.
    """
    asked = _notes(workload(role, {**settings, "lost": []}))
    return [
        f"the cluster {settings['name']} keeps its image and its settings until all "
        f"its instances run again. Deploy once more then"
        for item in waits(settings)
        if _notes(item).get(SETTINGS_MARK) != asked[SETTINGS_MARK]
    ]


def is_outdated_inside(settings: Mapping[str, Any]) -> bool:
    """
    Args:
        settings: what :func:`workload` takes.

    Returns:
        Whether the instances that run use other passwords among themselves than
        the settings name. One after the other could not join the rest again, so
        all of them have to start anew together.
    """
    gone = {*settings["lost"], NOWHERE}
    return not waits(settings) and any(
        _notes(item).get(INTERNAL_MARK) != _inside(settings)
        and instances_on(item, _pods(settings), gone)[0]
        for item in _own(settings)
    )


def held_door(
    role: str, settings: Mapping[str, Any], door: dict[str, Any]
) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`workload` takes, with the DaemonSets in ``held``.
        door: the proxy that leads to the instances.

    Returns:
        The proxy as it has to run beside the instances. While they wait for a
        lost server, it waits with them: with a new password for its look at the
        instances it would find no writer.
    """
    if held_back(role, settings):
        for item in settings["held"]:
            same = item["metadata"]["name"] == door["metadata"]["name"]
            if same and item["kind"] == door["kind"]:
                return {**door, "spec": item["spec"]}
    return door


def held_volumes(held: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """
    Args:
        held: the StatefulSets and the pods that exist already.

    Returns:
        Each StatefulSet with the ``storage`` of its volumes, as
        :func:`utils.roles.db.cluster.checks.volume_gaps` takes it.
    """
    found = []
    for item in held:
        if item["kind"] == WORKLOAD:
            (claim,) = item["spec"]["volumeClaimTemplates"]
            storage = {
                "size": claim["spec"]["resources"]["requests"]["storage"],
                "storageClass": claim["spec"]["storageClassName"],
            }
            found.append({"metadata": item["metadata"], "spec": {"storage": storage}})
    return found


def ready_instances(held: Sequence[Mapping[str, Any]], name: str) -> int:
    """
    Args:
        held: the StatefulSets and the pods that exist already.
        name: the name of the cluster.

    Returns:
        How many of its instances are ready.
    """
    return sum(
        int((item.get("status") or {}).get("readyReplicas") or 0)
        for item in _own({"held": held, "name": name})
    )


def held_images(held: Sequence[Mapping[str, Any]], container: str) -> list[str]:
    """
    Args:
        held: the StatefulSets and the pods that exist already.
        container: the name of the container that runs the engine.

    Returns:
        The image each StatefulSet runs the engine with.
    """
    return [
        own["image"]
        for item in held
        if item["kind"] == WORKLOAD
        for own in item["spec"]["template"]["spec"]["containers"]
        if own["name"] == container
    ]


def services(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: ``name`` and ``instances`` of the cluster, the ports of an
            instance by their names as ``instance_ports``, and what
            :func:`utils.roles.db.cluster.proxy.write_endpoint` takes.

    Returns:
        The write endpoint and one Service per instance. Its address stays when
        the pod starts anew, and it also leads to one that is not ready, because
        the others and the proxy ask each instance themselves.
    """
    ports = [
        {"name": name, "port": port, "targetPort": port}
        for name, port in settings["instance_ports"].items()
    ]
    return [
        write_endpoint(role, settings),
        *(
            named(
                role,
                "v1",
                "Service",
                name,
                spec={
                    "selector": {POD_LABEL: name},
                    "publishNotReadyAddresses": True,
                    "ports": ports,
                },
            )
            for name in instance_names(settings["name"], settings["instances"])
        ),
    ]


def policies(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: ``name`` of the cluster, its ``port``, the ports of an instance
            by their names as ``instance_ports``, those of them the proxy uses as
            ``proxy_ports``, the roles that use the engine as ``consumers``, the
            ``dns_rule``, and for an engine that asks the cluster the addresses of
            the servers as ``closed_ranges`` with the ``api_port``, which is 0
            for one that does not.

    Returns:
        The NetworkPolicies. An app reaches the proxy on the port of the engine
        and nothing else here. Only the proxy and the instances among themselves
        reach an instance.
    """
    inside = tcp(*settings["instance_ports"].values())
    asked = tcp(*settings["proxy_ports"])
    instances = {"matchLabels": {SERVICE_LABEL: settings["name"]}}
    door = {"matchLabels": {SERVICE_LABEL: PROXY}}
    engine = [{"podSelector": instances}]
    api = (
        [
            {
                "to": addresses(settings["closed_ranges"]),
                "ports": tcp(settings["api_port"]),
            }
        ]
        if settings["api_port"]
        else []
    )
    found = [
        role_policy(
            role,
            "closed",
            {},
            policyTypes=["Ingress", "Egress"],
            egress=[dict(settings["dns_rule"])],
        ),
        role_policy(
            role,
            "instances",
            instances,
            policyTypes=["Ingress", "Egress"],
            ingress=[
                {"from": engine, "ports": inside},
                {"from": [{"podSelector": door}], "ports": asked},
            ],
            egress=[{"to": engine, "ports": inside}, *api],
        ),
        role_policy(
            role,
            PROXY,
            door,
            policyTypes=["Egress"],
            egress=[{"to": engine, "ports": asked}],
        ),
    ]
    if settings["consumers"]:
        found.append(entry(role, "consumers", settings["consumers"], settings["port"]))
    return found


def budget(role: str, name: str) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the cluster.

    Returns:
        The PodDisruptionBudget. While one instance is missing, Kubernetes
        refuses to empty the server of another one.
    """
    return named(
        role,
        "policy/v1",
        "PodDisruptionBudget",
        name,
        spec={"maxUnavailable": 1, "selector": {"matchLabels": {SERVICE_LABEL: name}}},
    )


def engine_manifests(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`workload`, :func:`policies`, :func:`services` and
            :func:`utils.roles.db.cluster.proxy.proxy` ask for, and in ``pod`` the
            objects the instances mount or need as ``objects``.

    Returns:
        ``base`` and ``waves`` of the engine: the closed namespace first, then
        the instances, then the proxy that leads to them.
    """
    namespace = {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {"name": role, "labels": namespace_labels(role)},
    }
    config, door = proxy(role, settings)
    return {
        "base": [
            namespace,
            *policies(role, settings),
            *services(role, settings),
            budget(role, settings["name"]),
            config,
            *settings["pod"]["objects"],
        ],
        "waves": [[workload(role, settings)], [held_door(role, settings, door)]],
    }
