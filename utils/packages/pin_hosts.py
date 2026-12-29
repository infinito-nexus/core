from __future__ import annotations

import configparser
import re
import tomllib
from typing import TYPE_CHECKING, Any

from utils.packages.calls import (
    EXTERNAL_FETCH,
    MANAGER_ARGS,
    STATE_ABSENT,
    STATE_PRESENT,
    ModuleCall,
    write_call,
)
from utils.packages.installed import (
    C_LOCALE,
    GONE,
    INSTALLED,
    QUERIES,
    installed_version_argv,
)
from utils.packages.pin import HostPackage, PinError

if TYPE_CHECKING:
    from collections.abc import Callable

    Query = Callable[[list[str]], dict[str, Any]]

DNF_CONF = "/etc/dnf/dnf.conf"
DNF_MAIN = "main"
DNF_EXCLUDES = "excludepkgs"

VERSIONLOCK = "/etc/dnf/versionlock.toml"
VERSIONLOCK_VERSION = 'version = "1.0"'
_LOCK_START = re.compile(r"^(?=[ \t]*\[\[[ \t]*packages[ \t]*\]\])", re.MULTILINE)


def _database_lines(name: str, pkg_mgr: str, result: dict[str, Any]) -> list[str]:
    """
    Args:
        name: the package the database was asked about.
        pkg_mgr: the key of :data:`~utils.packages.installed.QUERIES`.
        result: the query's command result.

    Returns:
        the distinct lines printed, empty when the package is unknown.

    Raises:
        PinError: the answer cannot be read. Guessing "not installed" would
            skip the check that keeps a newer version from being replaced.
    """
    stdout = str(result.get("stdout") or "").splitlines()
    stderr = str(result.get("stderr") or "").splitlines()
    if QUERIES[pkg_mgr].missing.format(name) in [*stdout, *stderr]:
        return []
    if result.get("rc") != 0 or not stdout:
        reason = " ".join(stderr) or result.get("msg") or "no answer"
        raise PinError(f"The installed version of {name} cannot be read: {reason}")
    return sorted(set(stdout))


def _only(name: str, versions: list[str]) -> str:
    if len(versions) != 1:
        raise PinError(
            f"{name} is installed in several versions ({', '.join(versions)}), "
            "so none of them can be held."
        )
    return versions[0]


def _file_text(path: str, query: Query) -> str:
    """
    Raises:
        PinError: the file exists but cannot be read. Taking it for empty would
            drop what it holds for other packages.
    """
    result = query([*C_LOCALE, "cat", "--", path])
    if result.get("rc") == 0:
        return str(result.get("stdout") or "")
    reason = str(result.get("stderr") or result.get("msg") or "no answer")
    if reason.endswith("No such file or directory"):
        return ""
    raise PinError(f"{path} cannot be read: {reason}")


class AptPackage(HostPackage):
    def __init__(self, name: str, query: Query) -> None:
        self.name = name
        self._query = query
        self.version, self.settled, self.held = self._read()

    def _read(self) -> tuple[str | None, bool, bool]:
        argv = [*C_LOCALE, *installed_version_argv(self.name)]
        lines = _database_lines(self.name, "apt", self._query(argv))
        entries = [line.split("\t", maxsplit=1) for line in lines]
        held = any(flags.startswith("h") for _version, flags in entries)
        present = [
            (flags[1:].rstrip(), version)
            for version, flags in entries
            if flags[1:].rstrip() not in GONE
        ]
        if not present:
            return None, False, held
        version = _only(self.name, sorted({version for _state, version in present}))
        return version, all(state == INSTALLED for state, _version in present), held

    def newer_than(self, version: str) -> bool:
        result = self._query(
            ["dpkg", "--compare-versions", str(self.version), "gt", version]
        )
        if result.get("rc") not in (0, 1):
            raise PinError(
                f"dpkg cannot compare {self.name} {self.version} with {version}."
            )
        return result["rc"] == 0

    def release(self) -> list[ModuleCall]:
        return [self._select("install")]

    def install(self, version: str, allow_downgrade: bool) -> ModuleCall:
        return ModuleCall(
            "ansible.builtin.apt",
            {
                "name": [f"{self.name}={version}"],
                "state": STATE_PRESENT,
                "update_cache": True,
                "allow_downgrade": allow_downgrade,
                **MANAGER_ARGS["apt"],
            },
            retry=EXTERNAL_FETCH,
        )

    def hold(self) -> list[ModuleCall]:
        return [] if self.held else [self._select("hold")]

    def _select(self, selection: str) -> ModuleCall:
        return ModuleCall(
            "ansible.builtin.dpkg_selections",
            {"name": self.name, "selection": selection},
        )


class _RpmPackage(HostPackage):
    module: str

    def __init__(self, name: str, query: Query) -> None:
        self.name = name
        self._query = query
        self.version = self._read()
        self.settled = self.version is not None

    def _read(self) -> str | None:
        argv = [*C_LOCALE, "rpm", "--query", "--queryformat=%{EVR}\n", self.name]
        lines = _database_lines(self.name, "dnf", self._query(argv))
        return _only(self.name, lines).removeprefix("0:") if lines else None

    def newer_than(self, version: str) -> bool:
        result = self._query(
            ["rpm", "--eval", f'%[v"{self.version}" > v"{version}" ? "newer" : "not"]']
        )
        answer = str(result.get("stdout") or "").strip()
        if answer not in ("newer", "not"):
            raise PinError(
                f"rpm cannot compare {self.name} {self.version} with {version}."
            )
        return answer == "newer"

    def install(self, version: str, allow_downgrade: bool) -> ModuleCall:
        return ModuleCall(
            self.module,
            {
                "name": [f"{self.name}-{version}"],
                "state": STATE_PRESENT,
                "update_cache": True,
                "allow_downgrade": allow_downgrade,
            },
            retry=EXTERNAL_FETCH,
        )


class DnfPackage(_RpmPackage):
    """Held by ``excludepkgs``, dnf4 has no version lock without a plugin."""

    module = "ansible.builtin.dnf"

    def __init__(self, name: str, query: Query) -> None:
        super().__init__(name, query)
        parser = configparser.ConfigParser(
            interpolation=None, strict=False, allow_no_value=True
        )
        try:
            parser.read_string(_file_text(DNF_CONF, query))
        except configparser.Error as exc:
            raise PinError(f"{DNF_CONF} cannot be read: {exc}") from exc
        self._value = parser.get(DNF_MAIN, DNF_EXCLUDES, fallback=None) or ""
        self._excludes = [name for name in re.split(r"[,\s]+", self._value) if name]
        self.held = name in self._excludes

    def release(self) -> list[ModuleCall]:
        return [self._exclude([name for name in self._excludes if name != self.name])]

    def hold(self) -> list[ModuleCall]:
        return [] if self.held else [self._exclude([*self._excludes, self.name])]

    def _exclude(self, names: list[str]) -> ModuleCall:
        """
        Raises:
            PinError: the option runs over several lines. ini_file replaces its
                first line only, so the others would stay in the file.
        """
        if "\n" in self._value:
            raise PinError(f"{DNF_EXCLUDES} in {DNF_CONF} must stand on one line.")
        return ModuleCall(
            "community.general.ini_file",
            {
                "path": DNF_CONF,
                "section": DNF_MAIN,
                "option": DNF_EXCLUDES,
                "value": ",".join(names) if names else None,
                "state": STATE_PRESENT if names else STATE_ABSENT,
                "no_extra_spaces": True,
            },
        )


class Dnf5Package(_RpmPackage):
    module = "ansible.builtin.dnf5"

    def install(self, version: str, allow_downgrade: bool) -> ModuleCall:
        """
        Args:
            version: the version to bring in.
            allow_downgrade: ignored. Without the switch the module compares
                version and release as one word (dnf5 issue 1104) and skips the
                move from 2.0-3 to 2.0.1-1. A real downgrade never gets here,
                :class:`~utils.packages.pin_run.PinRun` refuses it.
        """
        del allow_downgrade
        return super().install(version, allow_downgrade=True)

    def __init__(self, name: str, query: Query) -> None:
        super().__init__(name, query)
        self._text = _file_text(VERSIONLOCK, query)
        self._locks = [lock for lock in self._packages(self._text) if self._mine(lock)]
        self.held = bool(self._locks)

    def release(self) -> list[ModuleCall]:
        return [write_call(VERSIONLOCK, self._others())]

    def hold(self) -> list[ModuleCall]:
        epoch = "" if ":" in str(self.version) else "0:"
        lock = (
            "[[packages]]\n"
            f'name = "{self.name}"\n'
            "[[packages.conditions]]\n"
            'key = "evr"\n'
            'comparator = "="\n'
            f'value = "{epoch}{self.version}"\n'
        )
        if self._locks == self._packages(lock):
            return []
        return [write_call(VERSIONLOCK, self._others() + lock)]

    def _mine(self, lock: dict[str, Any]) -> bool:
        return lock.get("name") == self.name

    def _others(self) -> str:
        """
        Raises:
            PinError: the locks stand in one inline array. They cannot be taken
                out one by one, and a table after them is no valid TOML.
        """
        head, *locks = _LOCK_START.split(self._text)
        if self._packages(head):
            raise PinError(
                f"{VERSIONLOCK} must hold each lock as a [[packages]] table."
            )
        if not re.search(r"^[ \t]*version[ \t]*=", head, re.MULTILINE):
            head = f"{VERSIONLOCK_VERSION}\n{head}"
        kept = [lock for lock in locks if not self._mine(self._packages(lock)[0])]
        return "".join(f"{part.strip()}\n" for part in (head, *kept))

    def _packages(self, text: str) -> list[dict[str, Any]]:
        try:
            return tomllib.loads(text).get("packages", [])
        except tomllib.TOMLDecodeError as exc:
            raise PinError(f"{VERSIONLOCK} cannot be read: {exc}") from exc


HOST_PACKAGES: dict[str, Callable[[str, Query], HostPackage]] = {
    "apt": AptPackage,
    "dnf": DnfPackage,
    "dnf5": Dnf5Package,
}


def host_package(name: str, pkg_mgr: str, query: Query) -> HostPackage:
    """
    Raises:
        PinError: *pkg_mgr* cannot hold a version, or the host's answer about
            the package cannot be read.
    """
    if pkg_mgr not in HOST_PACKAGES:
        raise PinError(
            f"The package manager {pkg_mgr or '(fact missing)'} cannot hold a version "
            f"of {name}, only {', '.join(HOST_PACKAGES)} can."
        )
    return HOST_PACKAGES[pkg_mgr](name, query)
