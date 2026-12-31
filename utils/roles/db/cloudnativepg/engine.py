from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import SERVICE_LABEL, content_name, namespace_labels
from utils.kubernetes.policy import addresses, namespaces, role_policy
from utils.kubernetes.servers import tolerations
from utils.kubernetes.status import (
    ENGINE_LABEL,
    INSTANCE,
    INSTANCE_LABEL,
    RESTARTED,
    instances_on,
)
from utils.roles.db.cloudnativepg.objects import (
    API,
    labels_of,
    named,
    resources,
    tcp,
)
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

HOSTNAME = "kubernetes.io/hostname"
PROXY = "proxy"
PROXY_CONFIG = "haproxy.cfg"
PROXY_USER = 99
GUARD = "receiver-guard"
GUARD_FOLDER = "/guard"
GUARD_SCRIPT = "receiver_guard.sh"
GUARD_STATEMENT = "end_stuck_receiver.sql"
GUARD_PROGRAM = "end_receiver.sh"
SHARED_VOLUME = "scratch-data"
SHARED_FOLDER = "/controller"
SETTINGS_MARK = "infinito.nexus/settings"


def instances_service(name: str) -> str:
    """
    Args:
        name: the name of the cluster.

    Returns:
        The Service that answers with the address of every instance.
    """
    return f"{name}-instances"


def cluster(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: ``name``, ``image``, ``instances``, ``storage`` and
            ``storage_class`` of the cluster, its ``cpus``, ``mem_limit`` and
            ``mem_reservation``, the server settings as ``parameters``,
            ``node_loss_seconds`` until a pod leaves a silent server and
            ``lease_retry_seconds`` between two tries of an instance to become
            the writer. ``guard`` is what :func:`guard` asks for. A new
            ``operator_version`` brings the instances a new program, which they
            start with. ``held`` are the clusters that exist already,
            ``pods`` the pods beside them, and ``lost`` the servers that do not answer, as
            :func:`utils.roles.db.cloudnativepg.checks.lost_places` names them.

    Returns:
        The ``Cluster``. Each instance runs on a server of its own. A write is
        confirmed once a replica has it, waits when none is left, and only a
        replica that surely has every confirmed write becomes the writer. One
        that :func:`waits` for a lost server stays as it is.
    """
    _files, patch = guard(role, settings)
    found = named(
        role,
        API,
        "Cluster",
        settings["name"],
        spec={
            "instances": int(settings["instances"]),
            "imageName": settings["image"],
            "imagePullPolicy": "IfNotPresent",
            "enableSuperuserAccess": False,
            "primaryUpdateStrategy": "unsupervised",
            "primaryUpdateMethod": "switchover",
            "primaryLease": {
                "retryPeriodSeconds": int(settings["lease_retry_seconds"])
            },
            "affinity": {
                "enablePodAntiAffinity": True,
                "podAntiAffinityType": "required",
                "topologyKey": HOSTNAME,
                "tolerations": tolerations(settings["node_loss_seconds"]),
            },
            "postgresql": {
                "parameters": {
                    key: str(value) for key, value in settings["parameters"].items()
                },
                "pg_ident": ["local postgres all"],
                "synchronous": {
                    "method": "any",
                    "number": 1,
                    "dataDurability": "required",
                    "failoverQuorum": True,
                },
            },
            "bootstrap": {
                "initdb": {
                    "encoding": "UTF8",
                    "localeCollate": "C",
                    "localeCType": "C",
                }
            },
            "storage": {
                "size": str(to_bytes(settings["storage"])),
                "storageClass": settings["storage_class"],
            },
            "resources": resources(settings),
        },
    )
    notes = {"cnpg.io/podPatch": patch}
    found["metadata"]["annotations"] = notes
    renewing = {
        key: value
        for key, value in found["spec"].items()
        if key not in ("instances", "storage")
    }
    asked = json.dumps([renewing, patch, settings["operator_version"]], sort_keys=True)
    mark = content_name(settings["name"], {"settings": asked.encode()})
    notes[SETTINGS_MARK] = mark
    notes[RESTARTED] = restart(mark, settings["name"], settings["held"])
    for item in waits(settings):
        found["spec"] = item["spec"]
        found["metadata"]["annotations"] = _notes(item)
    return found


def _notes(item: Mapping[str, Any]) -> dict[str, str]:
    return item["metadata"].get("annotations") or {}


def waits(settings: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """
    Args:
        settings: ``name``, ``held``, ``pods`` and ``lost`` as :func:`cluster`
            takes them.

    Returns:
        The cluster of that name, when a server is lost, an instance is missing
        and every one on another server runs. The operator changes no instance
        until all of them run again, so new settings would keep every deploy
        waiting.
    """
    lost, found = settings["lost"], []
    for item in settings["held"] if lost else ():
        here, _away = instances_on(item, settings["pods"], lost)
        ready = (item.get("status") or {}).get("readyInstances", 0)
        is_short = len(here) <= ready < item["spec"]["instances"]
        if item["metadata"]["name"] == settings["name"] and is_short:
            found.append(item)
    return found


def held_back(role: str, settings: Mapping[str, Any]) -> list[str]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`cluster` takes.

    Returns:
        A line when the cluster does not get its new settings by this deploy.
    """
    asked = cluster(role, {**settings, "lost": []})
    return [
        f"the cluster {settings['name']} keeps its image and its settings until all "
        f"its instances run again. Deploy once more then"
        for item in waits(settings)
        if _notes(item).get(SETTINGS_MARK) != _notes(asked)[SETTINGS_MARK]
        or item["spec"]["instances"] != asked["spec"]["instances"]
        or not asked["spec"]["storage"].items() <= item["spec"]["storage"].items()
    ]


def restart(mark: str, name: str, held: Sequence[Mapping[str, Any]]) -> str:
    """
    Args:
        mark: what stands for the settings an instance has to start anew for.
        name: the name of the cluster.
        held: the clusters that exist already.

    Returns:
        The restart the cluster asks for. New settings ask for one, so the
        deploy sees when every instance runs with them. With the same ones the
        last restart stays, also one somebody made by hand.
    """
    for item in held:
        notes = _notes(item)
        if item["metadata"]["name"] == name and notes.get(SETTINGS_MARK) == mark:
            return notes.get(RESTARTED, mark)
    return mark


def guard(role: str, settings: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: the ``image`` of the engine and ``guard`` with the text of its
            ``script``, its ``statement`` and the ``program`` the server runs for
            it, ``connect_seconds``, ``interval_seconds``, ``cpus``,
            ``mem_limit`` and ``mem_reservation``.

    Returns:
        The files of the guard, and the change of the instance pods that adds it.
        A server that hangs still accepts a connection, and PostgreSQL has no
        limit for the answer that never comes. So the replica that is left would
        wait for the old writer, and the new one would confirm no write. The
        guard ends the receiver of such a replica, which then connects again.
    """
    own = settings["guard"]
    files = {
        GUARD_SCRIPT: own["script"],
        GUARD_STATEMENT: own["statement"],
        GUARD_PROGRAM: own["program"],
    }
    name = content_name(GUARD, {key: text.encode() for key, text in files.items()})
    container = {
        "name": GUARD,
        "image": settings["image"],
        "imagePullPolicy": "IfNotPresent",
        "command": ["/bin/sh", f"{GUARD_FOLDER}/{GUARD_SCRIPT}"],
        "env": [
            {"name": "PGHOST", "value": f"{SHARED_FOLDER}/run"},
            {"name": "CONNECT_SECONDS", "value": str(own["connect_seconds"])},
            {"name": "INTERVAL_SECONDS", "value": str(own["interval_seconds"])},
            {"name": "STATEMENT_FILE", "value": f"{GUARD_FOLDER}/{GUARD_STATEMENT}"},
            {"name": "PROGRAM_FILE", "value": f"{GUARD_FOLDER}/{GUARD_PROGRAM}"},
        ],
        "resources": resources(own),
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "readOnlyRootFilesystem": True,
            "runAsNonRoot": True,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "volumeMounts": [
            {"name": GUARD, "mountPath": GUARD_FOLDER, "readOnly": True},
            {"name": SHARED_VOLUME, "mountPath": SHARED_FOLDER, "readOnly": True},
        ],
    }
    additions = {
        "volumes": {"name": GUARD, "configMap": {"name": name}},
        "containers": container,
    }
    patch = [
        {"op": "add", "path": f"/spec/{field}/-", "value": value}
        for field, value in additions.items()
    ]
    return (
        named(role, "v1", "ConfigMap", name, data=files),
        json.dumps(patch, sort_keys=True),
    )


def entry(role: str, name: str, consumers: Sequence[str], port: int) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the policy.
        consumers: the namespaces that may use the engine.
        port: its port.

    Returns:
        The NetworkPolicy that lets them in to the proxy.
    """
    return role_policy(
        role,
        name,
        {"matchLabels": {SERVICE_LABEL: PROXY}},
        policyTypes=["Ingress"],
        ingress=[{"from": [namespaces(consumers)], "ports": tcp(port)}],
    )


def policies(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: ``name`` of the cluster, its ``port`` and ``status_port``, the
            roles that use it as ``consumers``, the role that runs it as
            ``operator``, the addresses of the servers and of the pods as
            ``closed_ranges``, the ``api_port`` and the ``dns_rule``.

    Returns:
        The NetworkPolicies. An app reaches the proxy on the port of the engine
        and nothing else here. Only the proxy, the operator and the instances
        among themselves reach an instance.
    """
    name, port, status = settings["name"], settings["port"], settings["status_port"]
    instances = {"matchLabels": {ENGINE_LABEL: name}}
    proxy = {"matchLabels": {SERVICE_LABEL: PROXY}}
    engine = [{"podSelector": instances}]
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
                {
                    "from": [*engine, {"podSelector": proxy}],
                    "ports": tcp(port, status),
                },
                {"from": [namespaces([settings["operator"]])], "ports": tcp(status)},
            ],
            egress=[
                {"to": engine, "ports": tcp(port, status)},
                {
                    "to": addresses(settings["closed_ranges"]),
                    "ports": tcp(settings["api_port"]),
                },
            ],
        ),
        role_policy(
            role,
            PROXY,
            proxy,
            policyTypes=["Egress"],
            egress=[{"to": engine, "ports": tcp(port, status)}],
        ),
    ]
    if settings["consumers"]:
        found.append(entry(role, "consumers", settings["consumers"], port))
    return found


def services(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: ``name`` of the cluster, its ``port`` and the name of the
            write endpoint as ``write_service``.

    Returns:
        The write endpoint, which leads an app to the proxy on its own server, or
        to another one while that server has none, and the Service the proxy finds
        the instances by. That one also names an instance that is not ready,
        because the proxy asks each of them itself.
    """
    port = settings["port"]
    return [
        named(
            role,
            "v1",
            "Service",
            settings["write_service"],
            spec={
                "selector": {SERVICE_LABEL: PROXY},
                "trafficDistribution": "PreferSameNode",
                "ports": [{"name": "postgres", "port": port, "targetPort": port}],
            },
        ),
        named(
            role,
            "v1",
            "Service",
            instances_service(settings["name"]),
            spec={
                "selector": {
                    ENGINE_LABEL: settings["name"],
                    INSTANCE_LABEL: INSTANCE,
                },
                "clusterIP": "None",
                "publishNotReadyAddresses": True,
                "ports": [{"name": "postgres", "port": port, "targetPort": port}],
            },
        ),
    ]


def proxy(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: the ``port`` of the engine and ``proxy`` with the ``image``,
            ``config``, ``ready_port``, ``drain_seconds``, ``cpus``,
            ``mem_limit`` and ``mem_reservation`` of the proxy.

    Returns:
        Its settings and the DaemonSet. A new one starts before the old one on
        its server ends, so an update leaves no server without a proxy. One that
        ends goes on for ``drain_seconds``, until no server leads a new
        connection to it: a first packet to a proxy that is gone is repeated to
        the same address for more than a minute, and nobody tells the app.
    """
    own = settings["proxy"]
    marks = {SERVICE_LABEL: PROXY}
    config = content_name(PROXY, {PROXY_CONFIG: own["config"].encode()})
    ready = {"httpGet": {"path": "/", "port": own["ready_port"]}}
    container = {
        "name": PROXY,
        "image": own["image"],
        "imagePullPolicy": "IfNotPresent",
        "args": ["haproxy", "-W", "-db", "-f", f"/etc/haproxy/{PROXY_CONFIG}"],
        "ports": [{"name": "postgres", "containerPort": settings["port"]}],
        "resources": resources(own),
        "readinessProbe": {**ready, "periodSeconds": 2, "failureThreshold": 2},
        "livenessProbe": {**ready, "periodSeconds": 10, "failureThreshold": 3},
        "lifecycle": {"preStop": {"sleep": {"seconds": own["drain_seconds"]}}},
        "terminationMessagePolicy": "FallbackToLogsOnError",
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "readOnlyRootFilesystem": True,
        },
        "volumeMounts": [
            {"name": "config", "mountPath": "/etc/haproxy", "readOnly": True}
        ],
    }
    return [
        named(role, "v1", "ConfigMap", config, data={PROXY_CONFIG: own["config"]}),
        named(
            role,
            "apps/v1",
            "DaemonSet",
            PROXY,
            spec={
                "selector": {"matchLabels": marks},
                "updateStrategy": {
                    "type": "RollingUpdate",
                    "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0},
                },
                "template": {
                    "metadata": {"labels": {**labels_of(role), **marks}},
                    "spec": {
                        "automountServiceAccountToken": False,
                        "enableServiceLinks": False,
                        "securityContext": {
                            "runAsNonRoot": True,
                            "runAsUser": PROXY_USER,
                            "runAsGroup": PROXY_USER,
                            "seccompProfile": {"type": "RuntimeDefault"},
                        },
                        "containers": [container],
                        "volumes": [{"name": "config", "configMap": {"name": config}}],
                    },
                },
            },
        ),
    ]


def engine_manifests(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`cluster`, :func:`policies`, :func:`services` and
            :func:`proxy` ask for.

    Returns:
        ``base`` and ``waves`` of the engine: the closed namespace first, then
        the instances, then the proxy that leads to them.
    """
    namespace = {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {"name": role, "labels": namespace_labels(role)},
    }
    config, workload = proxy(role, settings)
    guard_files, _patch = guard(role, settings)
    return {
        "base": [
            namespace,
            *policies(role, settings),
            *services(role, settings),
            config,
            guard_files,
        ],
        "waves": [[cluster(role, settings)], [workload]],
    }
