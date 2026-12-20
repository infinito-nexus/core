from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-kix.test_ldap_lock_form"
)
ADMINISTRATOR = _unit.ADMINISTRATOR
LOCK_TEMPLATE = _unit.LOCK_TEMPLATE
PROBE_SECRET = _unit.PROBE_SECRET
SETTINGS = _unit.SETTINGS
USER = _unit.USER
_render = _unit._render

GETLOCALCONFIG = (
    "my $Content = do { local $/; <STDIN> };"
    ' my %Hash = eval "($Content)"; die $@ if $@;'
    " print JSON::PP->new->canonical->encode(\\%Hash);"
)


class TestTheLockedFileCarriesTheSink(unittest.TestCase):
    @unittest.skipIf(shutil.which("perl") is None, "perl is not installed")
    def test_kix_reads_the_file_as_its_local_config(self) -> None:
        result = subprocess.run(
            ["perl", "-MJSON::PP", "-e", GETLOCALCONFIG],
            input=_render(LOCK_TEMPLATE),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        held = json.loads(result.stdout)
        self.assertEqual({ADMINISTRATOR, USER}, set(held))
        self.assertEqual(PROBE_SECRET, held[ADMINISTRATOR][0]["Config"]["SearchUserPw"])
        self.assertEqual(
            SETTINGS["port"], held[ADMINISTRATOR][0]["Config"]["Params"]["port"]
        )


if __name__ == "__main__":
    unittest.main()
