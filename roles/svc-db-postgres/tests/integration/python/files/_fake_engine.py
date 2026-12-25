from __future__ import annotations

import os
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER = "postgres-1"
STOCK = {"before": "old", "role": "postgres", "method": "scram-sha-256"}
IMAGE_HBA = (
    "local all all trust\nhost all all 127.0.0.1/32 trust\nhost all all all {method}\n"
)


class FakeEngine:
    def __init__(
        self,
        root: Path,
        *,
        before: str,
        role: str,
        method: str,
    ) -> None:
        """
        Args:
            root: empty folder the engine keeps its state and its programs in.
            before: password the superuser has before the run.
            role: name of the superuser.
            method: authentication method of the image's catch-all rule.
        """
        self.state = root / "engine"
        self.bin = root / "bin"
        self.hba = root / "data dir" / "pg_hba.conf"
        for directory in (self.state, self.bin, self.hba.parent):
            directory.mkdir()
        self.rules = IMAGE_HBA.format(method=method)
        self.hba.write_text(self.rules)
        for name, text in {
            "name": CONTAINER,
            "role": role,
            "password": before,
            "hba_path": str(self.hba),
            "loaded_hba": self.rules,
            "alter_failures": "0",
            "container.log": "",
        }.items():
            (self.state / name).write_text(text)
        self.install("psql", "psql")
        self.install("hostname", "hostname")
        self.install("sleep", "noop")

    def install(self, program: str, fixture: str) -> None:
        (self.bin / program).symlink_to(FIXTURES / f"{fixture}.sh")

    def env(self, **variables: str) -> dict[str, str]:
        return {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_ENGINE": str(self.state),
            **variables,
        }

    def read(self, name: str) -> str:
        return (self.state / name).read_text()  # nocheck: cache-read tempdir
