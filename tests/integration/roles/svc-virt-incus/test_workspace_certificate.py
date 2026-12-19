from __future__ import annotations

import copy
import importlib
import shutil
import subprocess
import unittest

unit = importlib.import_module(
    "tests.unit.python.roles.svc-virt-incus.test_workspace_certificate"
)
A = unit.A
TASKS = unit.TASKS
_issue = unit._issue
_named = unit._named
_render = unit._render
certificate_findings = unit.certificate_findings

OPENSSL = shutil.which("openssl")


def _keypair() -> str:
    generate = _named(_issue(TASKS), "🔑 Generate the client key pair")
    argv = _render(
        generate["ansible.builtin.command"]["argv"],
        {"WORKSPACE": A, "INCUS_WORKSPACE_CERT_DAYS": 30},
    )
    return subprocess.run(argv, capture_output=True, text=True, check=True).stdout


@unittest.skipUnless(OPENSSL, "openssl is not installed")
class TestWorkspaceCertificate(unittest.TestCase):
    def test_the_private_key_reaches_openbao_only(self):
        keypair = _keypair()
        self.assertIn("PRIVATE KEY", keypair)
        self.assertEqual(certificate_findings(TASKS, keypair), [])
        store = _named(_issue(TASKS), "🔐 Keep the client key")
        self.assertEqual(store["vars"]["openbao_kv_mount"], "{{ INCUS_TENANT_MOUNT }}")
        self.assertEqual(
            store["vars"]["openbao_kv_path"], "ws-{{ WORKSPACE }}-provision/incus"
        )
        key = _render(
            store["vars"]["openbao_kv_data"]["key"],
            {"svc_virt_incus_ws_keypair": {"stdout": keypair}},
        )
        self.assertTrue(key.startswith("-----BEGIN PRIVATE KEY-----"))

    def test_negative_control_a_key_sent_to_the_host_is_caught(self):
        mutant = copy.deepcopy(TASKS)
        trust = _named(_issue(mutant), "🤝 Trust the certificate")
        trust["ansible.builtin.command"]["stdin"] = (
            "{{ svc_virt_incus_ws_keypair.stdout }}"
        )
        self.assertIn(
            "🤝 Trust the certificate of ws-{{ WORKSPACE }} for its project alone sends the private key to the Incus host",
            certificate_findings(mutant, _keypair()),
        )

    def test_negative_control_an_unrestricted_trust_entry_is_caught(self):
        mutant = copy.deepcopy(TASKS)
        trust = _named(_issue(mutant), "🤝 Trust the certificate")
        trust["ansible.builtin.command"]["argv"].remove("--restricted")
        self.assertNotEqual(certificate_findings(mutant, _keypair()), [])


if __name__ == "__main__":
    unittest.main()
