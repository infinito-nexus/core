from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml_any

from .test_audit_device import ROLE_DIR, jinja_env

FAKE_CONTAINER = '#!/bin/sh\n[ "$1" = exec ] || exit 99\nshift 3\nexec "$@"\n'
FAKE_BAO = """#!/bin/sh
printf '%s|%s\\n' "${BAO_TOKEN:-}" "$*" >>"$BAO_FAKE_CALLS"
case "$*" in
  *"auth/approle/login"*)
    cat >/dev/null
    printf '{\\n  "auth": {\\n    "client_token": "broker-token",\\n    "accessor": "broker-acc-1"\\n  }\\n}\\n' ;;
esac
"""


def probe_task() -> dict:
    return next(
        task
        for task in load_yaml_any(str(ROLE_DIR / "tasks/utils/dns_broker.yml"))
        if task.get("register") == "openbao_dns_broker_probe"
    )


class TestTheDnsBrokerProbe(unittest.TestCase):
    def test_the_deploy_token_revokes_the_broker_token_the_broker_policy_cannot(
        self,
    ) -> None:
        command = (
            jinja_env()
            .from_string(probe_task()["ansible.builtin.shell"])
            .render(OPENBAO_LOCAL_CID="openbao-cid", OPENBAO_DNS_BROKER_ROLE_ID="rid")
        )
        with tempfile.TemporaryDirectory() as scratch:
            for name, body in (("container", FAKE_CONTAINER), ("bao", FAKE_BAO)):
                tool = Path(scratch, name)
                tool.write_text(body, encoding="utf-8")
                tool.chmod(0o755)
            calls = Path(scratch, "calls")
            completed = subprocess.run(
                ["sh", "-c", command],
                input="sid-1\n",
                capture_output=True,
                check=False,
                env={
                    **os.environ,
                    "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                    "BAO_FAKE_CALLS": str(calls),
                },
                text=True,
                timeout=30,
            )
            log = calls.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        revokes = [line for line in log.splitlines() if "token revoke" in line]
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(revokes, ["|token revoke -accessor broker-acc-1"])


if __name__ == "__main__":
    unittest.main()
