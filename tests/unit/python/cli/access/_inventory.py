from __future__ import annotations

import contextlib
import io
import tempfile
from pathlib import Path

from cli.access.__main__ import main
from utils.cache.yaml import load_yaml_str

EDGE_HOSTS = ("edge-1", "edge-2")
OTHER_HOST = "app-1"
INVENTORY = """\
all:
  children:
    svc-prx-openresty:
      hosts:
        edge-1: {}
        edge-2: {}
    web-app-keycloak:
      hosts:
        app-1: {}
"""
HOST_VARS = """\
# hand-written comment that must survive
secret: !vault |
  $ANSIBLE_VAULT;1.1;AES256
  6231
applications:
  web-app-keycloak:
    services:
      keycloak:
        enabled: true
"""


class AccessInventory:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.inventory = self.root / "inventory.yml"
        self.host_vars = self.root / "host_vars"
        self.host_vars.mkdir()
        self.preceding: list[Path] = []
        self.inventory.write_text(INVENTORY, encoding="utf-8")
        for host in (*EDGE_HOSTS, OTHER_HOST):
            (self.host_vars / f"{host}.yml").write_text(HOST_VARS, encoding="utf-8")

    def close(self) -> None:
        self._tmp.cleanup()

    def run(self, *argv: str) -> tuple[int, str, str]:
        """
        Args:
            argv: the verb and its arguments.

        Returns:
            The exit code, stdout and stderr.
        """
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(
                [
                    *(
                        argument
                        for path in (*self.preceding, self.inventory)
                        for argument in ("--inventory", str(path))
                    ),
                    "--host-vars-dir",
                    str(self.host_vars),
                    *argv,
                ]
            )
        return code, out.getvalue(), err.getvalue()

    def text(self, host: str) -> str:
        return (self.host_vars / f"{host}.yml").read_text(
            encoding="utf-8"
        )  # nocheck: cache-read

    def snapshot(self) -> dict[str, str]:
        return {
            path.name: self.text(path.stem) for path in sorted(self.host_vars.iterdir())
        }

    def document(self, host: str) -> dict:
        return load_yaml_str(self.text(host).replace("!vault", "")) or {}
