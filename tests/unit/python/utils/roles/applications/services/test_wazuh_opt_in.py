from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.roles.applications.services.wazuh import RESERVED_TAGS, tag_errors
from utils.roles.applications.services.wazuh.opt_in import (
    opt_in_shape_errors,
    opt_out_errors,
)
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE


class TestTagErrors(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.roles_dir = Path(self._tmpdir.name)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _errors(
        self,
        collected: list[str],
        others: tuple[str, ...],
        wazuh: dict | None = None,
    ) -> list[str]:
        for role in collected:
            compose = self.roles_dir / role / ROLE_FILE_TEMPL_COMPOSE
            compose.parent.mkdir(parents=True, exist_ok=True)
            compose.write_text("")
        for role in others:
            (self.roles_dir / role).mkdir(exist_ok=True)
        applications = {
            role: {"services": {"wazuh": dict(wazuh)}} if wazuh is not None else {}
            for role in (*collected, *others)
        }
        return tag_errors(applications, self.roles_dir)

    def test_unique_tag_passes(self):
        self.assertEqual(self._errors(["web-app-pixelfed", "web-app-mastodon"], ()), [])

    def test_every_reserved_tag_fails(self):
        for tag in RESERVED_TAGS:
            with self.subTest(tag=tag):
                errors = self._errors([tag], ())
                self.assertTrue(
                    any(f"Wazuh tag '{tag}' is reserved" in error for error in errors),
                    errors,
                )

    def test_tag_containing_systemd_fails(self):
        errors = self._errors(["web-app-systemd-exporter"], ())
        self.assertTrue(any("contains 'systemd'" in error for error in errors), errors)

    def test_collected_roles_that_share_an_entity_fail(self):
        errors = self._errors(["web-app-litellm", "svc-ai-litellm"], ())
        self.assertTrue(
            any("share the entity 'litellm'" in error for error in errors), errors
        )

    def test_roles_without_containers_that_share_an_entity_pass(self):
        self.assertEqual(self._errors([], ("web-app-litellm", "svc-ai-litellm")), [])

    def test_an_opted_out_role_is_not_checked(self):
        self.assertEqual(
            self._errors(
                ["web-app-systemd-exporter"],
                (),
                wazuh={"enabled": False, "reason": "no logs of interest"},
            ),
            [],
        )

    def test_provider_role_is_skipped(self):
        self.assertEqual(self._errors(["web-app-wazuh"], ()), [])


class TestOptOutErrors(unittest.TestCase):
    def test_an_opt_out_with_a_reason_passes(self):
        applications = {
            "web-app-matomo": {
                "services": {"wazuh": {"enabled": False, "reason": "tracks visitors"}}
            }
        }
        self.assertEqual(opt_out_errors(applications), [])

    def test_an_opt_out_without_a_reason_fails(self):
        for wazuh in ({"enabled": False}, {"enabled": False, "reason": "  "}):
            with self.subTest(wazuh=wazuh):
                errors = opt_out_errors(
                    {"web-app-matomo": {"services": {"wazuh": wazuh}}}
                )
                self.assertEqual(len(errors), 1)
                self.assertIn("web-app-matomo", errors[0])

    def test_a_templated_gate_is_no_opt_out(self):
        applications = {
            "web-app-pixelfed": {
                "services": {
                    "wazuh": {"enabled": "{{ 'web-app-wazuh' in group_names }}"}
                }
            },
            "web-app-matomo": {},
        }
        self.assertEqual(opt_out_errors(applications), [])


GATE = "{{ 'web-app-wazuh' in group_names }}"
GOOD = {
    "bond": 1,
    "enabled": GATE,
    "shared": GATE,
    "rule_block": 101000,
    "canary": True,
}
PORTS = {"pixelfed": {"ports": {"local": {"http": 8040}}}}


class TestOptInShapeErrors(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.roles_dir = Path(self._tmpdir.name)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _errors(self, wazuh, services=None, probes=None):
        if probes is not None:
            target = self.roles_dir / "web-app-pixelfed" / "files" / "wazuh"
            target.mkdir(parents=True)
            (target / "secret_probes.yml").write_text(probes)
        config = {} if wazuh is None else {"wazuh": wazuh}
        applications = {
            "web-app-pixelfed": {"services": {**(services or PORTS), **config}}
        }
        return opt_in_shape_errors(applications, self.roles_dir)

    def test_the_shared_opt_in_passes(self):
        self.assertEqual(
            self._errors(GOOD, probes="- secret: pw\n  path: /login\n"), []
        )

    def test_an_opt_out_with_a_reason_passes(self):
        self.assertEqual(self._errors({"enabled": False, "reason": "no logs"}), [])

    def test_a_hard_coded_opt_in_fails(self):
        errors = self._errors({**GOOD, "enabled": True, "shared": True})
        self.assertTrue(
            any("must set enabled and shared" in error for error in errors), errors
        )

    def test_a_provider_may_opt_in_without_pulling_wazuh(self):
        self.assertEqual(self._errors({**GOOD, "enabled": True, "shared": False}), [])
        self.assertTrue(self._errors({**GOOD, "shared": False}))

    def test_a_missing_bond_or_rule_block_fails(self):
        for key in ("bond", "rule_block"):
            with self.subTest(key=key):
                self.assertTrue(
                    self._errors({k: v for k, v in GOOD.items() if k != key})
                )

    def test_a_canary_without_an_http_port_fails(self):
        errors = self._errors(GOOD, services={"pixelfed": {}})
        self.assertTrue(any("ports.local.http" in error for error in errors), errors)

    def test_secret_probes_without_an_opt_in_fail(self):
        self.assertTrue(self._errors(None, probes="- secret: pw\n  path: /login\n"))

    def test_a_probe_without_a_path_fails(self):
        errors = self._errors(GOOD, probes="- secret: pw\n")
        self.assertTrue(any("secret and path" in error for error in errors), errors)

    def test_an_unknown_key_fails(self):
        errors = self._errors({**GOOD, "tag": "pixelfed"})
        self.assertTrue(any("unknown keys" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
