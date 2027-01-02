# covers: scripts/image/take_over.sh scripts/meta/resolve/missing/ci_images.sh scripts/meta/resolve/missing/architectures.sh
from __future__ import annotations

import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from utils.distros import distro_names

from ._registry import IMAGES, run_image_script

TAG = "ci-0123"
RUN = "https://github.example/acme/core/actions/runs/77"
DIGESTS = {distro: f"sha256:{distro}" for distro in distro_names()}
FOUND = {
    "TESTED_RUN": RUN,
    "TESTED_PULL": "7",
    "TESTED_IMAGES": " ".join(f"{name}@{value}" for name, value in DIGESTS.items()),
    "REASON": "",
}
NOT_FOUND = dict.fromkeys(FOUND, "")


@dataclass(frozen=True)
class Taken:
    """
    Args:
        status: its exit status.
        output: the step output.
        summary: the job summary.
        tagged: the arguments of every call that sets a tag.
    """

    status: int
    output: str
    summary: str
    tagged: list[str]


class TestTakeOver(unittest.TestCase):
    def _take_over(self, answer: dict[str, str], **registry: str) -> Taken:
        """
        Args:
            answer: what the look-up handed over.
            registry: see ``run_image_script``.
        """
        with tempfile.TemporaryDirectory() as raw:
            output, summary = Path(raw) / "output", Path(raw) / "summary"
            output.touch()
            summary.touch()
            done, calls = run_image_script(
                Path(raw),
                "take_over.sh",
                {
                    "IMAGE_TAG": TAG,
                    "INFINITO_DISTROS": " ".join(distro_names()),
                    "GITHUB_OUTPUT": str(output),
                    "GITHUB_STEP_SUMMARY": str(summary),
                    **answer,
                },
                **registry,
            )
            return Taken(
                done.returncode,
                output.read_text(),  # nocheck: cache-read  tempdir step output
                summary.read_text(),  # nocheck: cache-read  tempdir job summary
                [
                    call.split("create ", 1)[1]
                    for call in calls
                    if "imagetools create" in call
                ],
            )

    def assert_tests_everything(self, taken: Taken, reason: str) -> None:
        self.assertEqual((taken.status, taken.output), (0, ""))
        self.assertIn("Nothing was taken over", taken.summary)
        self.assertIn(reason, taken.summary)
        self.assertEqual(taken.summary.count("\n"), 1)

    def test_every_image_gets_the_tag_by_its_digest(self) -> None:
        taken = self._take_over(FOUND)
        self.assertEqual((taken.status, taken.output), (0, "part=same-tree\n"))
        self.assertEqual(
            taken.tagged,
            [
                f"--tag {IMAGES}/{name}:{TAG} {IMAGES}/{name}@{digest}"
                for name, digest in DIGESTS.items()
            ],
        )
        self.assertIn(f"[run 77]({RUN}) of pull request #7", taken.summary)
        self.assertEqual(taken.summary.count("\n"), 1)

    def test_the_reason_of_the_look_up_is_said_and_no_tag_is_set(self) -> None:
        taken = self._take_over({**NOT_FOUND, "REASON": "it comes from a fork"})
        self.assert_tests_everything(taken, "it comes from a fork")
        self.assertEqual(taken.tagged, [])

    def test_a_look_up_that_broke_off_is_no_answer(self) -> None:
        taken = self._take_over(NOT_FOUND)
        self.assertNotEqual(taken.status, 0)
        self.assertEqual((taken.output, taken.summary, taken.tagged), ("", "", []))

    def test_an_image_that_cannot_be_tagged(self) -> None:
        taken = self._take_over(FOUND, refused=DIGESTS["fedora"])
        self.assert_tests_everything(taken, "fedora")

    def test_an_image_that_lacks_an_architecture(self) -> None:
        taken = self._take_over(FOUND, architectures="amd64")
        self.assert_tests_everything(taken, "architecture")


if __name__ == "__main__":
    unittest.main()
