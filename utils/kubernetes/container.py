"""The settings of one container that stand in its Compose service alone."""

from __future__ import annotations

import math
import shlex
from collections.abc import Mapping
from typing import Any

from utils.kubernetes.content import Content
from utils.kubernetes.model import is_loopback, seconds
from utils.sizes import docker_to_bytes

_PUBLIC_PORT = "{} is open on every address; only the edge publishes ports"


class Container(Content):
    """Adds resources, probes, security settings and ports."""

    def resources(self, name: str, service: Mapping[str, Any]) -> dict[str, Any]:
        deploy = (service.get("deploy") or {}).get("resources") or {}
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
        return {
            "limits": {"cpu": f"{millis}m", "memory": str(docker_to_bytes(limit))},
            "requests": {
                "cpu": f"{max(1, millis // 4)}m",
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
        started = math.ceil(seconds(check.get("start_period") or 0) / period) + retries
        result = {
            "startupProbe": {**probe, "failureThreshold": max(1, started)},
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

    def security(self, name: str, service: Mapping[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        capabilities = {
            verb: [str(item).upper().removeprefix("CAP_") for item in service[key]]
            for verb, key in (("add", "cap_add"), ("drop", "cap_drop"))
            if service.get(key)
        }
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
                field_name = "seccompProfile" if key == "seccomp" else "appArmorProfile"
                result[field_name] = {"type": "Unconfined"}
            else:
                raise self.fail(name, "security_opt", f"{option!r} has no translation")
        return result

    @staticmethod
    def argv(value: Any) -> list[str]:
        parts = shlex.split(value) if isinstance(value, str) else value
        return [str(part).replace("$(", "$$(") for part in parts]

    def ports(self, name: str, service: Mapping[str, Any]) -> list[dict[str, Any]]:
        found: dict[tuple[int, str], None] = {}
        for item in service.get("ports") or []:
            if isinstance(item, Mapping):
                if item.get("published") and not is_loopback(
                    str(item.get("host_ip", ""))
                ):
                    raise self.fail(
                        name, "ports", _PUBLIC_PORT.format(item["published"])
                    )
                found[(int(item["target"]), str(item.get("protocol", "tcp")))] = None
                continue
            text, _, protocol = str(item).partition("/")
            host, _, target = text.rpartition(":")
            address, _, published = host.rpartition(":")
            if published and not is_loopback(address):
                raise self.fail(name, "ports", _PUBLIC_PORT.format(published))
            if not target.isdigit():
                raise self.fail(name, "ports", f"{item!r} names no single port")
            found[(int(target), protocol or "tcp")] = None
        for item in service.get("expose") or []:
            text, _, protocol = str(item).partition("/")
            if not text.isdigit():
                raise self.fail(name, "expose", f"{item!r} names no single port")
            found[(int(text), protocol or "tcp")] = None
        return [
            {
                "name": f"{protocol}-{port}",
                "port": port,
                "targetPort": port,
                "protocol": protocol.upper(),
            }
            for port, protocol in found
        ]
