from __future__ import annotations

import os
import time
from pathlib import Path

DOCKER = Path(__file__).parent / "docker.sh"
WAIT_SECONDS = 60


class Registry:
    """
    Args:
        base: empty directory for the faked ``docker`` and its registry.
    """

    def __init__(self, base: Path) -> None:
        self.root = base / "registry"
        self.bin = base / "registry-bin"
        for name in ("tags", "hold", "broken"):
            (self.root / name).mkdir(parents=True)
        self.bin.mkdir()
        (self.bin / "docker").symlink_to(DOCKER)

    def env(self) -> dict[str, str]:
        """
        Returns:
            The variables that put the faked ``docker`` first.
        """
        return {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_REGISTRY": str(self.root),
        }

    def _tag(self, reference: str) -> Path:
        return self.root / "tags" / reference.replace("/", "_")

    def push(self, reference: str, *architectures: str) -> None:
        """
        Args:
            reference: the full image reference.
            architectures: what the tag serves from now on.
        """
        self._tag(reference).write_text("".join(f"{a}\n" for a in architectures))

    def serves(self, reference: str) -> list[str]:
        """
        Args:
            reference: the full image reference.

        Returns:
            The architectures of the tag; empty while it does not exist.
        """
        tag = self._tag(reference)
        if not tag.exists():
            return []
        held = tag.read_text()  # nocheck: cache-read  rewritten while a test runs
        return held.split()

    def hold(self, distro: str) -> None:
        """
        Args:
            distro: the distribution whose build stays unfinished.
        """
        (self.root / "hold" / distro).touch()

    def release(self, distro: str) -> None:
        """
        Args:
            distro: the distribution whose held build may finish.
        """
        (self.root / "hold" / distro).unlink()

    def fail(self, distro: str) -> None:
        """
        Args:
            distro: the distribution whose build fails.
        """
        (self.root / "broken" / distro).touch()

    def until_served(self, reference: str) -> None:
        """
        Args:
            reference: the full image reference to wait for.
        """
        end = time.monotonic() + WAIT_SECONDS
        while not self.serves(reference):
            if time.monotonic() > end:
                raise AssertionError(f"{reference} never reached the registry")
            time.sleep(0.05)
