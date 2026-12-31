from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from utils.packages.calls import STATE_ABSENT, STATE_PRESENT, ModuleCall, package_call
from utils.packages.outcome import failure_reason
from utils.packages.pin import PINNED_PACKAGE, HostPackage, Pin, PinError

if TYPE_CHECKING:
    from collections.abc import Callable

    Result = dict[str, Any]


def _failed(results: list[Result]) -> bool:
    return any(result.get("failed") for result in results)


def _failure(msg: str) -> Result:
    return {"failed": True, "msg": msg, "module": PINNED_PACKAGE}


def _install_call(pin: Pin, packages: list[HostPackage]) -> ModuleCall:
    calls = [package.install(pin.version, pin.allow_downgrade) for package in packages]
    names = [name for call in calls for name in call.args["name"]]
    return replace(calls[0], args={**calls[0].args, "name": names})


def _refuse_downgrade(pin: Pin, packages: list[HostPackage]) -> None:
    for package in packages:
        if package.version is not None and package.newer_than(pin.version):
            raise PinError(
                f"{package.name} {package.version} is installed and the declaration "
                f"asks for the older {pin.version}. Declare 'allow_downgrade: true' "
                f"next to the version to move it down."
            )


def _require_holdable(packages: list[HostPackage]) -> None:
    """
    Raises:
        PinError: the host's hold file cannot be rewritten. Noticed only after
            the install, the package would stay without a hold.
    """
    for package in packages:
        package.release()


def _install_failure(pin: Pin, result: Result) -> Result:
    details = [failure_reason(result)]
    details.extend(str(failure).strip() for failure in result.get("failures") or [])
    return {
        **result,
        "msg": f"{', '.join(pin.names)} {pin.version} is not {STATE_PRESENT}: "
        f"{' '.join(details)}",
    }


class PinRun:
    """
    Args:
        read: the package of that name as the host has it now.
        run: runs module calls in order and stops at the first that fails.
        check_mode: whether to name a move instead of making it. The modules
            cannot predict it, because the hold they meet is still in place.
    """

    def __init__(
        self,
        read: Callable[[str], HostPackage],
        run: Callable[[list[ModuleCall]], list[Result]],
        check_mode: bool,
    ) -> None:
        self._read = read
        self._run = run
        self._check_mode = check_mode

    def install(self, pin: Pin) -> list[Result]:
        """
        Raises:
            PinError: a newer version is installed and the pin does not allow
                moving it down, the host cannot hold the package, or its answer
                cannot be read.
        """
        packages = [self._read(name) for name in pin.names]
        if all(p.settled and p.version == pin.version for p in packages):
            return self._hold(pin.names) or [self._said(pin, "is already held")]
        if not pin.allow_downgrade:
            _refuse_downgrade(pin, packages)
        _require_holdable(packages)
        if self._check_mode:
            return [{**self._said(pin, "would be installed"), "changed": True}]
        results, _released = self._move(pin.names, _install_call(pin, packages))
        if _failed(results):
            results = [
                _install_failure(pin, result) if result.get("failed") else result
                for result in results
            ]
            return [*results, *self._hold(pin.names)]
        return [
            *results,
            *self._each(
                pin.names,
                lambda p: [*self._held(p), *self._difference(pin, p)],
            ),
        ]

    def remove(self, names: tuple[str, ...]) -> list[Result]:
        """
        Raises:
            PinError: the host's answer cannot be read.
        """
        packages = [self._read(name) for name in names]
        if self._check_mode and any(package.held for package in packages):
            msg = f"{', '.join(names)} would be removed"
            return [{"changed": True, "msg": msg, "module": PINNED_PACKAGE}]
        results, released = self._move(names, package_call(list(names), STATE_ABSENT))
        return [*results, *self._hold(released)]

    def _said(self, pin: Pin, what: str) -> Result:
        msg = f"{', '.join(pin.names)} {pin.version} {what}"
        return {"changed": False, "msg": msg, "module": PINNED_PACKAGE}

    def _move(
        self, names: tuple[str, ...], change: ModuleCall
    ) -> tuple[list[Result], tuple[str, ...]]:
        results: list[Result] = []
        released: list[str] = []
        for name in names:
            if _failed(results):
                break
            try:
                package = self._read(name)
            except PinError as exc:
                results.append(_failure(str(exc)))
                break
            if package.held:
                released.append(name)
                results.extend(self._run(package.release()))
        if not _failed(results):
            results.extend(self._run([change]))
        return results, tuple(released)

    def _hold(self, names: tuple[str, ...]) -> list[Result]:
        return self._each(names, self._held)

    def _each(
        self, names: tuple[str, ...], step: Callable[[HostPackage], list[Result]]
    ) -> list[Result]:
        """
        Args:
            names: the packages to read again, one after the other.
            step: what to do with each. A package that cannot be read or held
                becomes a failed result and leaves the others their step.
        """
        results: list[Result] = []
        for name in names:
            try:
                results.extend(step(self._read(name)))
            except PinError as exc:
                results.append(_failure(str(exc)))
        return results

    def _held(self, package: HostPackage) -> list[Result]:
        return [] if package.version is None else self._run(package.hold())

    def _difference(self, pin: Pin, package: HostPackage) -> list[Result]:
        if package.version == pin.version:
            return []
        return [
            _failure(
                f"{package.name} is at {package.version} after the install, "
                f"declared is {pin.version}. Declare the version as the package "
                f"manager prints it, with an epoch it may have."
            )
        ]
