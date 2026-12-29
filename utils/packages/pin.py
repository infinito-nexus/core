from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from utils.packages.calls import ModuleCall
from utils.packages.installed import PLAIN_NAME

if TYPE_CHECKING:
    from collections.abc import Mapping

PINNED_PACKAGE = "pinned_package"
"""Marker module of a pinned install. Which modules it takes depends on what the
host has installed, so the action plugin swaps it for a
:class:`~utils.packages.pin_run.PinRun`."""

PIN_KEYS: frozenset[str] = frozenset({"version", "allow_downgrade"})

UNPINNABLE_REPO_KEYS: frozenset[str] = frozenset({"enable_existing", "pacman_section"})


class PinError(RuntimeError):
    pass


@dataclass(frozen=True)
class VersionForm:
    """
    Args:
        pattern: matches the whole version, without wildcards and without
            an epoch of 0, which no package database prints.
        example: a version of that form, named in a refusal.
    """

    pattern: re.Pattern[str]
    example: str


VERSION_FORMS: dict[str, VersionForm] = {
    "Debian": VersionForm(re.compile(r"(?:[1-9]\d*:)?\d[A-Za-z0-9.+~-]*"), "1.4.2-1"),
    "RedHat": VersionForm(
        re.compile(r"(?:[1-9]\d*:)?[A-Za-z0-9._+~^]+-[A-Za-z0-9._+~^]+"),
        "1.4.2-1.el10",
    ),
}


@dataclass(frozen=True)
class Pin:
    """
    Args:
        names: the packages that move together, all at the same version.
        version: the full version in the family's :class:`VersionForm`.
        allow_downgrade: whether a newer installed version may be replaced.
    """

    names: tuple[str, ...]
    version: str
    allow_downgrade: bool = False


class HostPackage(Protocol):
    name: str
    version: str | None
    settled: bool
    held: bool

    def newer_than(self, version: str) -> bool: ...

    def release(self) -> list[ModuleCall]: ...

    def install(self, version: str, allow_downgrade: bool) -> ModuleCall: ...

    def hold(self) -> list[ModuleCall]: ...


def is_expression(value: Any) -> bool:
    return isinstance(value, str) and "{{" in value


def pinned_call(
    names: list[str], state: str, version: str, allow_downgrade: bool | str
) -> ModuleCall:
    """
    Args:
        names: the packages that move together.
        state: the state the packages are brought into.
        version: the declared version, possibly a Jinja expression.
        allow_downgrade: the declared switch, possibly a Jinja expression.
    """
    return ModuleCall(
        PINNED_PACKAGE,
        {
            "name": names,
            "state": state,
            "version": version,
            "allow_downgrade": allow_downgrade,
        },
    )


def version_fault(family: str, version: Any) -> str | None:
    """
    Args:
        family: the ``os_family`` the version is declared for.
        version: the rendered version.

    Returns:
        why *version* names no exact version on *family*, None when it does.
    """
    form = VERSION_FORMS.get(family)
    if form is None:
        return (
            f"version cannot be held on {family}, only on {', '.join(VERSION_FORMS)}."
        )
    if not isinstance(version, str) or not form.pattern.fullmatch(version):
        return (
            f"version must be the full quoted version of a {family} package, "
            f"such as '{form.example}', got {version!r}."
        )
    return None


def _switch_fault(entry: Mapping[str, Any]) -> str | None:
    switch = entry.get("allow_downgrade", False)
    if "version" not in entry:
        return (
            "allow_downgrade needs a version next to it."
            if "allow_downgrade" in entry
            else None
        )
    if not isinstance(switch, bool) and not is_expression(switch):
        return f"allow_downgrade must be a boolean, got {switch!r}."
    return None


def entry_fault(
    family: str, entry: Mapping[str, Any], names: list[str], source_is_repo: bool
) -> str | None:
    """
    Args:
        family: the ``os_family`` the entry is declared for.
        entry: one distro entry of a ``meta/packages.yml``.
        names: the entry's package names.
        source_is_repo: whether the distribution's package manager installs it.

    Returns:
        why the entry's pin cannot work, None when it can or there is none.
    """
    if "version" not in entry:
        return _switch_fault(entry)
    if family not in VERSION_FORMS:
        return version_fault(family, entry["version"])
    if not source_is_repo:
        return "version needs source 'repo', no other source offers old versions."
    if not names or not all(PLAIN_NAME.fullmatch(name) for name in names):
        return f"version pins plain package names, at least one, got {names!r}."
    unpinnable = sorted(set(entry.get("repo") or {}) & UNPINNABLE_REPO_KEYS)
    if unpinnable:
        return f"version cannot be combined with repo.{unpinnable[0]}."
    if not is_expression(entry["version"]):
        fault = version_fault(family, entry["version"])
        if fault:
            return fault
    return _switch_fault(entry)
