from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from utils.packages.calls import STATE_ABSENT, STATE_PRESENT, ModuleCall
from utils.packages.pin_hosts import host_package

if TYPE_CHECKING:
    from utils.packages.pin import HostPackage

NO_FILE = {"rc": 1, "stderr": "cat: /x: No such file or directory", "failed": True}


def _numbers(text: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", text)]


def _order(version: str) -> tuple[int, list[int], list[int]]:
    epoch, colon, rest = version.rpartition(":")
    upstream, _dash, release = rest.rpartition("-")
    return int(epoch) if colon else 0, _numbers(upstream), _numbers(release)


class PackageHost:
    """A host whose package manager moves versions and refuses held packages.

    Args:
        pkg_mgr: ``apt``, ``dnf`` or ``dnf5``.
        versions: the installed version by package name.
        files: the text of the files the host has, by path.
        flags: dpkg's status letters behind the hold.
    """

    def __init__(
        self,
        pkg_mgr: str,
        versions: dict[str, str],
        files: dict[str, str],
        flags: str,
    ) -> None:
        self.pkg_mgr = pkg_mgr
        self.versions = versions
        self.files = files
        self.flags = flags
        self.selected: set[str] = set()
        self.calls: list[ModuleCall] = []
        self.failures: dict[str, dict[str, Any]] = {}
        self.leaves: str | None = None

    def read(self, name: str) -> HostPackage:
        return host_package(name, self.pkg_mgr, self.query)

    def held(self, name: str) -> bool:
        return self.read(name).held

    def query(self, argv: list[str]) -> dict[str, Any]:
        command = [arg for arg in argv if arg not in ("env", "LC_ALL=C")]
        if command[0] == "cat":
            text = self.files.get(command[-1])
            return NO_FILE if text is None else {"rc": 0, "stdout": text.rstrip("\n")}
        if command[0] == "dpkg":
            _dpkg, _option, installed, _gt, wanted = command
            return {"rc": 0 if _order(installed) > _order(wanted) else 1}
        if command[:2] == ["rpm", "--eval"]:
            _open, installed, _gt, wanted, *_rest = command[2].split('"')
            newer = _order(installed) > _order(wanted)
            return {"rc": 0, "stdout": "newer" if newer else "not"}
        name = command[-1]
        if name not in self.versions:
            missing = {
                "rpm": f"package {name} is not installed",
                "dpkg-query": f"dpkg-query: no packages found matching {name}",
            }
            return {"rc": 1, "stderr": missing[command[0]]}
        if command[0] == "rpm":
            return {"rc": 0, "stdout": self.versions[name]}
        want = "h" if name in self.selected else "i"
        return {"rc": 0, "stdout": f"{self.versions[name]}\t{want}{self.flags}"}

    def run(self, calls: list[ModuleCall]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for call in calls:
            self.calls.append(call)
            module = call.module.rsplit(".", maxsplit=1)[-1]
            result = self.failures.get(module) or getattr(self, "_" + module)(call.args)
            results.append({**result, "module": call.module})
            if result.get("failed"):
                break
        return results

    def _dpkg_selections(self, args: dict[str, Any]) -> dict[str, Any]:
        select = {"hold": self.selected.add, "install": self.selected.discard}
        select[args["selection"]](args["name"])
        return {"changed": True}

    def _ini_file(self, args: dict[str, Any]) -> dict[str, Any]:
        kept: list[str] = []
        section = ""
        for line in self.files.get(args["path"], "[main]").splitlines():
            section = line.strip("[]") if line.startswith("[") else section
            if section != args["section"] or not line.startswith(args["option"]):
                kept.append(line)
        if args["state"] == STATE_PRESENT:
            at = kept.index(f"[{args['section']}]") + 1
            kept.insert(at, f"{args['option']}={args['value']}")
        self.files[args["path"]] = "\n".join(kept)
        return {"changed": True}

    def _copy(self, args: dict[str, Any]) -> dict[str, Any]:
        self.files[args["dest"]] = args["content"]
        return {"changed": True}

    def _move(self, wanted: dict[str, str], allow_downgrade: bool) -> dict[str, Any]:
        """
        Args:
            wanted: the version to install by package name.
            allow_downgrade: the switch of the module. The dnf5 module compares
                version and release as one word and skips what it takes for older.
        """
        compare = _numbers if self.pkg_mgr == "dnf5" else _order
        down = any(
            compare(self.versions[name]) > compare(version)
            for name, version in wanted.items()
            if name in self.versions
        )
        if down and not allow_downgrade:
            return {"changed": False, "msg": "Nothing to do"}
        if any(self.held(name) for name in wanted):
            return {"failed": True, "msg": "held packages stay"}
        self.versions.update(wanted)
        return {"changed": True}

    def _apt(self, args: dict[str, Any]) -> dict[str, Any]:
        wanted = dict(spec.split("=") for spec in args["name"])
        return self._move(
            {name: self.leaves or version for name, version in wanted.items()},
            args["allow_downgrade"],
        )

    def _dnf(self, args: dict[str, Any]) -> dict[str, Any]:
        wanted = {}
        for spec in args["name"]:
            name, version, release = spec.rsplit("-", 2)
            wanted[name] = self.leaves or f"{version}-{release}"
        return self._move(wanted, args["allow_downgrade"])

    _dnf5 = _dnf

    def _package(self, args: dict[str, Any]) -> dict[str, Any]:
        if args["state"] != STATE_ABSENT:
            raise ValueError("a pinned package is never installed without its version")
        if any(self.held(name) for name in args["name"]):
            return {"failed": True, "msg": "held packages stay"}
        there = [self.versions.pop(name, None) for name in args["name"]]
        return {"changed": any(there)}
