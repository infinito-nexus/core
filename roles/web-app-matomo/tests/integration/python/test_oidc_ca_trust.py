from __future__ import annotations

import importlib
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-matomo.tests.unit.python.test_oidc_ca_trust"
)
CA_ROLE = _unit.CA_ROLE
_environment = _unit._environment


class TestMatomoTrustsTheInjectedCa(unittest.TestCase):
    def test_the_bundle_carries_the_public_roots(self):
        tasks = load_yaml_any(str(CA_ROLE / "tasks" / "00_core.yml"))
        build = next(
            task["ansible.builtin.script"]["cmd"]
            for task in tasks
            if "build-trust-bundle.sh" in str(task.get("ansible.builtin.script", ""))
        )
        env = _environment()
        env.filters["quote"] = shlex.quote
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            own = root / "root-ca.crt"
            own.write_text("OWN CA\n")
            public = root / "ca-certificates.crt"
            public.write_text("PUBLIC ROOTS\n")
            bundle = root / "bundle.pem"
            argv = shlex.split(
                env.from_string(build).render(
                    role_path=str(CA_ROLE),
                    CA_TRUST={"bundle_host": str(bundle)},
                    CA_ROOT={"cert_host": str(own)},
                    _ca_public_bundle=[str(public)],
                )
            )
            subprocess.run(["sh", *argv], check=True, capture_output=True, timeout=30)
            self.assertEqual(
                read_text(str(bundle)),
                "OWN CA\nPUBLIC ROOTS\n",
                "custom_cacert_pem replaces the CA file of every outbound call of "
                "Matomo, so the bundle has to hold the public roots beside the own CA",
            )


if __name__ == "__main__":
    unittest.main()
