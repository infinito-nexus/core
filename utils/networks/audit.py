"""IPv6 audit of the role tree.

Every ``roles/*/meta/networks.yml`` carries an ``ipv6`` block whose ``state``
gates dual-stack for the role's networks. This module validates that block,
collects the static findings that keep a role from ``verified``, and tells a
role without ``meta/networks.yml`` whether it has a network surface at all.
A role whose lifecycle is ``retired`` sits outside the rollout: it needs no
``ipv6`` block and is reported as ``retired`` without findings.

Used by the lints under ``tests/lint/ansible/roles/meta/`` and by
``cli contributing network ipv6 audit``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.lifecycle import RETIRED, retired
from utils.roles.mapping import ROLE_FILE_META_NETWORKS
from utils.roles.meta_lookup import get_role_lifecycle
from utils.tests.layout import LANGUAGES

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

ROLES_DIR = PROJECT_ROOT / "roles"

IPV6_KEY = "ipv6"
STATE_PENDING = "pending"
STATE_VERIFIED = "verified"
STATE_UNSUPPORTED = "unsupported"
STATES = (STATE_PENDING, STATE_VERIFIED, STATE_UNSUPPORTED)
NO_SURFACE = "no network surface"
UNDECLARED = "undeclared"

_KEYS = frozenset({"state", "issue", "pr", "workaround"})
_UPSTREAM_ISSUE = re.compile(r"https://[^\s/]+/\S+/issues/[1-9]\d*")
_UPSTREAM_PR = re.compile(r"https://[^\s/]+/\S+/(?:pull|pulls|merge_requests)/[1-9]\d*")
_CORE_ISSUE = re.compile(r"https://github\.com/infinito-nexus/core/issues/[1-9]\d*")

_FINDING_DIRS = ("templates", "vars")
_SURFACE_DIRS = (
    "templates",
    "vars",
    "defaults",
    "tasks",
    "handlers",
    "files",
    "filter_plugins",
    "library",
    "lookup_plugins",
)

_IPV4_ANY = re.compile(r"(?<![\w.-])0\.0\.0\.0(?![\d./-])")
_LOOPBACK_BIND = re.compile(
    r"(?i)\b(?:bind|listen)\w*\b[^\n]*?(?<!://)(?<![\w.])127\.0\.0\.1(?![\d./])"
)
_IPV6_ANY_BIND = re.compile(
    r"(?i)\b(?:bind|listen)\w*\b[^\n]*?(?<![\w:])\[?::(?![\w:])"
)
_BIND_ANY_CALL = re.compile(r"""\b(?:lookup|query)\(\s*['"]bind_any['"][^)]*\)""")
_RESOLVER_IPV6_OFF = re.compile(r"\bipv6=off\b")
_ALLOWLIST = re.compile(
    r"(?i)allow|trust|whitelist|relaynets|mynetworks|access-control|real_ip_from"
)
_IPV4_RANGE = re.compile(
    r"(?<![\w.])\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}/\d{1,2}\b|networks\.local\.subnet\b"
)
_IPV6_RANGE = re.compile(r"::|subnet6|ipv6|ip6\b|/64\b|/128\b")
_SURFACE = re.compile(
    r"(?i)\b(?:listen|bind|resolver|nftables|iptables|ip6tables|ipv4|ipv6|subnet)\b"
    r"|(?<![\w.])\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?![\w.])"
)
_JAVASCRIPT_SURFACE = re.compile(
    r"(?i)\b(?:dgram|resolver|nftables|iptables|ip6tables|ipv4|ipv6|subnet)\b"
    r"|\.listen\((?!\s*\))"
    r"|[\"'`/@]\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?![\w.])"
)
_ANSIBLE_PROSE = re.compile(r"^\s*(?:-\s+)?(?:name|listen):|^\s*#")
_NGINX_LISTEN = re.compile(
    r"^\s*listen\s+(?P<target>(?:\[::\]:)?\{\{.*?\}\}|[^\s;{]+)(?P<flags>[^;\n]*)"
)
_LISTEN_IPV4 = re.compile(r"(?:(?:\*|0\.0\.0\.0):)?(?P<port>\d+)")
_LISTEN_IPV6 = re.compile(r"\[::\]:(?P<port>\d+|\{\{.*\}\})")
_LISTEN_EXPRESSION = re.compile(r"\{\{.*\}\}")
_LISTEN_UDP = re.compile(r"\b(?:udp|quic)\b")
_LISTEN_DUAL = re.compile(r"\bipv6only=off\b")
LISTEN_WITHOUT_IPV6 = "listen without IPv6 twin"
LISTEN_WITHOUT_IPV4 = "listen without IPv4 twin"


@dataclass(frozen=True)
class RoleAudit:
    """One row of the audit report.

    Args:
        role: the role directory name.
        state: an ``ipv6.state``, ``UNDECLARED`` for a role with a network
            surface but no ``meta/networks.yml``, ``NO_SURFACE``, or
            ``RETIRED`` for a role whose lifecycle is retired.
        findings: the static findings, as ``<path>:<line>: <kind>``.
        schema: the schema errors of the ``ipv6`` block.
    """

    role: str
    state: str
    findings: tuple[str, ...]
    schema: tuple[str, ...]


def schema_errors(block: object) -> list[str]:
    """Why an ``ipv6`` block of ``meta/networks.yml`` is invalid.

    Args:
        block: the value of the ``ipv6`` key, ``None`` when it is missing.

    Returns:
        One message per violation; empty for a valid block.
    """
    if block is None:
        return ["ipv6.state is missing"]
    if not isinstance(block, dict):
        return [f"ipv6 must be a mapping, got {type(block).__name__}"]
    errors = [f"ipv6.{key} is not a known key" for key in sorted(set(block) - _KEYS)]
    state = block.get("state")
    if state is None:
        errors.append("ipv6.state is missing")
    elif state not in STATES:
        errors.append(f"ipv6.state {state!r} is not one of {', '.join(STATES)}")
    if state == STATE_UNSUPPORTED and block.get("issue") is None:
        errors.append(f"ipv6.issue is required for {STATE_UNSUPPORTED}")
    for key, pattern, what in (
        ("issue", _UPSTREAM_ISSUE, "an upstream issue URL"),
        ("pr", _UPSTREAM_PR, "an upstream pull request URL"),
    ):
        value = block.get(key)
        if value is not None and not (
            isinstance(value, str) and pattern.fullmatch(value)
        ):
            errors.append(f"ipv6.{key} {value!r} is not {what}")
    if "workaround" in block:
        workarounds = block["workaround"]
        if not isinstance(workarounds, list) or not workarounds:
            errors.append("ipv6.workaround must be a non-empty list of issue URLs")
        else:
            errors.extend(
                f"ipv6.workaround {entry!r} is not an infinito-nexus/core issue URL"
                for entry in workarounds
                if not (isinstance(entry, str) and _CORE_ISSUE.fullmatch(entry))
            )
    return errors


def _listen_key(port: str, flags: str) -> tuple[str, str]:
    protocol = "udp" if _LISTEN_UDP.search(flags) else "tcp"
    return protocol, " ".join(port.split())


def listen_pair_findings(lines: list[str]) -> list[tuple[int, str]]:
    """The nginx ``listen`` directives of one file that serve one family only.

    nginx opens ``[::]:<port>`` with ``IPV6_V6ONLY``, so every port needs an
    IPv4 ``listen`` (the bare port, ``*:`` or ``0.0.0.0:``) and its
    ``[::]:<port>`` twin, unless the IPv6 one sets ``ipv6only=off``. A target
    that is a whole Jinja expression counts as a port, too, except in a file
    that calls ``bind_any``, where it may stand for the targets of both
    families: there it only pairs a ``[::]:`` twin of the same expression.

    Args:
        lines: the file content, one entry per line.

    Returns:
        ``(line, kind)`` per unpaired ``listen``, ``line`` counted from 1.
    """
    ipv4: dict[tuple[str, str], list[int]] = {}
    ipv4_expressions: set[tuple[str, str]] = set()
    ipv6: dict[tuple[str, str], list[int]] = {}
    dual: set[tuple[str, str]] = set()
    calls_bind_any = any(_BIND_ANY_CALL.search(line) for line in lines)
    for number, line in enumerate(lines, start=1):
        match = _NGINX_LISTEN.match(line)
        if not match:
            continue
        target, flags = match["target"], match["flags"]
        if found := _LISTEN_IPV6.fullmatch(target):
            key = _listen_key(found["port"], flags)
            ipv6.setdefault(key, []).append(number)
            if _LISTEN_DUAL.search(flags):
                dual.add(key)
        elif found := _LISTEN_IPV4.fullmatch(target):
            ipv4.setdefault(_listen_key(found["port"], flags), []).append(number)
        elif _LISTEN_EXPRESSION.fullmatch(target):
            key = _listen_key(target, flags)
            if calls_bind_any:
                ipv4_expressions.add(key)
            else:
                ipv4.setdefault(key, []).append(number)
    findings = [
        (number, LISTEN_WITHOUT_IPV6)
        for key, numbers in ipv4.items()
        if key not in ipv6
        for number in numbers
    ]
    findings.extend(
        (number, LISTEN_WITHOUT_IPV4)
        for key, numbers in ipv6.items()
        if key not in ipv4 and key not in ipv4_expressions and key not in dual
        for number in numbers
    )
    return findings


def text_findings(text: str) -> list[tuple[int, str]]:
    """The static IPv6 findings of one file.

    Args:
        text: the file content.

    Returns:
        ``(line, kind)`` per finding, ``line`` counted from 1.
    """
    lines = text.splitlines()
    findings: list[tuple[int, str]] = []
    for number, line in enumerate(lines, start=1):
        if _IPV4_ANY.search(line):
            findings.append((number, "0.0.0.0 bind"))
        if _LOOPBACK_BIND.search(line):
            findings.append((number, "127.0.0.1 bind"))
        if _IPV6_ANY_BIND.search(_BIND_ANY_CALL.sub("", line)):
            findings.append((number, ":: bind"))
        if _RESOLVER_IPV6_OFF.search(line):
            findings.append((number, "ipv6=off resolver"))
        if (
            _ALLOWLIST.search(line)
            and _IPV4_RANGE.search(line)
            and not _IPV6_RANGE.search(line)
        ):
            findings.append((number, "IPv4-only allowlist"))
    findings.extend(listen_pair_findings(lines))
    return sorted(findings, key=lambda finding: finding[0])


def _files_under(role_dir: Path, subdirs: Iterable[str]) -> Iterator[Path]:
    for subdir in subdirs:
        root = role_dir / subdir
        if root.is_dir():
            yield from sorted(p for p in root.rglob("*") if p.is_file())


def _text_of(path: Path) -> str | None:
    try:
        return read_text(str(path))
    except (UnicodeDecodeError, PermissionError):
        return None


def role_findings(role_dir: Path) -> list[str]:
    """The static IPv6 findings in a role's templates and vars.

    Args:
        role_dir: the role directory.

    Returns:
        ``<path>:<line>: <kind>`` per finding, the path relative to the
        repository root.
    """
    findings: list[str] = []
    for path in _files_under(role_dir, _FINDING_DIRS):
        text = _text_of(path)
        if text is None:
            continue
        relative = path.relative_to(PROJECT_ROOT).as_posix()
        findings.extend(
            f"{relative}:{line}: {kind}" for line, kind in text_findings(text)
        )
    return findings


def _surface_of(path: Path) -> re.Pattern[str]:
    if path.name.removesuffix(".j2").endswith(LANGUAGES["javascript"]):
        return _JAVASCRIPT_SURFACE
    return _SURFACE


def has_network_surface(role_dir: Path) -> bool:
    """Whether a role holds listen, bind, address, resolver or firewall code.

    The role's ``tests/`` folder does not count: its Playwright specs run in
    the test runner's browser, never on the host. In JavaScript ``bind`` ties
    a function to its object, a ``listen`` method can add browser events and
    an SVG path can spell four dotted numbers, so there ``bind`` does not
    count, ``.listen(`` counts with an argument, and an address counts where
    it opens a string or follows ``/`` or ``@``.

    Args:
        role_dir: the role directory.
    """
    for path in _files_under(role_dir, _SURFACE_DIRS):
        text = _text_of(path)
        if text is None:
            continue
        surface = _surface_of(path)
        if any(
            surface.search(line)
            for line in text.splitlines()
            if not _ANSIBLE_PROSE.match(line)
        ):
            return True
    return False


def ipv6_block(role_dir: Path) -> tuple[bool, object]:
    """The ``ipv6`` block of a role's ``meta/networks.yml``.

    Args:
        role_dir: the role directory.

    Returns:
        ``(declared, block)``: ``declared`` is whether the role has a
        ``meta/networks.yml``; ``block`` is its ``ipv6`` value or ``None``.
    """
    path = role_dir / ROLE_FILE_META_NETWORKS
    if not path.is_file():
        return False, None
    data = load_yaml_any(str(path), default_if_missing=None)
    return True, data.get(IPV6_KEY) if isinstance(data, dict) else None


def audit_role(role_dir: Path) -> RoleAudit:
    """Audit one role.

    Args:
        role_dir: the role directory.
    """
    if retired(get_role_lifecycle(role_dir)):
        return RoleAudit(role_dir.name, RETIRED, (), ())
    declared, block = ipv6_block(role_dir)
    findings = tuple(role_findings(role_dir))
    if not declared:
        state = UNDECLARED if has_network_surface(role_dir) else NO_SURFACE
        return RoleAudit(role_dir.name, state, findings, ())
    schema = tuple(schema_errors(block))
    state = block.get("state") if isinstance(block, dict) else None
    return RoleAudit(
        role_dir.name, state if state in STATES else UNDECLARED, findings, schema
    )


def audit_roles(roles_dir: Path) -> list[RoleAudit]:
    """Audit every role.

    Args:
        roles_dir: the roles tree.
    """
    return [
        audit_role(role_dir)
        for role_dir in sorted(p for p in roles_dir.iterdir() if p.is_dir())
    ]
