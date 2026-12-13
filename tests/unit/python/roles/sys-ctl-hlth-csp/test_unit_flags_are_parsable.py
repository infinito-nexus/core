import contextlib
import importlib.util
import io
import re
import sys
import unittest
from unittest.mock import patch

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-ctl-hlth-csp"
TASKS = ROLE / "tasks" / "00_core.yml"
SCRIPT = ROLE / "files" / "python" / "script.py"
_SPEC = importlib.util.spec_from_file_location("sys_ctl_hlth_csp_script", SCRIPT)
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)

_FLAG = re.compile(r"'\s*(--[a-z][a-z0-9-]*)")
_VALUE = {
    "--nginx-config-dir": "/nonexistent",
    "--proxy-suffix": ".onion",
    "--image": "img",
    "--tor-proxy": "socks5://127.0.0.1:9050",
    "--tor-proxy-bypass": ".example.org",
    "--tor-confine-allow": "auth.example.org",
    "--onion-timeout": "1000",
    "--clearnet-timeout": "1000",
    "--concurrency": "4",
}
_LIST_VALUE = {
    "--ignore-network-blocks-from": "a.test",
    "--skip-domain": "a.test",
    "--accept-status": "a.test=403",
}


def _flags_the_unit_passes() -> set[str]:
    return set(_FLAG.findall(read_text(str(TASKS))))


def _invoke(flag: str) -> str:
    """
    Args:
        flag: the flag handed to ``script.py`` on top of the required ones.

    Returns:
        What ``script.main()`` wrote to stderr.
    """
    argv = [
        "script.py",
        "--nginx-config-dir",
        "/nonexistent",
        "--proxy-suffix",
        ".onion",
        "--image",
        "img",
    ]
    if flag in _LIST_VALUE:
        argv.extend([flag, _LIST_VALUE[flag]])
    elif flag in _VALUE and flag not in (
        "--nginx-config-dir",
        "--proxy-suffix",
        "--image",
    ):
        argv.extend([flag, _VALUE[flag]])
    elif flag not in _VALUE:
        argv.append(flag)
    err = io.StringIO()
    with (
        patch.object(sys, "argv", argv),
        contextlib.redirect_stderr(err),
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.suppress(SystemExit),
    ):
        script.main()
    return err.getvalue()


class TestUnitFlagsAreParsable(unittest.TestCase):
    def test_the_unit_passes_at_least_the_known_flags(self):  # nocheck: test.text-presence -- non-vacuity guard of the extractor whose flags the next test runs against script.py  # fmt: skip
        found = _flags_the_unit_passes()

        self.assertIn("--accept-status", found)
        self.assertIn("--onion-timeout", found)
        self.assertIn("--concurrency", found)

    def test_every_flag_the_unit_passes_is_accepted_by_the_script(self):
        for flag in sorted(_flags_the_unit_passes()):
            with self.subTest(flag=flag):
                self.assertNotIn(
                    "unrecognized arguments",
                    _invoke(flag),
                    f"the systemd unit passes {flag} but script.py rejects it, "
                    f"which fails the service with status=2/INVALIDARGUMENT",
                )

    def test_an_undeclared_flag_is_still_rejected(self):
        self.assertIn("unrecognized arguments", _invoke("--definitely-not-a-flag"))


if __name__ == "__main__":
    unittest.main()
