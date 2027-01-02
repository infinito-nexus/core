"""The health check asks the port slapd listens on, in both forms of the directory."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles" / "svc-db-openldap"
SCRIPT = ROLE / "files" / "shell" / "healthcheck.sh"
STUB = Path(__file__).with_name("fixtures") / "slapd" / "port_stub.sh"


def _env_file() -> dict[str, str]:
    """Returns: the variables of the env file a single server gets."""
    env = jinja2.Environment(
        autoescape=jinja2.select_autoescape(default_for_string=False),
        loader=jinja2.DictLoader({"roles/sys-svc-container/templates/env.j2": ""}),
        undefined=jinja2.ChainableUndefined,
    )
    env.filters["bool"] = bool
    env.globals["lookup"] = lambda *_args, **_kwargs: False
    text = env.from_string(read_text(str(ROLE / "templates" / "env.j2"))).render(
        OPENLDAP_CONTAINER_PORT=389, OPENLDAP_DIRECTORY_EDITOR_GROUP_DNS=[]
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def _healthy(listening: int, **variables: str) -> bool:
    """Args:
        listening: port the server answers on.
        variables: environment of the container.

    Returns:
        Whether the container counts as healthy.
    """
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "ldapsearch").symlink_to(STUB)
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                **variables,
                "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                "STUB_PORT": str(listening),
            },
            capture_output=True,
            check=False,
        )
    return done.returncode == 0


class TestHealthcheck(unittest.TestCase):
    def test_a_single_server_is_healthy_with_the_variables_it_always_had(self) -> None:
        variables = _env_file()
        self.assertNotIn("LDAP_PORT", variables)
        self.assertTrue(_healthy(389, **variables))

    def test_an_instance_of_a_cluster_is_asked_on_its_own_port(self) -> None:
        self.assertTrue(_healthy(1389, OPENLDAP_HA="true", LDAP_PORT="1389"))
        self.assertFalse(_healthy(389, OPENLDAP_HA="true", LDAP_PORT="1389"))

    def test_an_instance_of_a_cluster_without_a_port_is_not_healthy(self) -> None:
        self.assertFalse(_healthy(389, OPENLDAP_HA="true"))


if __name__ == "__main__":
    unittest.main()
