# covers: .github/workflows/call-test-deploy.yml cli/meta/ci/image_ref.py utils/distros.py
from __future__ import annotations

import contextlib
import io
import itertools
import unittest

from cli.meta.ci import image_ref
from tests.utils.ci.workflow.expression import render
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOW = PROJECT_ROOT / ".github/workflows/call-test-deploy.yml"
SHA = "b" * 40
DISTROS = ("debian", "fedora")
ARCHITECTURES = ("amd64", "arm64")


def image_of(distro: str, architecture: str) -> str:
    """
    Args:
        distro: the row's distribution.
        architecture: the row's architecture.

    Returns:
        The image reference the row's deploy pulls.
    """
    env = load_yaml_any(str(WORKFLOW))["jobs"]["deploy"]["env"]
    context = {
        "github": {"sha": SHA},
        "matrix": {"distro": distro, "architecture": architecture},
    }
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        image_ref.main(
            [
                "--kind=environment",
                f"--distro={render(env['INFINITO_DISTROS'], context)}",
                "--owner=example",
                "--repository=core",
                f"--tag={render(env['INFINITO_IMAGE_TAG'], context)}",
            ]
        )
    return said.getvalue().strip()


class TestImageOfARow(unittest.TestCase):
    def test_the_row_takes_the_image_of_its_distribution_and_architecture(self) -> None:
        for distro, architecture in itertools.product(DISTROS, ARCHITECTURES):
            with self.subTest(distro=distro, architecture=architecture):
                self.assertEqual(
                    image_of(distro, architecture),
                    f"ghcr.io/example/core/{distro}:ci-{SHA}-{architecture}",
                )

    def test_no_two_rows_of_another_kind_share_an_image(self) -> None:
        kinds = list(itertools.product(DISTROS, ARCHITECTURES))
        self.assertEqual(len({image_of(*kind) for kind in kinds}), len(kinds))


if __name__ == "__main__":
    unittest.main()
