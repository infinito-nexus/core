from __future__ import annotations

from base64 import b64encode
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import SERVICE_LABEL, content_name
from utils.kubernetes.policy import namespaces, role_policy
from utils.roles.db.cluster.objects import (
    confined,
    labels_of,
    named,
    resources,
    tcp,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

PROXY = "proxy"
PROXY_CONFIG = "haproxy.cfg"
PROXY_USER = 99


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


def write_endpoint(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: the ``port`` of the engine, its name as ``port_name``, and the
            name of the write endpoint as ``write_service``.

    Returns:
        The write endpoint, which leads an app to the proxy on its own server, or
        to another one while that server has none.
    """
    port = settings["port"]
    return named(
        role,
        "v1",
        "Service",
        settings["write_service"],
        spec={
            "selector": {SERVICE_LABEL: PROXY},
            "trafficDistribution": "PreferSameNode",
            "ports": [
                {"name": settings["port_name"], "port": port, "targetPort": port}
            ],
        },
    )


def proxy(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: the ``port`` of the engine with its name as ``port_name``, and
            ``proxy`` with the ``image``, ``config``, ``ready_port``,
            ``drain_seconds``, ``cpus``, ``mem_limit`` and ``mem_reservation`` of
            the proxy, and whether its config holds a password as ``is_secret``.

    Returns:
        Its settings and the DaemonSet. A new one starts before the old one on
        its server ends, so an update leaves no server without a proxy. One that
        ends goes on for ``drain_seconds``, until no server leads a new
        connection to it: a first packet to a proxy that is gone is repeated to
        the same address for more than a minute, and nobody tells the app.
    """
    own = settings["proxy"]
    marks = {SERVICE_LABEL: PROXY}
    text = own["config"].encode()
    config = content_name(PROXY, {PROXY_CONFIG: text})
    if own["is_secret"]:
        held = {PROXY_CONFIG: b64encode(text).decode()}
        file = named(role, "v1", "Secret", config, data=held)
        source = {"secret": {"secretName": config}}
    else:
        file = named(
            role, "v1", "ConfigMap", config, data={PROXY_CONFIG: own["config"]}
        )
        source = {"configMap": {"name": config}}
    ready = {"httpGet": {"path": "/", "port": own["ready_port"]}}
    container = {
        "name": PROXY,
        "image": own["image"],
        "imagePullPolicy": "IfNotPresent",
        "args": ["haproxy", "-W", "-db", "-f", f"/etc/haproxy/{PROXY_CONFIG}"],
        "ports": [{"name": settings["port_name"], "containerPort": settings["port"]}],
        "resources": resources(own),
        "readinessProbe": {**ready, "periodSeconds": 2, "failureThreshold": 2},
        "livenessProbe": {**ready, "periodSeconds": 10, "failureThreshold": 3},
        "lifecycle": {"preStop": {"sleep": {"seconds": own["drain_seconds"]}}},
        "terminationMessagePolicy": "FallbackToLogsOnError",
        "securityContext": confined(),
        "volumeMounts": [
            {"name": "config", "mountPath": "/etc/haproxy", "readOnly": True}
        ],
    }
    return [
        file,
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
                        "volumes": [{"name": "config", **source}],
                    },
                },
            },
        ),
    ]
