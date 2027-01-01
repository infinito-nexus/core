# covers: tasks/utils/fetch.yml scripts/install/apt-mirrors.sh
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.integration.scripts.install._fetch import downloads, run, trusted
from tests.integration.scripts.install._mirrors import SERVED, SUMS, serving
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-k3s-member"
PROCESSORS = ("x86_64", "aarch64")
PINNED = ("", "images_")


def _member() -> dict[str, Any]:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["member"]


class TestDownloads(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def _variables(self, processor: str, sources: list[str]) -> dict[str, Any]:
        """
        Args:
            processor: the processor type of the server.
            sources: the addresses of every file of this processor; the other
                one has none.
        """
        own = {
            f"{what}{key}_{processor}": value
            for what in PINNED
            for key, value in (("sha256", SUMS["sha256"]), ("sources", sources))
        }
        others = {
            key: value
            for key, value in _member().items()
            if not key.endswith(PROCESSORS)
        }
        return {
            **trusted(load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))),
            "K3S": {**others, **own},
            "K3S_BINARY": str(self.folder / "k3s"),
            "K3S_IMAGES": str(self.folder / "images.tar.zst"),
            "ansible_facts": {"architecture": processor},
        }

    def _loaded(self) -> dict[str, bytes]:
        return {
            path.name: path.read_bytes()  # nocheck: cache-read  tempdir
            for path in self.folder.iterdir()
        }

    def test_a_server_gets_program_and_images_only_with_their_pinned_sums(self) -> None:
        for processor in PROCESSORS:
            with self.subTest(processor=processor), serving() as at:
                wrong, right = f"{at}/wrong/{{version}}", f"{at}/late/{{version}}"
                known = self._variables(processor, [right, wrong])
                loaded = [
                    run(download, known)
                    for download in downloads(ROLE / "tasks/00_core.yml")
                ]
                self.assertEqual(
                    {"k3s": SERVED, "images.tar.zst": SERVED}, self._loaded()
                )
                source = f"{at}/late/{_member()['version']}\n"
                for done in loaded:
                    self.assertTrue(done.stdout.endswith(source), done.stdout)
                    self.assertIn("refused", done.stderr)
                for path in self.folder.iterdir():
                    path.unlink()

    def test_a_server_gets_nothing_when_every_source_delivers_another_file(
        self,
    ) -> None:
        with serving() as at:
            known = self._variables("x86_64", [f"{at}/wrong/k3s"])
            for download in downloads(ROLE / "tasks/00_core.yml"):
                self.assertEqual(1, run(download, known).returncode)
        self.assertEqual([], list(self.folder.iterdir()))

    def test_the_programs_of_the_sandbox_take_the_same_way(self) -> None:
        sandbox = PROJECT_ROOT / "roles" / "svc-virt-kata"
        gvisor = load_yaml_any(str(sandbox / ROLE_FILE_META_SERVICES))["kata"]["gvisor"]
        (download,) = downloads(sandbox / "tasks/utils/install.yml")
        for program in _member()["sandbox"]["programs"]:
            with self.subTest(program=program), serving() as at:
                path = "{version}/{architecture}/{program}"
                known = {
                    **trusted(load_yaml_any(str(sandbox / ROLE_FILE_VARS_MAIN))),
                    "SVC_VIRT_KATA_GVISOR": {
                        **gvisor,
                        "sources": [f"{at}/late/{path}", f"{at}/wrong/{path}"],
                        "sha512": {program: {"x86_64": SUMS["sha512"]}},
                    },
                    "RUNSC_SHIM_BINARY": str(self.folder / "runsc"),
                    "ansible_facts": {"architecture": "x86_64"},
                    "virt_kata_program": program,
                }
                done = run(download, known)
                self.assertIn("refused", done.stderr)
                self.assertEqual(SERVED, self._loaded()[program])
                self.assertIn(
                    f"/late/{gvisor['version']}/x86_64/{program}", done.stdout
                )

    def test_every_pinned_sum_moves_with_the_version(self) -> None:
        member = _member()
        moved = {
            item["checksum_key"]: item["checksum_url"] for item in member["update"]
        }
        pinned = {key for key in member if "sha256" in key}
        self.assertEqual(
            {
                f"{what}sha256_{processor}"
                for what in PINNED
                for processor in PROCESSORS
            },
            pinned,
        )
        self.assertEqual(pinned, set(moved))
        for key, source in moved.items():
            with self.subTest(pinned=key):
                self.assertIn(source, member[key.replace("sha256", "sources")])


if __name__ == "__main__":
    unittest.main()
