# covers: scripts/image/push_all.sh scripts/image/push.sh scripts/image/manifest_all.sh
from __future__ import annotations

import contextlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from tests.utils.ci.registry import Registry

from ._checkout import loaded_env, loaded_in, toolchain_checkout

if TYPE_CHECKING:
    from collections.abc import Iterator

SCRIPTS = (
    "scripts/image/push.sh",
    "scripts/image/push_all.sh",
    "scripts/image/manifest_all.sh",
    "scripts/meta/resolve/architecture.sh",
    "scripts/meta/resolve/repository/owner.sh",
)
PARENT_STUB = "#!/usr/bin/env bash\necho probe/parent:stable\n"
TAG = "ci-abc"


def reference(distro: str, tag: str) -> str:
    return f"ghcr.io/example/core/{distro}:{tag}"


@contextlib.contextmanager
def _build(architecture: str, *distros: str) -> Iterator[tuple[Registry, list, dict]]:
    """
    Args:
        architecture: the architecture of the build runner.
        distros: the distributions it builds.

    Yields:
        The faked registry, the command of the build and its environment.
    """
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        registry = Registry(base)
        checkout = toolchain_checkout(base, SCRIPTS)
        parent = checkout / "scripts/meta/resolve/image/parent.sh"
        parent.write_text(PARENT_STUB)
        parent.chmod(0o755)
        (checkout / "scripts/meta/env/load.sh").write_text("")
        env = loaded_env(
            base,
            **registry.env(),
            IMAGE_ARCH=architecture,
            IMAGE_TAG=TAG,
            IMAGE_DIGEST_DIR=str(base / "digests"),
            BUILD_CONTEXT_DIR=".",
            BUILD_LOG_DIR=str(base / "logs"),
            GITHUB_REPOSITORY="example/core",
            USE_NIX_TOKEN="false",
            EXPORT_BUILD_CACHE="false",
            MAX_ATTEMPTS="1",
            ATTEMPT_TIMEOUT="60s",
        )
        command = ["bash", str(checkout / "scripts/image/push_all.sh"), *distros]
        yield registry, command, {"env": loaded_in(checkout, env), "cwd": checkout}


class TestPushAll(unittest.TestCase):
    def test_an_image_is_tagged_while_another_build_still_runs(self) -> None:
        with _build("amd64", "debian", "fedora") as (registry, command, where):
            registry.hold("fedora")
            running = subprocess.Popen(
                command, **where, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            try:
                registry.until_served(reference("debian", f"{TAG}-amd64"))
                self.assertIsNone(running.poll(), "the slow build already ended")
                self.assertEqual(
                    registry.serves(reference("fedora", f"{TAG}-amd64")), []
                )
            finally:
                registry.release("fedora")
                self.assertEqual(running.wait(timeout=60), 0)
            self.assertEqual(
                registry.serves(reference("fedora", f"{TAG}-amd64")), ["amd64"]
            )

    def test_the_tag_names_the_architecture_of_the_build(self) -> None:
        with _build("arm64", "debian") as (registry, command, where):
            subprocess.run(command, **where, check=True, capture_output=True)
            self.assertEqual(
                registry.serves(reference("debian", f"{TAG}-arm64")), ["arm64"]
            )
            self.assertEqual(registry.serves(reference("debian", f"{TAG}-amd64")), [])
            self.assertEqual(registry.serves(reference("debian", TAG)), [])

    def test_a_failed_build_tags_nothing_and_keeps_the_others(self) -> None:
        with _build("amd64", "debian", "fedora") as (registry, command, where):
            registry.fail("debian")
            done = subprocess.run(
                command, **where, check=False, capture_output=True, text=True
            )
            self.assertEqual(done.returncode, 1)
            self.assertIn("Failed distros: debian", done.stdout)
            self.assertEqual(registry.serves(reference("debian", f"{TAG}-amd64")), [])
            self.assertEqual(
                registry.serves(reference("fedora", f"{TAG}-amd64")), ["amd64"]
            )


if __name__ == "__main__":
    unittest.main()
