"""An empty instance creates a new directory only when most instances say that they hold none."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles" / "svc-db-openldap" / "files" / "shell" / "may_found.sh"
STUB = Path(__file__).with_name("fixtures") / "ldapsearch_stub.sh"
HOSTS = ("mgr-01", "mgr-02", "mgr-03")


def _may_found(peers: dict[str, str], wait_s: float = 30) -> bool:
    """Ask as the first host, whose volume is empty.

    Args:
        peers: host id to the state of its instance; a missing one does not answer.
        wait_s: seconds after which the script counts as still waiting.

    Raises:
        subprocess.TimeoutExpired: the script still waits.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bin").mkdir()
        for tool in ("ldapsearch", "sleep"):
            (root / "bin" / tool).symlink_to(STUB)
        (root / "peers").mkdir()
        for host, state in peers.items():
            (root / "peers" / host).write_text(state, encoding="utf-8")
        done = subprocess.run(
            ["bash", str(SCRIPT), "/run/peer-bind-pw"],
            env={
                **os.environ,
                "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_ROOT": str(root),
                "ELECTOR_HOST_ID": HOSTS[0],
                "ELECTOR_PEERS": ",".join(HOSTS),
                "ELECTOR_PEER_TEMPLATE": "openldap-{host}",
                "LDAP_ROOT_DN": "cn=administrator,dc=example,dc=org",
                "LDAP_SUFFIX": "dc=example,dc=org",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=wait_s,
            check=False,
        )
    return done.returncode == 0


class TestMayFound(unittest.TestCase):
    def test_nobody_answering_is_no_permission(self) -> None:
        with self.assertRaises(subprocess.TimeoutExpired):
            _may_found({}, wait_s=2)

    def test_one_instance_with_the_directory_forbids_it(self) -> None:
        self.assertFalse(_may_found({"mgr-02": "directory"}))
        self.assertFalse(_may_found({"mgr-03": "directory"}))

    def test_the_first_start_creates_the_directory(self) -> None:
        self.assertTrue(_may_found({"mgr-02": "empty", "mgr-03": "empty"}))

    def test_the_first_start_waits_for_an_instance_that_comes_later(self) -> None:
        self.assertTrue(_may_found({"mgr-03": "late"}))


if __name__ == "__main__":
    unittest.main()
