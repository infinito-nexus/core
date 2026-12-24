"""The settings of one container that stand in its Compose service alone."""

from __future__ import annotations

import math
import shlex
from collections.abc import Mapping
from typing import Any

from utils.kubernetes.content import Content
from utils.kubernetes.model import (
    Reach,
    is_every_address,
    is_loopback,
    seconds,
)
from utils.sizes import docker_to_bytes

_PUBLIC_PORT = "{} is open on every address; only the edge publishes ports"


_BASELINE_CAPABILITIES = frozenset(
    {
        "AUDIT_WRITE",
        "CHOWN",
        "DAC_OVERRIDE",
        "FOWNER",
        "FSETID",
        "KILL",
        "MKNOD",
        "NET_BIND_SERVICE",
        "SETFCAP",
        "SETGID",
        "SETPCAP",
        "SETUID",
        "SYS_CHROOT",
    }
)
_RESOURCE_KEYS = {
    "limits": frozenset({"cpus", "memory"}),
    "reservations": frozenset({"cpus", "memory"}),
}


class Container(Content):
    """Adds resources, probes, security settings and ports."""

    def resources(self, name: str, service: Mapping[str, Any]) -> dict[str, Any]:
        deploy = (service.get("deploy") or {}).get("resources") or {}
        for part, entries in deploy.items():
            for key in entries or {}:
                if key not in _RESOURCE_KEYS.get(part, ()):
                    raise self.fail(
                        name,
                        f"deploy.resources.{part}.{key}",
                        "the backend does not know this key",
                    )
        limits, reserved = deploy.get("limits") or {}, deploy.get("reservations") or {}
        cpus = service.get("cpus", limits.get("cpus"))
        limit = service.get("mem_limit", limits.get("memory"))
        reservation = service.get("mem_reservation", reserved.get("memory"))
        missing = [
            key
            for key, value in (
                ("cpus", cpus),
                ("mem_limit", limit),
                ("mem_reservation", reservation),
            )
            if value in (None, "")
        ]
        if missing:
            raise self.fail(name, missing[0], "every container carries its resources")
        millis = round(float(cpus) * 1000)
        promised = reserved.get("cpus")
        requested = millis // 4 if promised is None else round(float(promised) * 1000)
        if requested > millis:
            raise self.fail(
                name,
                "deploy.resources.reservations.cpus",
                f"it promises {promised} CPUs, more than its limit of {cpus}",
            )
        return {
            "limits": {"cpu": f"{millis}m", "memory": str(docker_to_bytes(limit))},
            "requests": {
                "cpu": f"{max(1, requested)}m",
                "memory": str(docker_to_bytes(reservation)),
            },
        }

    def probes(self, name: str, service: Mapping[str, Any]) -> dict[str, Any]:
        check = service.get("healthcheck") or {}
        test = check.get("test")
        if not test or check.get("disable") or test == ["NONE"]:
            return {}
        if isinstance(test, str):
            command = ["/bin/sh", "-c", test]
        elif test[0] == "CMD-SHELL":
            command = ["/bin/sh", "-c", *test[1:]]
        elif test[0] == "CMD":
            command = list(test[1:])
        else:
            raise self.fail(name, "healthcheck", f"unknown test form {test[0]!r}")
        missing = [
            key for key in ("interval", "timeout", "retries") if check.get(key) is None
        ]
        if missing:
            raise self.fail(name, "healthcheck", f"declares no {missing[0]}")
        period = max(1, math.ceil(seconds(check["interval"])))
        retries = int(check["retries"])
        probe = {
            "exec": {"command": [str(part) for part in command]},
            "periodSeconds": period,
            "timeoutSeconds": max(1, math.ceil(seconds(check["timeout"]))),
        }
        first = max(1, math.ceil(seconds(check.get("start_interval") or period)))
        patience = seconds(check.get("start_period") or 0) + retries * period
        result = {
            "startupProbe": {
                **probe,
                "periodSeconds": first,
                "failureThreshold": max(1, math.ceil(patience / first)),
            },
            "readinessProbe": {**probe, "failureThreshold": max(1, retries)},
        }
        if name in self.context.liveness:
            result["livenessProbe"] = {**probe, "failureThreshold": max(1, retries)}
        return result

    def user(self, name: str, value: Any) -> dict[str, int]:
        uid, _, gid = str(value).partition(":")
        if not uid.isdigit() or (gid and not gid.isdigit()):
            raise self.fail(name, "user", f"{value!r} must be numeric")
        result = {"runAsUser": int(uid)}
        if gid:
            result["runAsGroup"] = int(gid)
        return result

    def volume_group(self, name: str, service: Mapping[str, Any]) -> int | None:
        """
        Args:
            name: the Compose service.
            service: its definition.

        Returns:
            The group that may write to the service's volumes, ``None`` for a
            service that names no user or runs as root.
        """
        if service.get("user") in (None, ""):
            return None
        account = self.user(name, service["user"])
        if account["runAsUser"] == 0:
            return None
        return account.get("runAsGroup") or account["runAsUser"]

    def security(self, name: str, service: Mapping[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        capabilities = {
            verb: [str(item).upper().removeprefix("CAP_") for item in service[key]]
            for verb, key in (("add", "cap_add"), ("drop", "cap_drop"))
            if service.get(key)
        }
        beyond = sorted(set(capabilities.get("add", ())) - _BASELINE_CAPABILITIES)
        if beyond:
            raise self.fail(name, "cap_add", f"{beyond[0]} needs a declared exception")
        if capabilities:
            result["capabilities"] = capabilities
        if service.get("read_only"):
            result["readOnlyRootFilesystem"] = True
        if service.get("user") not in (None, ""):
            result.update(self.user(name, service["user"]))
        for option in service.get("security_opt") or []:
            key, _, value = str(option).replace("=", ":", 1).partition(":")
            if key == "no-new-privileges" and value in ("", "true"):
                result["allowPrivilegeEscalation"] = False
            elif key in ("seccomp", "apparmor") and value == "unconfined":
                raise self.fail(
                    name, "security_opt", f"{option} needs a declared exception"
                )
            else:
                raise self.fail(name, "security_opt", f"{option!r} has no translation")
        return result

    @staticmethod
    def argv(value: Any) -> list[str]:
        parts = shlex.split(value) if isinstance(value, str) else value
        return [str(part).replace("$(", "$$(") for part in parts]

    def ports(
        self, name: str, service: Mapping[str, Any]
    ) -> dict[tuple[int, str], Reach]:
        """
        Args:
            name: the Compose service, for an error.
            service: its settings.

        Returns:
            Who calls each port the service declares, by number and protocol. A
            port on the loopback address of the server is the one the reverse
            proxy picks up under Compose.
        """
        found: dict[tuple[int, str], Reach] = {}
        for item in service.get("ports") or []:
            if isinstance(item, Mapping):
                published, target = str(item.get("published") or ""), item["target"]
                address, protocol = str(item.get("host_ip", "")), item.get("protocol")
            else:
                text, _, protocol = str(item).partition("/")
                host, _, target = text.rpartition(":")
                address, _, published = host.rpartition(":")
            reach = Reach.PROXY if published else Reach.NOBODY
            if published and not is_loopback(address):
                if self.role != self.context.entry:
                    raise self.fail(name, "ports", _PUBLIC_PORT.format(published))
                if not is_every_address(address):
                    raise self.fail(
                        name,
                        "ports",
                        f"{item!r} names one address of the server, and a public "
                        "port is open on all of them",
                    )
                if published != str(target):
                    raise self.fail(
                        name, "ports", f"{item!r} changes the number of a public port"
                    )
                reach = Reach.EVERYONE
            if not str(target).isdigit():
                raise self.fail(name, "ports", f"{item!r} names no single port")
            key = (int(target), str(protocol or "tcp").upper())
            found[key] = max(reach, found.get(key, reach))
        for item in service.get("expose") or []:
            text, _, protocol = str(item).partition("/")
            if not text.isdigit():
                raise self.fail(name, "expose", f"{item!r} names no single port")
            found.setdefault((int(text), (protocol or "tcp").upper()), Reach.NOBODY)
        return found
