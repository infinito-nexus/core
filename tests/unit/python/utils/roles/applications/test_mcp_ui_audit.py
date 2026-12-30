# covers: utils/roles/applications/mcp_ui_audit.py
from __future__ import annotations

import unittest
from unittest.mock import patch

from utils.roles.applications import mcp_ui_audit
from utils.roles.applications.mcp_ui_audit import (
    GATEWAY_ROLE,
    STUB_ROLE,
    UI_AUDIT_CONSUMER,
    ui_audit_target,
)

ROUND = [UI_AUDIT_CONSUMER, STUB_ROLE, GATEWAY_ROLE, "svc-db-qdrant", "web-app-gitea"]
PROVIDERS = ["web-app-gitea", "svc-db-qdrant", "web-app-prometheus"]
ADMITS = {
    "svc-db-qdrant": [UI_AUDIT_CONSUMER],
    "web-app-gitea": [UI_AUDIT_CONSUMER, "test-e2e-cli"],
    "web-app-prometheus": [UI_AUDIT_CONSUMER],
}
NONE = {"consumer": "", "provider": ""}


def flags(off=()):
    """
    Args:
        off: ``(application_id, path)`` pairs that read false.

    Returns:
        A flag callable reading every other pair as true.
    """
    return lambda application_id, path: (application_id, path) not in set(off)


def target(group_names=ROUND, off=(), admits=ADMITS):
    with patch.object(
        mcp_ui_audit,
        "derive_allowed_consumers",
        lambda provider, _services: admits.get(provider, []),
    ):
        return ui_audit_target(group_names, PROVIDERS, {}, flags(off))


class TestUiAuditTarget(unittest.TestCase):
    def test_the_first_deployed_admitting_provider_is_the_target(self):
        self.assertEqual(
            {"consumer": UI_AUDIT_CONSUMER, "provider": "svc-db-qdrant"}, target()
        )

    def test_a_provider_outside_the_round_is_never_the_target(self):
        self.assertEqual(
            "web-app-gitea",
            target([r for r in ROUND if r != "svc-db-qdrant"])["provider"],
        )

    def test_a_provider_with_mcp_off_is_skipped(self):
        self.assertEqual(
            "web-app-gitea", target(off={("svc-db-qdrant", "mcp.enabled")})["provider"]
        )

    def test_a_provider_not_admitting_the_ui_is_skipped(self):
        admits = {**ADMITS, "svc-db-qdrant": ["test-e2e-cli"]}
        self.assertEqual("web-app-gitea", target(admits=admits)["provider"])

    def test_no_stub_means_no_target(self):
        self.assertEqual(NONE, target(off={(STUB_ROLE, "services.mock.enabled")}))
        self.assertEqual(NONE, target([r for r in ROUND if r != STUB_ROLE]))
        self.assertEqual(
            NONE, target(off={(GATEWAY_ROLE, "services.freellmapi.shared")})
        )

    def test_a_ui_that_skips_its_mcp_specs_means_no_target(self):
        self.assertEqual(NONE, target([r for r in ROUND if r != UI_AUDIT_CONSUMER]))
        self.assertEqual(
            NONE, target(off={(UI_AUDIT_CONSUMER, "services.sso.enabled")})
        )
        self.assertEqual(NONE, target(off={(UI_AUDIT_CONSUMER, "mcp.enabled")}))
        self.assertEqual(
            NONE, target(off={(UI_AUDIT_CONSUMER, "services.litellm.enabled")})
        )

    def test_no_admitting_provider_means_no_target(self):
        self.assertEqual(NONE, target(admits={}))


if __name__ == "__main__":
    unittest.main()
