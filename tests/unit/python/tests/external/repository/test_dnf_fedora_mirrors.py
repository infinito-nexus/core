# covers: tests/external/repository/test_dnf_fedora_mirrors.py
from __future__ import annotations

import unittest
import unittest.mock
import warnings

from tests.external.repository import test_dnf_fedora_mirrors as check

MASTER = "https://master.invalid/linux/"
SECOND = "https://second.invalid/fedora/"


class TestFedoraMirrorCheck(unittest.TestCase):
    def _verdict(self, answer) -> tuple[bool, int]:
        """Run the external test against answers made up here.

        Args:
            answer: takes a URL and returns its HTTP status or raises.

        Returns:
            Whether it passed, and the number of warnings it gave.
        """
        case = check.TestDnfFedoraMirrors("test_every_mirror_serves_the_release_in_use")
        with (
            unittest.mock.patch.object(check, "status", side_effect=answer),
            unittest.mock.patch.object(
                check, "mirrors_of", return_value=[MASTER, SECOND]
            ),
            warnings.catch_warnings(record=True) as caught,
        ):
            warnings.simplefilter("always")
            try:
                case.test_every_mirror_serves_the_release_in_use()
            except AssertionError:
                return False, len(caught)
        return True, len(caught)

    def test_mirrors_that_serve_both_architectures_pass(self) -> None:
        self.assertEqual(self._verdict(lambda _url: 200), (True, 0))

    def test_a_mirror_without_one_architecture_fails(self) -> None:
        passed, _ = self._verdict(
            lambda url: 404 if url.startswith(SECOND) and "aarch64" in url else 200
        )
        self.assertFalse(passed)

    def test_a_silent_mirror_warns_and_two_silent_ones_fail(self) -> None:
        def second_is_silent(url: str) -> int:
            if url.startswith(SECOND):
                raise OSError("timed out")
            return 200

        def silent(_url: str) -> int:
            raise OSError("timed out")

        self.assertEqual(self._verdict(second_is_silent), (True, 4))
        self.assertEqual(self._verdict(silent), (False, 8))


if __name__ == "__main__":
    unittest.main()
