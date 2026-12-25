from __future__ import annotations

import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-openldap/files/python/render_cn_config.py"
VALUES = {
    "ROOT_PW_HASH": "{SSHA}hash",
    "OPENLDAP_UID": "1001",
    "OPENLDAP_GID": "1002",
    "LDAP_ROOT_PW": "plain",
}


class TestRenderCnConfig(unittest.TestCase):
    def test_every_value_is_filled_in_and_only_the_owner_reads_it(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        template, target = folder / "in.ldif", folder / "out.ldif"
        template.write_text(
            "@ROOT_PW_HASH@ @OPENLDAP_UID@ @OPENLDAP_GID@ @ROOT_PW@ @OTHER@"
        )
        with (
            patch("sys.argv", ["render_cn_config.py", str(template), str(target)]),
            patch.dict("os.environ", VALUES),
        ):
            runpy.run_path(str(SCRIPT))
        self.assertEqual(
            target.read_text(),  # nocheck: cache-read tempdir
            "{SSHA}hash 1001 1002 plain @OTHER@",
        )
        self.assertEqual(target.stat().st_mode & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
