from __future__ import annotations

OPT_IN = {"wazuh": {"enabled": True, "rule_block": 101000}}
OTHER_SERVICE = {"matomo": {"enabled": True}}
LOOKALIKE_KEY = {"wazuh-agent": {"enabled": True}}


class HostAgentExemptionCases:
    """
    Attributes:
        findings: method the ``unittest.TestCase`` subclass defines, mapping a
            ``services`` dict of ``web-app-pixelfed`` to the check's findings.
    """

    def test_a_wazuh_opt_in_passes(self):
        self.assertEqual(self.findings(OPT_IN), [])

    def test_another_service_still_fails(self):
        self.assertEqual(len(self.findings(OTHER_SERVICE)), 1)

    def test_a_key_outside_the_list_cannot_use_the_exemption(self):
        self.assertEqual(len(self.findings(LOOKALIKE_KEY)), 1)


__all__ = ["HostAgentExemptionCases"]
