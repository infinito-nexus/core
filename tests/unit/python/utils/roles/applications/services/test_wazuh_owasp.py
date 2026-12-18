from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.roles.applications.services.wazuh.owasp import CATEGORIES, owasp_errors

RULES = """<group name="demo,">
  <rule id="101001" level="5">
    <if_sid>101000</if_sid>
    <description>demo error.</description>
    <group>owasp_2025_a10,</group>
  </rule>
  <rule id="101010" level="3">
    <if_sid>101000</if_sid>
    <description>demo login.</description>
  </rule>
</group>
"""


class TestOwaspErrors(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.roles = Path(self._tmp.name)
        app = self.roles / "web-app-demo" / "files" / "wazuh"
        app.mkdir(parents=True)
        (app / "rules.xml").write_text(RULES)
        (app / "samples.yml").write_text("- log: x\n  rule: 101001\n  level: 5\n")
        (self.roles / "web-app-wazuh" / "files" / "wazuh").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _errors(self, entries):
        mapping = {
            cat: {"name": cat, "rules": [], "reason": "no signal"} for cat in CATEGORIES
        }
        mapping.update(entries)
        lines = []
        for cat, entry in mapping.items():
            lines.append(f"{cat}:")
            lines.append(f"  name: {entry['name']}")
            lines.append(f"  rules: {entry['rules']}")
            if "reason" in entry:
                lines.append(f"  reason: {entry['reason']}")
        (self.roles / "web-app-wazuh" / "files" / "wazuh" / "owasp.yml").write_text(
            "\n".join(lines) + "\n"
        )
        return owasp_errors(self.roles)

    def test_a_mapped_rule_with_its_group_and_sample_passes(self):
        self.assertEqual(self._errors({"A10": {"name": "x", "rules": [101001]}}), [])

    def test_a_rule_without_its_group_fails(self):
        errors = self._errors(
            {
                "A10": {"name": "x", "rules": [101001]},
                "A07": {"name": "x", "rules": [101010]},
            }
        )
        self.assertTrue(
            any("lacks the group owasp_2025_a07" in e for e in errors), errors
        )

    def test_a_rule_without_a_sample_fails(self):
        errors = self._errors(
            {
                "A10": {"name": "x", "rules": [101001]},
                "A07": {"name": "x", "rules": [101010]},
            }
        )
        self.assertTrue(
            any("101010 has no logtest sample" in e for e in errors), errors
        )

    def test_a_category_without_rules_needs_a_reason(self):
        errors = self._errors(
            {"A10": {"name": "x", "rules": [101001]}, "A06": {"name": "x", "rules": []}}
        )
        self.assertTrue(any("A06: maps no rule" in e for e in errors), errors)

    def test_a_group_its_category_does_not_list_fails(self):
        errors = self._errors({})
        self.assertTrue(any("carries owasp_2025_a10" in e for e in errors), errors)

    def test_an_unknown_rule_fails(self):
        errors = self._errors({"A10": {"name": "x", "rules": [101001, 109999]}})
        self.assertTrue(any("109999 does not exist" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
