# covers: agents/firewall/roles.yml
from __future__ import annotations

import io
import unittest
import unittest.mock as mock

from utils import PROJECT_ROOT
from utils.agents.pre_push import bound, push_verdict, refusals, secret_hits
from utils.agents.redact import MASK
from utils.cache.yaml import load_yaml

ROLES_FILE = PROJECT_ROOT / "agents" / "firewall" / "roles.yml"
CONTRIBUTOR = "autonomous-contributor"
SEEDED = "ghp_" + "a" * 36


class TestVerdictAndScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.roles = load_yaml(ROLES_FILE)

    def test_contributor_may_push_to_the_fork_only(self) -> None:
        firewall = bound(self.roles, [CONTRIBUTOR])
        verdicts = {
            r: push_verdict(firewall, r) for r in ("fork", "upstream", "origin")
        }
        self.assertEqual(
            verdicts, {"fork": "allow", "upstream": "deny", "origin": "deny"}
        )

    def test_bound_roles_fold_and_deny_wins(self) -> None:
        firewall = bound(self.roles, ["counsel", CONTRIBUTOR])
        self.assertEqual(push_verdict(firewall, "fork"), "deny")

    def test_removed_lines_and_clean_lines_are_no_hit(self) -> None:
        patch = f"--- a/x\n+++ b/x\n-export GH={SEEDED}\n+clean line\n"
        self.assertEqual(secret_hits(patch), [])

    def test_added_private_key_is_one_masked_hit(self) -> None:
        key = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----"
        patch = "".join(f"+{line}\n" for line in key.splitlines())
        self.assertEqual(secret_hits(patch), [MASK])

    def test_unknown_role_denies_and_no_update_line_is_no_scan(self) -> None:
        firewall = bound(self.roles, ["no-such-role"])
        self.assertEqual(
            refusals(firewall, "fork", io.StringIO("")),
            ["firewall deny: app(fork/push):create"],
        )

    def test_a_local_ref_with_spaces_is_still_scanned(self) -> None:
        firewall = bound(self.roles, [CONTRIBUTOR])
        update = f"HEAD@{{1 day ago}} {'a' * 40} refs/heads/x {'0' * 40}\n"
        with mock.patch(
            "utils.agents.pre_push.outgoing_patch",
            return_value=f"+export GH={SEEDED}\n",
        ):
            reasons = refusals(firewall, "fork", io.StringIO(update))
        self.assertEqual(
            reasons, [f"HEAD@{{1 day ago}}: secret in the diff: export GH={MASK}"]
        )

    def test_an_unreadable_update_line_refuses_the_push(self) -> None:
        firewall = bound(self.roles, [CONTRIBUTOR])
        self.assertEqual(
            refusals(firewall, "fork", io.StringIO("garbage\n")),
            ["unreadable ref update: garbage"],
        )


if __name__ == "__main__":
    unittest.main()
