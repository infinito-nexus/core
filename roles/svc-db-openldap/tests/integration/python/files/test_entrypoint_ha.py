from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

ENTRYPOINT = (
    PROJECT_ROOT / "roles" / "svc-db-openldap" / "files" / "shell" / "entrypoint.sh"
)
STUB = Path(__file__).with_name("fixtures") / "slapd" / "tools_stub.sh"
TOOLS = (
    "chown",
    "id",
    "install",
    "ldapsearch",
    "python3",
    "setpriv",
    "slapadd",
    "slapcat",
    "slapd",
    "slapindex",
    "slappasswd",
)
PLACES = ("/var/lib/ldap", "/etc/ldap", "/run/openldap-ha", "/run/slapd")


def _opened(data: str | None, *, founder: bool) -> str:
    """Args:
        data: state of the data on its volume, None for an empty volume.
        founder: whether the instance may create the directory.

    Returns:
        The state of the data slapd opened.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = read_text(str(ENTRYPOINT))
        for place in PLACES:
            (root / place[1:]).mkdir(parents=True)
            source = source.replace(place, f"{root}{place}")
        source = source.replace("/usr/sbin/slapd", "slapd").replace(
            "/may_found.sh", "true"
        )
        script = root / "entrypoint.sh"
        script.write_text(source, encoding="utf-8")
        (root / "etc/ldap/cn-config.ldif").touch()
        if data is not None:
            (root / "var/lib/ldap/data.mdb").write_text(f"{data}\n", encoding="utf-8")
        (root / "bin").mkdir()
        for tool in TOOLS:
            (root / "bin" / tool).symlink_to(STUB)
        opened = root / "opened"
        done = subprocess.run(
            ["bash", str(script)],
            env={
                **os.environ,
                "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_CONFIG": str(root / "etc/ldap/slapd.d"),
                "STUB_DATA": str(root / "var/lib/ldap"),
                "STUB_OPENED": str(opened),
                "LDAP_SUFFIX": "dc=example,dc=org",
                "LDAP_ROOT_DN": "cn=administrator,dc=example,dc=org",
                "LDAP_ROOT_PW": "stub",
                "LDAP_LOG_LEVEL": "0",
                "LDAP_DIRECTORY_EDITOR_GROUP_DNS": "cn=editors,dc=example,dc=org",
                "LDAP_PORT": "1389",
                "ELECTOR_HOST_ID": "mgr-01",
                "OPENLDAP_HA": "true",
                "OPENLDAP_HA_SEED": str(founder).lower(),
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if not opened.exists():
            raise AssertionError(f"slapd never started: {done.stderr}")
        return opened.read_text(encoding="utf-8").strip()  # nocheck: cache-read tempdir


class TestIndexes(unittest.TestCase):
    def test_a_directory_of_the_standalone_form_is_indexed_before_it_is_served(self):
        self.assertEqual(_opened("not indexed", founder=True), "indexed")

    def test_a_founder_whose_directory_holds_no_entry_still_starts(self):
        self.assertEqual(_opened("no entry", founder=True), "no entry")

    def test_a_founder_without_a_directory_creates_one(self):
        self.assertEqual(_opened(None, founder=True), "indexed")

    def test_an_empty_instance_starts_and_waits_for_its_peers(self):
        self.assertEqual(_opened(None, founder=False), "empty")


if __name__ == "__main__":
    unittest.main()
