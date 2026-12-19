"""Runtime-context helpers for the dev/CI compose stack."""

from __future__ import annotations

import os
import sys

from utils.env.handlers.infinito.cache import paths

_NOTICED: set[str] = set()


def infra_owns_cache() -> bool:
    """True iff the infra runner marked the cache base as its own."""
    return (paths.base() / "infra.owner").is_file()


def _declared(name: str) -> bool | None:
    """Explicit capability declaration, or None when it is left to the default."""
    raw = (os.environ.get(name) or "").strip()
    if raw == "true":
        return True
    if raw == "false":
        return False
    return None


class Profile:
    """Runtime identity and the capability decisions derived from it."""

    def is_ci(self) -> bool:
        """True when any standard CI signal is set."""
        return (
            os.environ.get("GITHUB_ACTIONS") == "true"
            or os.environ.get("INFINITO_RUNNING_ON_GITHUB") == "true"
            or os.environ.get("CI") == "true"
        )

    def runs_on_github(self) -> bool:
        """True on a real GitHub runner; act and generic CI are not that."""
        return os.environ.get("INFINITO_RUNNING_ON_GITHUB") == "true"

    def cache_stack_enabled(self) -> bool:
        """True iff the pull-through cache stack should be loaded."""
        if infra_owns_cache():
            if not _NOTICED:
                _NOTICED.add("infra.owner")
                print(
                    f"NOTICE: the infra runner owns {paths.base()} (infra.owner); "
                    "the legacy cache stack stays off",
                    file=sys.stderr,
                )
            return False
        declared = _declared("INFINITO_CACHE_STACK")
        return (not self.is_ci()) if declared is None else declared

    def gpu_reservable(self) -> bool:
        """True iff the docker daemon registers an NVIDIA runtime."""
        return (os.environ.get("INFINITO_GPU_COUNT") or "0").strip() not in ("", "0")

    def image_mirror_enabled(self) -> bool:
        """True iff image references should be rewritten to the GHCR mirror."""
        declared = _declared("INFINITO_GHCR_MIRROR")
        return self.runs_on_github() if declared is None else declared

    def docker_root_ephemeral(self) -> bool:
        """True iff the docker data root may be wiped when the stack goes down."""
        return self.runs_on_github()

    def instance(self) -> int:
        """Slot index of this checkout; 0 is the primary one.

        Bookkeeping only: the compose layering below keys off the concrete
        resources a worktree was handed, never off this number, so a stray
        slot cannot make compose demand a value nobody set.
        """
        raw = (os.environ.get("INFINITO_INSTANCE") or "0").strip()
        return int(raw) if raw.isdigit() else 0

    def shared_git_dir(self) -> str:
        """Path of the checkout's shared .git directory, empty when it owns one."""
        return (os.environ.get("INFINITO_GIT_COMMON_DIR") or "").strip()

    def shared_cache_network(self) -> str:
        """Docker network of a cache stack owned elsewhere, empty when unset."""
        return (os.environ.get("INFINITO_CACHE_NETWORK") or "").strip()

    def owns_cache_stack(self) -> bool:
        """True iff this instance runs the cache stack rather than sharing it."""
        return self.cache_stack_enabled() and not self.shared_cache_network()

    def shared_package_cache(self) -> str:
        """Shared package and tool cache folder the runner mounts, empty when unset."""
        return (os.environ.get("INFINITO_CACHE_SHARED_HOST_PATH") or "").strip()

    def host_pacman_cache(self) -> str:
        """Host pacman cache the runner mounts read-only, empty when there is none."""
        return (os.environ.get("INFINITO_CACHE_HOST_PACMAN_PATH") or "").strip()

    def ipv6_stack(self) -> bool:
        """True iff INFINITO_IP_FLAVOR is standard, whose bridge carries an IPv6 /64.

        Raises:
            SystemExit: the flavor is neither legacy nor standard.
        """
        flavor = (os.environ.get("INFINITO_IP_FLAVOR") or "").strip()
        if flavor not in ("", "legacy", "standard"):
            raise SystemExit(
                f"INFINITO_IP_FLAVOR must be legacy or standard, not {flavor!r}"
            )
        return flavor == "standard"
