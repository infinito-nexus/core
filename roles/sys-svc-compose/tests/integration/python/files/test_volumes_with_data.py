"""Which volumes of a host hold data, and which an HA instance converted."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/sys-svc-compose"
SCRIPT = ROLE / "files/shell/volumes_with_data.sh"
FAKE_CONTAINER = ROLE / "tests/integration/python/fixtures/volume_container.sh"


class TestVolumesWithData(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name) / "bin"
        self.bin.mkdir()
        shutil.copy(FAKE_CONTAINER, self.bin / "container")
        (self.bin / "container").chmod(0o755)
        self.volumes = Path(tmp.name) / "volumes"
        self.volumes.mkdir()

    def _volume(self, name: str, **files: str) -> None:
        for file, content in files.items():
            path = self.volumes / name / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def _ask(self, *names: str) -> list[str]:
        return subprocess.run(
            ["/bin/sh", str(SCRIPT), *names],
            env={
                "FAKE_SERVICES": os.devnull,
                "FAKE_VOLUMES": str(self.volumes),
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            },
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

    def test_only_a_volume_with_a_file_that_is_not_empty_counts(self) -> None:
        self._volume("mariadb_data", **{"mysql/user.frm": "row"})
        self._volume("postgres_data", empty="")
        self.assertEqual(
            self._ask("mariadb_data", "postgres_data", "openldap_data"),
            ["mariadb_data"],
        )

    def test_half_a_copy_is_no_data(self) -> None:
        self._volume("mariadb_data", **{".infinito-ha-partial": "", "ibdata1": "half"})
        self.assertEqual(self._ask("mariadb_data"), [])

    def test_the_configuration_patroni_replaced_is_named(self) -> None:
        self._volume("postgres_data", **{"18/docker/postgresql.base.conf": "before"})
        self.assertEqual(
            self._ask("postgres_data"), ["postgres_data", "postgres_data@ha-config"]
        )

    def test_the_directory_an_instance_ran_on_is_named(self) -> None:
        self._volume("openldap_data", **{"data.mdb": "row"})
        self.assertEqual(self._ask("openldap_data"), ["openldap_data"])
        self._volume("openldap_data", **{".instance.lock": ""})
        self.assertEqual(
            self._ask("openldap_data"), ["openldap_data", "openldap_data@ha-config"]
        )

    def test_mariadb_comes_back_from_an_instance_without_a_change(self) -> None:
        self._volume("mariadb_data", **{"ibdata1": "row", ".instance.lock": ""})
        self.assertEqual(self._ask("mariadb_data"), ["mariadb_data"])


if __name__ == "__main__":
    unittest.main()
