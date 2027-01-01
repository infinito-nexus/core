# covers: scripts/install/apt-mirrors.sh
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

from ._mirrors import SERVED, SUMS, direct_env, serving

PROGRAM = PROJECT_ROOT / "scripts" / "install" / "apt-mirrors.sh"
OLD = b"the release before"


class TestFetch(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.file = self.folder / "program"

    def _fetch(
        self, *addresses: str, algorithm: str = "sha256", **settings: str
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            addresses: the sources, in the order they are declared.
            algorithm: what the pinned sum is built with.
            settings: parameters of the program other than those of the test.
        """
        given = {
            "FETCH_SUM": f"{algorithm}:{SUMS[algorithm]}",
            "FETCH_MODE": "0755",
            "FETCH_SLOWEST": "100000",
            "FETCH_PATIENCE": "1",
            "FETCH_ROUNDS": "1",
            **settings,
        }
        return subprocess.run(
            ["bash", str(PROGRAM), "fetch", str(self.file), *addresses],
            env=direct_env(**given),
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def _holds(self, content: bytes | None) -> None:
        found = {
            path.name: path.read_bytes()  # nocheck: cache-read  tempdir
            for path in self.folder.iterdir()
        }
        self.assertEqual({} if content is None else {self.file.name: content}, found)

    def test_a_source_that_delivers_nothing_usable_leaves_no_file(self) -> None:
        for kind in ("slow", "silent", "torn", "wrong", "gone"):
            with self.subTest(source=kind), serving() as at:
                done = self._fetch(f"{at}/{kind}/program")
                self.assertEqual(1, done.returncode, done.stderr)
                self._holds(None)

    def test_the_next_source_is_asked_after_a_wrong_and_a_torn_file(self) -> None:
        for algorithm in SUMS:
            with self.subTest(algorithm=algorithm), serving() as at:
                last, *before = (
                    f"{at}/{kind}/program" for kind in ("late", "wrong", "torn")
                )
                done = self._fetch(last, *before, algorithm=algorithm)
                self.assertEqual(f"loaded {self.file} from {last}\n", done.stdout)
                for address in before:
                    self.assertRegex(done.stderr, f"{address}: (left|refused)")
                self._holds(SERVED)
                self.assertEqual(0o755, self.file.stat().st_mode & 0o777)
                self.file.unlink()

    def test_the_fastest_source_is_asked_first_and_a_slow_one_not_at_all(self) -> None:
        with serving() as at:
            done = self._fetch(f"{at}/slow/program", f"{at}/fast/program")
        self.assertEqual(f"loaded {self.file} from {at}/fast/program\n", done.stdout)
        self.assertNotIn("left", done.stderr)

    def test_the_only_source_is_asked_again_in_the_next_round(self) -> None:
        for rounds, content in (("1", None), ("2", SERVED)):
            with self.subTest(rounds=rounds), serving() as at:
                self._fetch(f"{at}/second/program", FETCH_ROUNDS=rounds)
                self._holds(content)

    def test_the_file_of_before_stays_until_the_pinned_one_is_complete(self) -> None:
        self.file.write_bytes(OLD)
        for kind, content in (("wrong", OLD), ("torn", OLD), ("fast", SERVED)):
            with self.subTest(source=kind), serving() as at:
                self._fetch(f"{at}/{kind}/program")
                self._holds(content)

    def test_a_file_with_the_pinned_sum_is_kept_and_nobody_asked(self) -> None:
        self.file.write_bytes(SERVED)
        self.file.chmod(0o600)
        done = self._fetch("http://127.0.0.1:9/program")
        self.assertEqual((0, f"kept {self.file}\n"), (done.returncode, done.stdout))
        self.assertEqual("", done.stderr)
        self.assertEqual(0o755, self.file.stat().st_mode & 0o777)

    def test_without_a_pinned_sum_nothing_is_loaded(self) -> None:
        for pinned in ("", "sha256:", "sha256:0", f"md5:{SUMS['sha256']}"):
            with self.subTest(pinned=pinned), serving() as at:
                done = self._fetch(f"{at}/fast/program", FETCH_SUM=pinned)
                self.assertNotEqual(0, done.returncode)
                self._holds(None)


if __name__ == "__main__":
    unittest.main()
