"""Translate a role's Compose model into Kubernetes manifests.

Knows Compose and Kubernetes, and no role by name. A key without a translation
fails the render with the role, the service and the key, so nothing a role asks
for is dropped without notice.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import TYPE_CHECKING, Any

from utils.kubernetes.cluster import BASELINE, RESTRICTED
from utils.kubernetes.compose import pairs
from utils.kubernetes.container import Container
from utils.kubernetes.errors import RenderError
from utils.kubernetes.keys import (
    WITHOUT_EFFECT,
    check_keys,
    check_volumes,
    without_effect,
)
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    REPLICATED,
    ROLE_LABEL,
    SERVICE_LABEL,
    Context,
    Reach,
    Rendered,
    dns_label,
    is_one_shot,
    namespace_labels,
    order,
    seconds,
)
from utils.kubernetes.policy import Attached, network_policies
from utils.kubernetes.rights import exception_policy
from utils.kubernetes.steps import await_rules
from utils.kubernetes.storage import fill_volumes
from utils.networks.kubernetes import CONSUMERS, PROVIDER, READER
from utils.networks.metrics import Reader

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

_MODES = ("replicated", "global")
_ONE_AFTER_THE_OTHER = {
    "type": "RollingUpdate",
    "rollingUpdate": {"maxSurge": 0, "maxUnavailable": 1},
}
_BESIDE_THE_OLD_ONE = {
    "type": "RollingUpdate",
    "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0},
}
_FROM_OUTSIDE = {"type": "LoadBalancer", "externalTrafficPolicy": "Local"}
_STILL_ANSWERS = {"preStop": {"sleep": {"seconds": 10}}}
_FIRST_FREE_PORT = "net.ipv4.ip_unprivileged_port_start"
_SAFE_SYSCTLS = frozenset(
    {
        "kernel.shm_rmid_forced",
        "net.ipv4.ip_local_port_range",
        "net.ipv4.ip_local_reserved_ports",
        _FIRST_FREE_PORT,
        "net.ipv4.ping_group_range",
        "net.ipv4.tcp_fin_timeout",
        "net.ipv4.tcp_keepalive_intvl",
        "net.ipv4.tcp_keepalive_probes",
        "net.ipv4.tcp_keepalive_time",
        "net.ipv4.tcp_syncookies",
    }
)


def _opened(ports: Iterable[tuple[int, str]]) -> dict[str, Any]:
    return {
        "ports": [
            {
                "name": f"{protocol.lower()}-{port}",
                "port": port,
                "targetPort": port,
                "protocol": protocol,
            }
            for port, protocol in ports
        ]
    }


class _Role(Container):
    """Adds the workloads, their Services and the namespace."""

    def pod(
        self, name: str, label: str, service: Mapping[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        file_volumes, file_mounts, group = self.files(name, service)
        volumes, mounts, exclusive = self.storage(name, service)
        if group is None and (mounts or file_mounts):
            group = self.volume_group(name, service)
        container: dict[str, Any] = {
            "name": label,
            "image": service["image"],
            "resources": self.resources(name, service),
            **self.environment(name, label, service),
            **self.probes(name, service),
        }
        if service.get("entrypoint") is not None:
            container["command"] = self.argv(service["entrypoint"])
        if service.get("command") is not None:
            container["args"] = self.argv(service["command"])
        if service.get("working_dir"):
            container["workingDir"] = service["working_dir"]
        container["securityContext"] = self.security(name, service)
        if mounts or file_mounts:
            container["volumeMounts"] = [*mounts, *file_mounts]

        spec: dict[str, Any] = {
            "containers": [container],
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "tolerations": [
                {
                    "key": f"node.kubernetes.io/{state}",
                    "operator": "Exists",
                    "effect": "NoExecute",
                    "tolerationSeconds": self.context.node_loss_seconds,
                }
                for state in ("not-ready", "unreachable")
            ],
        }
        if self.context.pull_secret:
            spec["imagePullSecrets"] = [{"name": self.context.pull_secret}]
        if volumes or file_volumes:
            unique = {item["name"]: item for item in [*volumes, *file_volumes]}
            spec["volumes"] = list(unique.values())
        waiter = self.context.waiter_image
        steps = [
            *([await_rules(waiter)] if waiter else ()),
            *fill_volumes(container, volumes, self.rights(name).filled),
        ]
        if steps:
            spec["initContainers"] = steps
        pod_security: dict[str, Any] = {"seccompProfile": {"type": "RuntimeDefault"}}
        if group is not None:
            pod_security["fsGroup"] = group
            pod_security["fsGroupChangePolicy"] = "OnRootMismatch"
        if service.get("group_add"):
            if not all(str(item).isdigit() for item in service["group_add"]):
                raise self.fail(name, "group_add", "every group must be numeric")
            pod_security["supplementalGroups"] = [
                int(item) for item in service["group_add"]
            ]
        settings = {
            key: value
            for key, value in pairs(
                service.get("sysctls"), "=", f"{self.role}: {name}: sysctls"
            ).items()
            if f"sysctls.{key}" not in WITHOUT_EFFECT
        }
        low = [port for port, _protocol in self.ports(name, service) if port < 1024]
        if low and container["securityContext"]["runAsUser"] != 0:
            settings.setdefault(_FIRST_FREE_PORT, min(low))
        if settings:
            for key in settings.keys() - _SAFE_SYSCTLS:
                raise self.fail(name, "sysctls", f"{key} needs a declared exception")
            pod_security["sysctls"] = [
                {"name": key, "value": str(value)} for key, value in settings.items()
            ]
        spec["securityContext"] = pod_security
        if service.get("hostname"):
            spec["hostname"] = dns_label(
                str(service["hostname"]).partition(".")[0], f"{self.role}: hostname"
            )
        if service.get("init"):
            spec["shareProcessNamespace"] = True
        if service.get("stop_signal") not in (None, "SIGTERM"):
            raise self.fail(
                name, "stop_signal", f"{service['stop_signal']} needs an exception"
            )
        if service.get("stop_grace_period") is not None:
            spec["terminationGracePeriodSeconds"] = math.ceil(
                seconds(service["stop_grace_period"])
            )
        aliases: dict[str, list[str]] = {}
        hosts = pairs(service.get("extra_hosts"), ":", f"{self.role}: extra_hosts")
        for host, address in hosts.items():
            if address == "host-gateway":
                raise self.fail(
                    name, "extra_hosts", f"{host!r} points at the Docker host"
                )
            aliases.setdefault(str(address), []).append(host)
        if aliases:
            spec["hostAliases"] = [
                {"ip": address, "hostnames": names}
                for address, names in aliases.items()
            ]
        labels = self.metadata(label, label)["labels"]
        template = {"metadata": {"labels": labels}, "spec": spec}
        return template, exclusive

    def role_networks(self) -> frozenset[str]:
        """
        Returns:
            The roles whose network this role joins or shares.

        Raises:
            RenderError: another network leads out of the role, or keeps one of
                its services apart from the others.
        """
        found = set()
        for network, entry in (self.model.get("networks") or {}).items():
            marks = set(entry or ())
            if {CONSUMERS, PROVIDER} & marks:
                found.add(network)
            elif marks - ({READER} if network == "default" else set()) or any(
                network in attached and "default" not in attached
                for attached in (
                    service.get("networks") or () for service in self.services.values()
                )
            ):
                raise RenderError(
                    f"{self.role}: network {network!r} is written by hand, and no "
                    "NetworkPolicy stands for it yet"
                )
        return frozenset(found)

    def own_pods(self, label: str) -> dict[str, str]:
        return {ROLE_LABEL: self.role, SERVICE_LABEL: label}

    def workload(self, name: str) -> dict[str, Any]:
        service = self.services[name]
        check_keys(self.role, name, service, self.context.pids_limit)
        if not service.get("image"):
            raise self.fail(name, "image", "is missing")
        label = dns_label(name, self.role)
        template, exclusive = self.pod(name, label, service)
        deploy = service.get("deploy") or {}
        replicas, mode = int(deploy.get("replicas", 1)), deploy.get("mode", _MODES[0])
        if mode not in _MODES:
            raise self.fail(name, "deploy.mode", f"{mode!r} has no translation")
        everywhere = mode == "global"
        if everywhere and (exclusive or is_one_shot(name, self.services)):
            raise self.fail(
                name,
                "deploy.mode",
                "one copy per server needs a service that runs on and has no volume "
                f"of class {REPLICATED!r}",
            )
        if is_one_shot(name, self.services):
            template["spec"]["restartPolicy"] = "OnFailure"
            identity = hashlib.sha256(
                json.dumps(template, sort_keys=True).encode()
            ).hexdigest()[:8]
            return {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "metadata": self.metadata(
                    dns_label(f"{label[:54]}-{identity}", self.role), label
                ),
                "spec": {
                    "backoffLimit": 6,
                    "suspend": replicas == 0,
                    "template": template,
                },
            }
        if exclusive and replicas != 1:
            raise self.fail(
                name,
                "deploy.replicas",
                f"{replicas} replicas cannot share a volume of class {REPLICATED!r}",
            )
        if everywhere:
            template["spec"]["containers"][0]["lifecycle"] = _STILL_ANSWERS
            return {
                "apiVersion": "apps/v1",
                "kind": "DaemonSet",
                "metadata": self.metadata(label, label),
                "spec": {
                    "updateStrategy": _BESIDE_THE_OLD_ONE,
                    "selector": {"matchLabels": self.own_pods(label)},
                    "template": template,
                },
            }
        if replicas > 1:
            template["spec"]["topologySpreadConstraints"] = [
                {
                    "maxSkew": 1,
                    "topologyKey": "kubernetes.io/hostname",
                    "whenUnsatisfiable": "ScheduleAnyway",
                    "labelSelector": {"matchLabels": self.own_pods(label)},
                }
            ]
        return {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": self.metadata(label, label),
            "spec": {
                "replicas": replicas,
                "strategy": _ONE_AFTER_THE_OTHER
                if replicas > 1
                else {"type": "Recreate"},
                "selector": {"matchLabels": self.own_pods(label)},
                "template": template,
            },
        }

    def service_objects(self) -> list[dict[str, Any]]:
        result = []
        for name, service in self.services.items():
            ports = self.ports(name, service)
            if is_one_shot(name, self.services):
                if ports:
                    raise self.fail(name, "ports", "a task that ends serves nobody")
                continue
            label = dns_label(name, self.role)
            inside = _opened(ports) if ports else {"clusterIP": "None"}
            result.append(self.service_object(label, label, inside))
            public = [port for port, reach in ports.items() if reach is Reach.EVERYONE]
            if public:
                spec = {**_opened(public), **_FROM_OUTSIDE}
                name_outside = dns_label(f"{name}-public", self.role)
                result.append(self.service_object(name_outside, label, spec))
        return result

    def service_object(
        self, name: str, label: str, spec: Mapping[str, Any]
    ) -> dict[str, Any]:
        return {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": self.metadata(name, label),
            "spec": {"selector": self.own_pods(label), **spec},
        }

    def policies(self) -> list[dict[str, Any]]:
        networks = self.role_networks()
        behind_proxy = self.context.entry in networks - {self.role}
        services = {}
        for name, service in self.services.items():
            ports = self.ports(name, service)
            services[dns_label(name, self.role)] = Attached(
                networks=networks & set(service.get("networks") or ()),
                ends=is_one_shot(name, self.services),
                ports=tuple(ports),
                proxied=tuple(
                    port
                    for port, reach in ports.items()
                    if behind_proxy and reach is Reach.PROXY
                ),
                public=tuple(
                    port for port, reach in ports.items() if reach is Reach.EVERYONE
                ),
            )
        declared = self.model.get("networks") or {}
        own = declared.get(self.role) or {}
        read = (declared.get("default") or {}).get(READER)
        return network_policies(
            self.role,
            services,
            own.get(CONSUMERS) or (),
            self.context.entry,
            self.context.closed_ranges,
            self.context.dns_rule,
            read
            and Reader(
                read["role"], dns_label(read["service"], self.role), read["port"]
            ),
        )

    def render(self) -> Rendered:
        check_volumes(self.role, self.model.get("volumes") or {})
        unused: dict[str, str] = {}
        for service in self.services.values():
            unused.update(without_effect(service))
        labels = [dns_label(name, self.role) for name in self.services]
        if len(set(labels)) != len(labels):
            raise RenderError(f"{self.role}: two services share one DNS label")
        waves = [
            [self.workload(name) for name in wave]
            for wave in order(self.role, self.services)
        ]
        for volume, users in self.writers.items():
            if len(users) > 1:
                raise self.fail(
                    users[1],
                    "volumes",
                    f"volume {volume!r} is also mounted by {users[0]!r}, and a volume "
                    "of several services is not supported yet",
                )
        services = self.service_objects()
        policies = self.policies()
        held = [
            item
            for wave in waves
            for item in wave
            if item["spec"]["template"]["spec"]["containers"][0]["securityContext"][
                "runAsUser"
            ]
            == 0
        ]
        labels_of_role = {ROLE_LABEL: self.role, MANAGED_LABEL: MANAGER}
        level = BASELINE if held else RESTRICTED
        namespace = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": self.role,
                "labels": namespace_labels(self.role, level),
            },
        }
        return Rendered(
            base=[
                namespace,
                *(exception_policy(self.role, held, labels_of_role) if held else ()),
                *policies,
                *self.secrets.values(),
                *self.claims.values(),
                *services,
            ],
            waves=waves,
            unused=unused,
        )


def render(model: Mapping[str, Any], context: Context) -> Rendered:
    """
    Args:
        model: the merged and interpolated Compose document of a role.
        context: what the render needs beside it.

    Returns:
        The role's manifests.

    Raises:
        RenderError: the role asks for something without a translation.
    """
    return _Role(model, context).render()
