from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.dates import iso_day
from utils.roles.deploy import role_has_stack
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import _primary_entry, _read_meta_services

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Collection, Iterable, Sequence
    from pathlib import Path

ROLE_PREFIXES = ("web-", "svc-")
WATCHER = "web-app-wazuh"
REDIRECTS = "web-opt-rdr-domains"
KEY = "monitoring"
NONE = "none"
STDOUT = "stdout"
PROXY = "proxy"
EVENTS = "events"
UNTIL = "until"
PROBE_ATTACK = "attack request"
PROBE_LOGIN = "wrong password"
PROBE_SHELL = "shell in the container"
PROBE_CVE = "known vulnerability"

_UNIT = re.compile(r"unit:[\w:.@\\-]+", re.ASCII)


def _is_source(value: object) -> bool:
    return isinstance(value, str) and (
        value in (STDOUT, PROXY, NONE) or bool(_UNIT.fullmatch(value))
    )


def _is_log(value: object) -> bool:
    if not isinstance(value, Mapping):
        return _is_source(value)
    return bool(value) and all(
        isinstance(flavor, str) and _is_source(source)
        for flavor, source in value.items()
    )


_REQUIRED = {
    "tier": (
        lambda value: type(value) in (int, str) and value in (NONE, 0, 1, 2),
        "none, 0, 1 or 2",
    ),
    "log": (
        _is_log,
        "stdout, unit:<systemd unit>, proxy or none, or one of them per flavor",
    ),
    "profile": (lambda value: value in ("full", EVENTS), "full or events"),
    "login_probe": (lambda value: isinstance(value, bool), "true or false"),
}


@dataclass(frozen=True)
class Contract:
    """
    Args:
        tier: ``none``, 0, 1 or 2.
        log: ``stdout``, ``unit:<systemd unit>``, ``proxy`` or ``none``, of a
            role with flavors the one of the flavor it declares.
        profile: ``full`` or ``events``.
        login_probe: whether the role has a sign-in.
        reasons: one text per key that lowers the coverage.
        until: the last day of a tier 0 that a probe could raise.
        logs: the source of every flavor, empty when one serves all of them.
    """

    tier: str | int
    log: str
    profile: str
    login_probe: bool
    reasons: Mapping[str, str]
    until: dt.date | None
    logs: Mapping[str, str]


@dataclass(frozen=True)
class RoleMonitoring:
    """
    Args:
        role: the role name.
        entity: the entry of ``meta/services.yml`` that holds the contract.
        contract: the declared contract, ``None`` when there is none to read.
        faults: what keeps the declared contract from being read.
        container: whether the role renders a stack of its own.
        probes: the probes that apply to the role, in the order of the contract.
    """

    role: str
    entity: str
    contract: Contract | None
    faults: tuple[str, ...]
    container: bool
    probes: tuple[str, ...]

    @property
    def open(self) -> bool:
        return self.contract is None and not self.faults

    @property
    def collected(self) -> bool:
        return self.container and (self.contract is None or self.contract.log == STDOUT)

    def named(self, errors: Iterable[str]) -> list[str]:
        """
        Args:
            errors: what is wrong with the declared contract.

        Returns:
            Each error behind the role and the key it is about.
        """
        return [f"{self.role}: {self.entity}.{KEY}: {error}" for error in errors]


def _parse_reasons(raw: object) -> tuple[dict[str, str], dt.date | None, list[str]]:
    if raw is None:
        return {}, None, []
    if not isinstance(raw, Mapping):
        return {}, None, ["reasons must be a mapping"]
    texts: dict[str, str] = {}
    until = None
    faults = []
    for key, value in raw.items():
        if key == UNTIL:
            try:
                until = iso_day(value)
            except ValueError as exc:
                faults.append(f"reasons.until {exc}")
        elif key not in _REQUIRED:
            faults.append(f"reasons: {key!r} is unknown")
        elif not isinstance(value, str) or not value.strip():
            faults.append(f"reasons.{key} must be a text")
        else:
            texts[key] = value
    return texts, until, faults


def _key_faults(raw: Mapping[object, object]) -> list[str]:
    faults = [
        f"{key!r} is unknown"
        for key in raw
        if key not in _REQUIRED and key != "reasons"
    ]
    for key, (valid, allowed) in _REQUIRED.items():
        value = raw.get(key)
        if value is None:
            faults.append(f"{key} is missing")
        elif not valid(value):
            faults.append(f"{key} must be {allowed}, not {value!r}")
    return faults


def log_of(log: str | Mapping[str, str], flavor: object) -> str:
    """
    Args:
        log: the ``log`` of a contract: one source, or one per flavor.
        flavor: the flavor the role runs in.

    Returns:
        The source of this flavor.

    Raises:
        ValueError: the contract names no source for the flavor.
    """
    if not isinstance(log, Mapping):
        return log
    if flavor not in log:
        raise ValueError(f"{KEY}.log names no source for the flavor {flavor!r}")
    return log[flavor]


def _parse(raw: object, flavor: object) -> tuple[Contract | None, tuple[str, ...]]:
    if raw is None:
        return None, ()
    if not isinstance(raw, Mapping):
        return None, (f"{KEY} must be a mapping",)
    reasons, until, faults = _parse_reasons(raw.get("reasons"))
    faults = [*_key_faults(raw), *faults]
    if faults:
        return None, tuple(faults)
    declared_log = raw["log"]
    try:
        log = log_of(declared_log, flavor)
    except ValueError as exc:
        return None, (str(exc).removeprefix(f"{KEY}."),)
    return Contract(
        **{key: raw[key] for key in _REQUIRED if key != "log"},
        log=log,
        reasons=reasons,
        until=until,
        logs=declared_log if isinstance(declared_log, Mapping) else {},
    ), ()


def declared(raw: object, key: str, default: str) -> str:
    """
    Args:
        raw: what a role declares as its contract, with what the inventory
            changes in it, ``None`` for nothing.
        key: a key of the contract.
        default: the value of a contract that does not hold the key.

    Returns:
        The value the key has.

    Raises:
        ValueError: the contract is no mapping, or the value is not allowed.
    """
    if raw is None:
        return default
    if not isinstance(raw, Mapping):
        raise ValueError(f"{KEY} must be a mapping")  # noqa: TRY004 - every wrong contract is one kind of error
    value = raw.get(key, default)
    valid, allowed = _REQUIRED[key]
    if not valid(value):
        raise ValueError(f"{KEY}.{key} must be {allowed}, not {value!r}")
    return value


def _switched_on(entry: object) -> bool:
    return isinstance(entry, Mapping) and not (
        entry.get("enabled") is False and entry.get("shared") is False
    )


def _has_virtual_host(services: Mapping[str, Any]) -> bool:
    proxy = services.get("openresty")
    return (
        isinstance(proxy, Mapping)
        and proxy.get("enabled") is True
        and proxy.get("shared") is True
    )


def _has_image(services: Mapping[str, Any]) -> bool:
    return any(
        _switched_on(entry) and bool(entry.get("image")) for entry in services.values()
    )


def _probes(
    services: Mapping[str, Any], contract: Contract | None, container: bool
) -> tuple[str, ...]:
    behind_proxy = contract is not None and contract.log == PROXY
    applies = {
        PROBE_ATTACK: _has_virtual_host(services) or behind_proxy,
        PROBE_LOGIN: contract is not None and contract.login_probe,
        PROBE_SHELL: container,
        PROBE_CVE: container or _has_image(services),
    }
    return tuple(probe for probe, applied in applies.items() if applied)


def read_role(role_dir: Path) -> RoleMonitoring:
    """
    Args:
        role_dir: a role directory below ``roles/``.

    Returns:
        The contract of the role and the facts it is checked against. No probe
        applies to :data:`WATCHER`, which does not collect itself.

    Raises:
        ValueError: ``meta/services.yml`` is no readable mapping.
    """
    role = role_dir.name
    entity = entity_name(role) or role
    try:
        services = _read_meta_services(role_dir) or {}
        entry = _primary_entry(role, services) or {}
    except ValueError as exc:
        raise ValueError(f"{role}: {ROLE_FILE_META_SERVICES}: {exc}") from exc
    contract, faults = _parse(entry.get(KEY), entry.get("flavor"))
    container = role_has_stack(role_dir)
    return RoleMonitoring(
        role=role,
        entity=entity,
        contract=contract,
        faults=faults,
        container=container,
        probes=() if role == WATCHER else _probes(services, contract, container),
    )


def read_roles(roles_dir: Path) -> list[RoleMonitoring]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        Every ``web-*`` and ``svc-*`` role, sorted by name, pulled ones included.
    """
    return [
        read_role(path)
        for path in sorted(roles_dir.iterdir())
        if path.name.startswith(ROLE_PREFIXES) and (path / "meta").is_dir()
    ]


def _reason_errors(contract: Contract) -> list[str]:
    lowered = {
        "tier": contract.tier in (NONE, 0),
        "log": contract.log == NONE,
        "profile": contract.profile == EVENTS,
        "login_probe": not contract.login_probe,
    }
    errors = []
    for key, low in lowered.items():
        value = str(getattr(contract, key)).lower()
        if low and key not in contract.reasons:
            errors.append(f"{key}: {value} needs a reasons.{key}")
        if not low and key in contract.reasons:
            errors.append(f"reasons.{key} is left over, {key}: {value} needs none")
    return errors


def _tier_errors(monitoring: RoleMonitoring, today: dt.date) -> list[str]:
    contract = monitoring.contract
    probes = ", ".join(monitoring.probes)
    until = contract.until
    errors = []
    if contract.tier == NONE and probes:
        errors.append(f"tier: none, but these probes apply: {probes}")
    if contract.tier in (1, 2) and not probes:
        errors.append(
            f"tier: {contract.tier}, but no probe applies, so 0 is the highest tier"
        )
    if contract.tier == 0 and probes:
        if until is None:
            errors.append(
                f"tier: 0 needs a reasons.until, because these probes apply: {probes}"
            )
        elif until < today:
            errors.append(
                f"reasons.until {until} is in the past: raise the tier, or set a "
                "later day and say why in reasons.tier"
            )
    elif until is not None:
        errors.append("reasons.until is only for tier: 0 when a probe applies")
    return errors


def _source_errors(monitoring: RoleMonitoring, log: str) -> list[str]:
    if log == NONE:
        hidden = monitoring.container and monitoring.role != WATCHER
        silent = ["log: none, but the role has a container and so writes lines"]
        return silent if hidden else []
    errors = []
    if monitoring.contract.tier == NONE:
        errors.append(f"log: {log}, but tier: none stands for a role without lines")
    if log == STDOUT and not monitoring.container:
        errors.append("log: stdout, but the role has no container")
    if log != STDOUT and monitoring.container:
        errors.append(f"log: {log}, but the role has a container and so logs to stdout")
    return errors


def _log_errors(monitoring: RoleMonitoring) -> list[str]:
    contract = monitoring.contract
    sources = dict.fromkeys([contract.log, *contract.logs.values()])
    return [error for log in sources for error in _source_errors(monitoring, log)]


def _role_errors(monitoring: RoleMonitoring) -> list[str]:
    tier, log = monitoring.contract.tier, monitoring.contract.log
    if monitoring.role == WATCHER and tier != NONE:
        return [f"tier: {tier}, but the role does not collect itself, so tier: none"]
    if monitoring.role == REDIRECTS and log != PROXY:
        return [f"log: {log}, but the front proxy serves its redirects, so log: proxy"]
    return []


def contract_errors(monitoring: RoleMonitoring, today: dt.date) -> list[str]:
    """
    Args:
        monitoring: one role as :func:`read_role` returns it.
        today: the day the end dates are held against.

    Returns:
        One line per broken rule of the declared contract, each with the role
        name. Empty for an open role, which :func:`open_list_errors` judges.
    """
    if monitoring.contract is None:
        return monitoring.named(monitoring.faults)
    general = [*_tier_errors(monitoring, today), *_log_errors(monitoring)]
    return monitoring.named(
        [*_reason_errors(monitoring.contract), *(_role_errors(monitoring) or general)]
    )


def open_list_errors(
    roles: Iterable[RoleMonitoring],
    listed: Sequence[str],
    registered: Collection[str] = (),
) -> list[str]:
    """
    Args:
        roles: every role as :func:`read_roles` returns it.
        listed: the role names of the list of open roles.
        registered: the roles ``meta/official_roles.yml`` names, which exist
            even in a checkout that has not pulled them.

    Returns:
        One line per open role the list lacks and per entry that has to go.
    """
    by_name = {role.role: role for role in roles}
    errors = [
        f"{role.role}: {ROLE_FILE_META_SERVICES} has no {role.entity}.{KEY}.tier"
        for role in by_name.values()
        if role.open and role.role not in listed
    ]
    for name, count in Counter(listed).items():
        if count > 1:
            errors.append(f"{name}: stands {count} times in the list")
        if name in by_name:
            if not by_name[name].open:
                errors.append(f"{name}: stands in the list, but declares {KEY}")
        elif name not in registered:
            errors.append(f"{name}: stands in the list, but no such role exists")
    return errors
