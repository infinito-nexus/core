import unittest

from utils.networks.audit import (
    ROLES_DIR,
    STATE_VERIFIED,
    UNDECLARED,
    audit_roles,
    ipv6_block,
    schema_errors,
)


class TestIpv6Audit(unittest.TestCase):
    def test_every_networks_file_declares_a_valid_ipv6_block(self):
        offenders = [
            f"{role_dir.name}: {error}"
            for role_dir in sorted(p for p in ROLES_DIR.iterdir() if p.is_dir())
            for declared, block in [ipv6_block(role_dir)]
            if declared
            for error in schema_errors(block)
        ]
        if offenders:
            self.fail(
                "meta/networks.yml MUST carry a valid ipv6 block "
                "(see docs/contributing/design/role/services/layout.md):\n"
                + "\n".join(f"  - {o}" for o in offenders)
            )

    def test_every_role_with_network_code_declares_a_state(self):
        offenders = [
            row.role for row in audit_roles(ROLES_DIR) if row.state == UNDECLARED
        ]
        if offenders:
            self.fail(
                "A role that binds, listens, resolves or filters by address "
                "MUST declare ipv6.state in meta/networks.yml, a file with "
                "only the ipv6 block where the role has no network of its own:\n"
                + "\n".join(f"  - {o}" for o in offenders)
            )

    def test_verified_roles_have_no_static_findings(self):
        offenders = [
            f"{row.role}: {finding}"
            for row in audit_roles(ROLES_DIR)
            if row.state == STATE_VERIFIED
            for finding in row.findings
        ]
        if offenders:
            self.fail(
                "A verified role MUST bind from bind_any, resolve AAAA and "
                "allow-list both families "
                "(make network-ipv6-audit lists every finding):\n"
                + "\n".join(f"  - {o}" for o in offenders)
            )


if __name__ == "__main__":
    unittest.main()
