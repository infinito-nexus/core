"""What the image of one workspace adds to the disk of the server beside the others."""

# covers: roles/web-app-semaphore/files/runner/** roles/web-app-semaphore/templates/workspace/** roles/web-app-semaphore/vars/**
from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text

from .test_workspace_runner import DOCKERFILE, UID, render

LAYERS = ("RUN", "COPY", "ADD")
ARGUMENT = re.compile(r"\$\{(\w+)\}")
OWN_ARGUMENTS = ("SEMAPHORE_RUNNER_UID", "SEMAPHORE_RUNNER_GID")


def layers(dockerfile: str, args: dict[str, str]) -> list[tuple[str, tuple]]:
    """
    Args:
        dockerfile: the text of a multi-stage Dockerfile.
        args: the build arguments of one build.

    Returns:
        Each instruction of the last stage that writes a layer, with the key
        Docker finds it again by: the key before it, its text, and the
        arguments it sees. A ``RUN`` sees every argument declared above it,
        named or not; ``COPY`` and ``ADD`` only those they name.
    """
    declared: dict[str, str] = {}
    found: list[tuple[str, tuple]] = []
    key: tuple = ()
    for line in dockerfile.replace("\\\n", " ").splitlines():
        keyword, _, rest = line.strip().partition(" ")
        if keyword == "FROM":
            declared, found, key = {}, [], (args["SEMAPHORE_RUNNER_BASE_IMAGE"],)
        elif keyword == "ARG":
            declared[rest] = args.get(rest, "")
        elif keyword in LAYERS:
            named = {n: declared[n] for n in ARGUMENT.findall(rest) if n in declared}
            seen = declared if keyword == "RUN" else named
            key = (key, line, tuple(sorted(seen.items())))
            found.append((line, key))
    return found


def unshared(dockerfile: str) -> list[str]:
    """
    Args:
        dockerfile: the text of the Dockerfile of the runners.

    Returns:
        The instructions a second workspace on the same core version runs and
        stores again.
    """
    first = render()["services"]["runner"]["build"]["args"]
    second = {**first, **dict.fromkeys(OWN_ARGUMENTS, str(UID + 1))}
    known = {key for _, key in layers(dockerfile, first)}
    return [line for line, key in layers(dockerfile, second) if key not in known]


class TestWorkspaceImageLayers(unittest.TestCase):
    def setUp(self) -> None:
        self.dockerfile = read_text(str(DOCKERFILE))

    def test_a_second_workspace_stores_nothing_but_its_account(self) -> None:
        (own,) = unshared(self.dockerfile)
        self.assertIn('build.sh" account', own)

    def test_negative_control_a_uid_declared_first_stores_every_layer_again(
        self,
    ) -> None:
        head, start, stage = self.dockerfile.rpartition(
            "FROM ${SEMAPHORE_RUNNER_BASE_IMAGE}\n"
        )
        planted = head + start + "ARG SEMAPHORE_RUNNER_UID\n" + stage
        args = render()["services"]["runner"]["build"]["args"]
        runs = [line for line, _ in layers(planted, args)]
        first = next(at for at, line in enumerate(runs) if line.startswith("RUN"))
        self.assertGreater(len(runs[first:]), 1)
        self.assertEqual(unshared(planted), runs[first:])


if __name__ == "__main__":
    unittest.main()
