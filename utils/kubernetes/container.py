"""The settings of one container that stand in its Compose service alone."""

from __future__ import annotations

import math
import shlex
from collections.abc import Mapping
from typing import Any

from utils.kubernetes.compose import pairs
from utils.kubernetes.content import Content
from utils.kubernetes.keys import WITHOUT_EFFECT
from utils.kubernetes.model import (
    Reach,
    Rights,
    is_every_address,
    is_loopback,
    seconds,
)
from utils.kubernetes.rights import where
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
_ANY_USER_CAPABILITY = "NET_BIND_SERVICE"
_RESOURCE_KEYS = {
    "limits": frozenset({"cpus", "memory"}),
    "reservations": frozenset({"cpus", "memory"}),
}
_FIRST_FREE_PORT = "net.ipv4.ip_unprivileged_port_start"
_FIRST_HIGH_PORT = 1024
_LISTEN_BELOW = "NET_BIND_SERVICE"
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


class Container(Content):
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
        return {
            "startupProbe": {
                **probe,
                "periodSeconds": first,
                "failureThreshold": max(1, math.ceil(patience / first)),
            },
            "readinessProbe": {**probe, "failureThreshold": max(1, retries)},
        }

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
            service that runs as root.
        """
        account = self.account(name, service)
        if account["runAsUser"] == 0:
            return None
        return account.get("runAsGroup") or account["runAsUser"]

    def rights(self, name: str) -> Rights:
        return self.context.rights.get(name) or Rights()

    def account(self, name: str, service: Mapping[str, Any]) -> dict[str, int]:
        """
        Args:
            name: the Compose service.
            service: its definition.

        Returns:
            The user and group its containers run as. The number in role meta
            stands for a service that names none in its Compose file, or root.

        Raises:
            RenderError: neither place names a number other than 0 and the
                service has no exception, or both places name one.
        """
        asked, rights = service.get("user"), self.rights(name)
        named = {} if asked in (None, "") else self.user(name, asked)
        file = where(self.role)
        if rights.user is not None:
            if named.get("runAsUser"):
                raise self.fail(
                    name,
                    "user",
                    f"the compose file names {asked!r} and rights.user in {file} "
                    f"names {rights.user!r}; keep one of them",
                )
            named = self.user(name, rights.user)
        if rights.reason is not None:
            if named.get("runAsUser"):
                raise self.fail(
                    name,
                    "user",
                    f"it runs as {named['runAsUser']}, so rights.exception in "
                    f"{file} has no use; remove it",
                )
            return named or {"runAsUser": 0}
        if not named.get("runAsUser"):
            raise self.fail(
                name,
                "user",
                f"no pod runs as root; write the number of its user into {file}, "
                f'below {name}: rights: {{user: "1000:1000"}}',
            )
        return named

    def security(self, name: str, service: Mapping[str, Any]) -> dict[str, Any]:
        """
        Args:
            name: the Compose service.
            service: its definition.

        Returns:
            The security context of its container. The kernel starts a program whose
            file carries a capability only where the container may add it, for a user
            other than root too, who gets none by that. The level of a namespace
            without an exception allows such a user ``NET_BIND_SERVICE`` alone.

        Raises:
            RenderError: a capability or a security option has no translation.
        """
        account = self.account(name, service)
        result: dict[str, Any] = {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "readOnlyRootFilesystem": True,
            "runAsNonRoot": account["runAsUser"] != 0,
            **account,
        }
        added = {
            str(item).upper().removeprefix("CAP_")
            for item in service.get("cap_add") or ()
        }
        beyond = sorted(added - _BASELINE_CAPABILITIES)
        if beyond:
            raise self.fail(name, "cap_add", f"{beyond[0]} has no exception")
        needless = added - {_ANY_USER_CAPABILITY}
        if needless and account["runAsUser"] != 0:
            raise self.fail(
                name,
                "cap_add",
                f"{min(needless)} does nothing for the user {account['runAsUser']}; "
                "leave it out under Kubernetes",
            )
        if added:
            result["capabilities"]["add"] = sorted(added)
        for option in service.get("security_opt") or []:
            key, _, value = str(option).replace("=", ":", 1).partition(":")
            if key == "no-new-privileges" and value in ("", "true"):
                continue
            if key in ("seccomp", "apparmor") and value == "unconfined":
                raise self.fail(
                    name, "security_opt", f"{option} needs a declared exception"
                )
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

    def sysctls(
        self, name: str, service: Mapping[str, Any], security: Mapping[str, Any]
    ) -> dict[str, Any]:
        """
        Args:
            name: the service.
            service: what Compose asks for it.
            security: the user and the capabilities its container gets.

        Returns:
            The kernel settings of its pod, which open the ports it listens on.
        """
        settings = {
            key: value
            for key, value in pairs(
                service.get("sysctls"), "=", f"{self.role}: {name}: sysctls"
            ).items()
            if f"sysctls.{key}" not in WITHOUT_EFFECT
        }
        lowest = min(
            (port for port, _protocol in self.ports(name, service)),
            default=_FIRST_HIGH_PORT,
        )
        if security["runAsUser"] != 0 and lowest < _FIRST_HIGH_PORT:
            settings.setdefault(_FIRST_FREE_PORT, lowest)
        elif (
            security["runAsUser"] == 0
            and lowest < int(settings.get(_FIRST_FREE_PORT, _FIRST_HIGH_PORT))
            and _LISTEN_BELOW not in security["capabilities"].get("add", ())
        ):
            raise self.fail(
                name,
                "ports",
                f"root holds no capability in a pod, so {lowest} stays closed to it; "
                f"add {_LISTEN_BELOW} below cap_add",
            )
        for key in settings.keys() - _SAFE_SYSCTLS:
            raise self.fail(name, "sysctls", f"{key} needs a declared exception")
        return settings
