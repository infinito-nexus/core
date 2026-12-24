"""Translate a role's Compose model into Kubernetes manifests.

Knows Compose and Kubernetes, and no role by name. A key without a translation
fails the render with the role, the service and the key, so nothing a role asks
for is dropped without notice.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Any

from utils.kubernetes.compose import pairs
from utils.kubernetes.container import Container
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    REPLICATED,
    ROLE_LABEL,
    SERVICE_LABEL,
    SHARED,
    Context,
    Reach,
    Rendered,
    dns_label,
    is_one_shot,
    order,
    seconds,
)
from utils.kubernetes.policy import Attached, network_policies
from utils.kubernetes.storage import fill_volumes
from utils.networks.kubernetes import CONSUMERS, PROVIDER

_IGNORED = {
    "build": "the image is built and pushed before the render",
    "container_name": "a pod is addressed by its labels",
    "depends_on": "read for the order of the waves",
    "expose": "read for the Service",
    "labels": "Docker metadata",
    "logging": "the node agent collects the container's output",
    "networks": "read for the NetworkPolicies",
    "pids_limit": "compared with the one limit the kubelet has for every pod",
    "pull_policy": "the image tag decides",
    "restart": "read for the workload type",
}
_UNSUPPORTED = {
    "cgroup": "needs a declared privileged exception",
    "cgroup_parent": "Kubernetes owns the cgroup hierarchy",
    "devices": "needs a device plugin or a declared privileged exception",
    "dns": "the cluster DNS serves every pod",
    "network_mode": "needs a declared network exception",
    "pid": "needs a declared privileged exception",
    "privileged": "needs a declared privileged exception",
    "runtime": "needs a RuntimeClass",
    "ulimits": "Kubernetes has no per-container ulimit",
}
_DEPLOY_KEYS = frozenset({"labels", "mode", "replicas", "resources", "restart_policy"})
_MODES = ("replicated", "global")
_ONE_AFTER_THE_OTHER = {
    "type": "RollingUpdate",
    "rollingUpdate": {"maxSurge": 0, "maxUnavailable": 1},
}
_BESIDE_THE_OLD_ONE = {
    "type": "RollingUpdate",
    "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0},
}
_TRANSLATED = frozenset(
    {
        "cap_add",
        "cap_drop",
        "command",
        "configs",
        "cpus",
        "deploy",
        "entrypoint",
        "env_file",
        "environment",
        "extra_hosts",
        "group_add",
        "healthcheck",
        "hostname",
        "image",
        "init",
        "mem_limit",
        "mem_reservation",
        "ports",
        "profiles",
        "read_only",
        "secrets",
        "security_opt",
        "shm_size",
        "stop_grace_period",
        "stop_signal",
        "sysctls",
        "tmpfs",
        "user",
        "volumes",
        "working_dir",
    }
)
_SAFE_SYSCTLS = frozenset(
    {
        "kernel.shm_rmid_forced",
        "net.ipv4.ip_local_port_range",
        "net.ipv4.ip_local_reserved_ports",
        "net.ipv4.ip_unprivileged_port_start",
        "net.ipv4.ping_group_range",
        "net.ipv4.tcp_fin_timeout",
        "net.ipv4.tcp_keepalive_intvl",
        "net.ipv4.tcp_keepalive_probes",
        "net.ipv4.tcp_keepalive_time",
        "net.ipv4.tcp_syncookies",
    }
)
_IGNORED_SYSCTLS = {
    "net.ipv6.conf.all.disable_ipv6": "the pod network decides which addresses exist",
}


class _Role(Container):
    """Adds the workloads, their Services and the namespace."""

    def pod(
        self, name: str, label: str, service: Mapping[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        file_volumes, file_mounts, group = self.files(name, service)
        volumes, mounts, exclusive = self.storage(name, service)
        if group is None and any(not mount.get("readOnly") for mount in mounts):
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
        security = self.security(name, service)
        if security:
            container["securityContext"] = security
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
        if volumes or file_volumes:
            unique = {item["name"]: item for item in [*volumes, *file_volumes]}
            spec["volumes"] = list(unique.values())
        account = self.user(name, service["user"]) if service.get("user") else {}
        filler = fill_volumes(container, volumes, account)
        if filler:
            spec["initContainers"] = filler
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
            if key not in _IGNORED_SYSCTLS
        }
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

    def check_keys(self, name: str, service: Mapping[str, Any]) -> None:
        for key, value in service.items():
            if key in _UNSUPPORTED and value not in (None, "", False, [], {}):
                raise self.fail(name, key, _UNSUPPORTED[key])
            if (
                key not in _TRANSLATED
                and key not in _IGNORED
                and key not in _UNSUPPORTED
            ):
                raise self.fail(name, key, "the backend does not know this key")
        for key in service.get("deploy") or {}:
            if key not in _DEPLOY_KEYS:
                raise self.fail(
                    name, f"deploy.{key}", "the backend does not know this key"
                )
        processes, granted = (
            int(service.get("pids_limit") or 0),
            self.context.pids_limit,
        )
        if not 0 <= processes <= granted:
            raise self.fail(
                name,
                "pids_limit",
                f"{processes}, but the cluster grants a pod {granted}",
            )
        attached = service.get("networks")
        for network, entry in attached.items() if isinstance(attached, Mapping) else ():
            if entry:
                raise self.fail(
                    name, f"networks.{network}", "only a bare attachment is translated"
                )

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
            if {CONSUMERS, PROVIDER} & set(entry or ()):
                found.add(network)
            elif entry or any(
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
        self.check_keys(name, service)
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
            spec: dict[str, Any] = {"selector": self.own_pods(label)}
            if ports:
                spec["ports"] = [
                    {
                        "name": f"{protocol.lower()}-{port}",
                        "port": port,
                        "targetPort": port,
                        "protocol": protocol,
                    }
                    for port, protocol in ports
                ]
            else:
                spec["clusterIP"] = "None"
            if Reach.EVERYONE in ports.values():
                spec["type"] = "LoadBalancer"
                spec["externalTrafficPolicy"] = "Local"
            result.append(
                {
                    "apiVersion": "v1",
                    "kind": "Service",
                    "metadata": self.metadata(label, label),
                    "spec": spec,
                }
            )
        return result

    def policies(self) -> list[dict[str, Any]]:
        networks = self.role_networks()
        behind_proxy = self.context.entry in networks - {self.role}
        services = {}
        for name, service in self.services.items():
            ports = self.ports(name, service)
            services[dns_label(name, self.role)] = Attached(
                networks=networks & set(service.get("networks") or ()),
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
        own = (self.model.get("networks") or {}).get(self.role) or {}
        return network_policies(
            self.role,
            services,
            own.get(CONSUMERS) or (),
            self.context.entry,
            self.context.closed_ranges,
        )

    def render(self) -> Rendered:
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
                    f"volume {volume!r} is also mounted by {users[0]!r}, so it needs "
                    f"the class {SHARED!r}",
                )
        services = self.service_objects()
        policies = self.policies()
        namespace = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": self.role,
                "labels": {
                    ROLE_LABEL: self.role,
                    MANAGED_LABEL: MANAGER,
                    "pod-security.kubernetes.io/enforce": "baseline",
                    "pod-security.kubernetes.io/warn": "restricted",
                },
            },
        }
        return Rendered(
            base=[
                namespace,
                *policies,
                *self.secrets.values(),
                *self.claims.values(),
                *services,
            ],
            waves=waves,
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
