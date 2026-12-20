"""Translate a role's Compose model into Kubernetes manifests.

Knows Compose and Kubernetes, and no role by name. A key without a translation
fails the render with the role, the service and the key, so nothing a role asks
for is dropped without notice.
"""

from __future__ import annotations

import hashlib
import math
from typing import TYPE_CHECKING, Any

from utils.kubernetes.compose import pairs
from utils.kubernetes.container import Container
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import (
    CONTENT_ANNOTATION,
    MANAGED_LABEL,
    MANAGER,
    REPLICATED,
    ROLE_LABEL,
    SERVICE_LABEL,
    SHARED,
    Context,
    Rendered,
    dns_label,
    is_one_shot,
    order,
    seconds,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

_IGNORED = {
    "build": "the image is built and pushed before the render",
    "container_name": "a pod is addressed by its labels",
    "depends_on": "read for the order of the waves",
    "expose": "read for the Service",
    "labels": "Docker metadata",
    "logging": "the node agent collects the container's output",
    "networks": "a Service carries the name; a NetworkPolicy the isolation",
    "pids_limit": "the kubelet limits the processes of every pod of a node",
    "pull_policy": "the image tag decides",
    "restart": "read for the workload type",
}
_UNSUPPORTED = {
    "cgroup": "needs a declared privileged exception",
    "cgroup_parent": "Kubernetes owns the cgroup hierarchy",
    "devices": "needs a device plugin or a declared privileged exception",
    "dns": "the cluster DNS serves every pod",
    "network_mode": "needs a declared host network exception",
    "pid": "needs a declared privileged exception",
    "privileged": "needs a declared privileged exception",
    "runtime": "needs a RuntimeClass",
    "ulimits": "Kubernetes has no per-container ulimit",
}
_DEPLOY_KEYS = frozenset(
    {"labels", "placement", "replicas", "resources", "restart_policy", "update_config"}
)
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


class _Role(Container):
    """Adds the workloads, their Services and the namespace."""

    def pod(
        self, name: str, label: str, service: Mapping[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        environment, env_digest = self.environment(name, label, service)
        file_volumes, file_mounts, digests, group = self.files(name, service)
        volumes, mounts, written, exclusive = self.storage(name, service)
        container: dict[str, Any] = {
            "name": label,
            "image": service["image"],
            "resources": self.resources(name, service),
            **environment,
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
        }
        if volumes or file_volumes:
            unique = {item["name"]: item for item in [*volumes, *file_volumes]}
            spec["volumes"] = list(unique.values())
        pod_security: dict[str, Any] = {}
        if group is not None:
            pod_security["fsGroup"] = group
        if service.get("group_add"):
            if not all(str(item).isdigit() for item in service["group_add"]):
                raise self.fail(name, "group_add", "every group must be numeric")
            pod_security["supplementalGroups"] = [
                int(item) for item in service["group_add"]
            ]
        if service.get("sysctls"):
            settings = pairs(service["sysctls"], "=", f"{self.role}: {name}: sysctls")
            pod_security["sysctls"] = [
                {"name": key, "value": str(value)} for key, value in settings.items()
            ]
        if pod_security:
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
        digest = hashlib.sha256(
            "".join([env_digest, *digests, *written]).encode()
        ).hexdigest()
        template = {
            "metadata": {
                "labels": self.metadata(label, label)["labels"],
                "annotations": {CONTENT_ANNOTATION: digest},
            },
            "spec": spec,
        }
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

    def workload(self, name: str) -> dict[str, Any]:
        service = self.services[name]
        self.check_keys(name, service)
        if not service.get("image"):
            raise self.fail(name, "image", "is missing")
        label = dns_label(name, self.role)
        template, exclusive = self.pod(name, label, service)
        replicas = int((service.get("deploy") or {}).get("replicas", 1))
        if is_one_shot(name, self.services):
            template["spec"]["restartPolicy"] = "OnFailure"
            return {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "metadata": self.metadata(label, label),
                "spec": {"backoffLimit": 6, "template": template},
            }
        if exclusive and replicas != 1:
            raise self.fail(
                name,
                "deploy.replicas",
                f"{replicas} replicas cannot share a volume of class {REPLICATED!r}",
            )
        return {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": self.metadata(label, label),
            "spec": {
                "replicas": replicas,
                "strategy": {"type": "Recreate" if exclusive else "RollingUpdate"},
                "selector": {
                    "matchLabels": {ROLE_LABEL: self.role, SERVICE_LABEL: label}
                },
                "template": template,
            },
        }

    def service_objects(self) -> list[dict[str, Any]]:
        result = []
        for name, service in self.services.items():
            ports = self.ports(name, service)
            if is_one_shot(name, self.services):
                continue
            label = dns_label(name, self.role)
            spec: dict[str, Any] = {
                "selector": {ROLE_LABEL: self.role, SERVICE_LABEL: label}
            }
            if ports:
                spec["ports"] = ports
            else:
                spec["clusterIP"] = "None"
            result.append(
                {
                    "apiVersion": "v1",
                    "kind": "Service",
                    "metadata": self.metadata(label, label),
                    "spec": spec,
                }
            )
        return result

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
        namespace = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": self.role,
                "labels": {ROLE_LABEL: self.role, MANAGED_LABEL: MANAGER},
            },
        }
        return Rendered(
            base=[
                namespace,
                *self.secrets.values(),
                *self.claims.values(),
                *self.service_objects(),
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
