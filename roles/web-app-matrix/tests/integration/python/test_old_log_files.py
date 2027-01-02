# covers: roles/web-app-matrix/meta/services.yml roles/web-app-matrix/meta/volumes.yml roles/web-app-matrix/tasks/flavor/compose/main.yml roles/sys-ctl-cln-apps/files/shell/expired_files.sh
from __future__ import annotations

import os
import posixpath
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VOLUMES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
COLLECTOR = PROJECT_ROOT / "roles" / "sys-ctl-cln-apps"
SCRIPT = COLLECTOR / "files" / "shell" / "expired_files.sh"
FAKE_CONTAINER = COLLECTOR / "tests/integration/python/files/fixtures/exec_here.sh"
DOMAIN = "matrix.example"
WRITTEN_UNTIL_18_0_0 = [
    f"{DOMAIN}.homeserver.log",
    *(f"{DOMAIN}.homeserver.log.{copy}" for copy in (1, 2, 3)),
]
STILL_NEEDED = [
    f"{DOMAIN}.log.config",
    f"{DOMAIN}.signing.key",
    "homeserver.pid",
    "homeserver.yaml",
]
DAY = 86400


class TestOldLogFiles(unittest.TestCase):
    def setUp(self) -> None:
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        self.declared = services["matrix"]["garbage_collector"]
        volume = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))["synapse_data"]
        (self.mount,) = volume["mounts"]

    def test_only_the_old_log_files_of_the_data_volume_are_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "container").symlink_to(FAKE_CONTAINER)
            data = root / "data"
            data.mkdir()
            written = time.time() - (self.declared["days"] + 1) * DAY
            for name in [*WRITTEN_UNTIL_18_0_0, *STILL_NEEDED]:
                (data / name).touch()
                os.utime(data / name, (written, written))
            paths = [
                path.replace(self.mount["target"], str(data), 1)
                for path in self.declared["paths"]
            ]
            subprocess.run(
                ["/bin/bash", str(SCRIPT), "routine"],
                env={
                    "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                    "GARBAGE_COLLECTOR_ADDRESS": "app",
                    "GARBAGE_COLLECTOR_APP_TIMEOUT": "30",
                    "GARBAGE_COLLECTOR_DAYS": str(self.declared["days"]),
                    "GARBAGE_COLLECTOR_PATHS": " ".join(paths),
                },
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(
                sorted(STILL_NEEDED), sorted(path.name for path in data.iterdir())
            )

    def test_the_collector_looks_into_the_container_that_mounts_the_volume(
        self,
    ) -> None:
        tasks = load_yaml_any(str(ROLE / "tasks/flavor/compose/main.yml"))
        (registered,) = [
            task["vars"]
            for task in tasks
            if "garbage_collector_service_key" in task.get("vars", {})
        ]
        self.assertEqual(
            self.mount["service"], registered["garbage_collector_container_key"]
        )
        self.assertEqual(
            {self.mount["target"]}, set(map(posixpath.dirname, self.declared["paths"]))
        )


if __name__ == "__main__":
    unittest.main()
