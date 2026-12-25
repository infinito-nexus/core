# covers: meta/categories.yml meta/distros.yml roles/web-app-email/vars/main.yml roles/web-app-keycloak/vars/main.yml
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.unit.python.utils.roles.lifecycle_evidence._tree import (
    EMAIL,
    EMAIL_BLOCK,
    SSO_BLOCK,
    Body,
    cli_test,
    providers,
    role,
    spec,
    write,
)
from utils.roles.lifecycle_evidence.criteria.cli import SCRIPT, cli_criterion
from utils.roles.lifecycle_evidence.criteria.integrations import (
    integration_criterion,
)
from utils.roles.lifecycle_evidence.criteria.inventory import load_groups
from utils.roles.lifecycle_evidence.criteria.playwright import (
    ENV_TEMPLATE,
    playwright_criterion,
)
from utils.roles.lifecycle_evidence.criteria.readme import (
    KNOWN_BROKEN_BANNER,
    NO_SSO_BANNER,
    known_broken_criterion,
)
from utils.roles.lifecycle_evidence.criteria.release import (
    hotfix_reason,
    release_criterion,
)
from utils.roles.lifecycle_evidence.criteria.review import review_criterion
from utils.roles.lifecycle_evidence.criteria.sso import sso_criterion
from utils.roles.lifecycle_evidence.model import (
    BACKEND,
    FAILED,
    MET,
    MISSING,
    WEB,
    Approval,
    Hotfix,
    PullRequest,
    Release,
    role_kind,
)

LDAP_BLOCK = "ldap:\n  enabled: \"{{ 'svc-db-openldap' in group_names }}\"\n"
SAML_BLOCK = (
    "sso:\n  enabled: \"{{ 'web-app-keycloak' in group_names }}\"\n  flavor: saml\n"
)
PLAIN = "# X\n"
BACKEND_ROLE = "svc-db-x"


class _Tree(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.roles_dir = Path(self._tmp.name) / "roles"
        providers(self.roles_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _role(self, blocks: str, spec: str | None, readme: str) -> Path:
        return role(self.roles_dir, "web-app-x", "beta", Body(blocks, spec, readme))


class TestKind(unittest.TestCase):
    def test_only_web_app_and_web_svc_roles_are_web_roles(self) -> None:
        roles = ("web-app-x", "web-svc-x", "web-opt-x", "svc-db-x", "sys-ctl-x")
        self.assertEqual(
            [role_kind(r) for r in roles], [WEB, WEB, BACKEND, BACKEND, BACKEND]
        )


class TestPlaywright(_Tree):
    def _status(self, spec_text: str) -> str:
        return playwright_criterion(self._role("", spec_text, PLAIN)).status

    def test_a_test_asserting_in_its_own_body_meets_it(self) -> None:
        self.assertEqual(self._status(spec()), MET)

    def test_a_comment_inside_the_test_does_not_end_its_body(self) -> None:
        text = 'test("x", async () => {\n  // don\'t (yet)\n  expect(1).toBe(1);\n});\n'
        self.assertEqual(self._status(text), MET)

    def test_an_assertion_only_a_helper_makes_fails_it(self) -> None:
        text = (
            "async function check(page) { expect(page).toBeTruthy(); }\n"
            'test("x", async ({ page }) => { /x/.test("x"); await check(page); });\n'
        )
        self.assertEqual(self._status(text), FAILED)

    def test_a_missing_env_template_fails_it(self) -> None:
        role_dir = self._role("", spec(), PLAIN)
        (role_dir / ENV_TEMPLATE).unlink()
        self.assertEqual(playwright_criterion(role_dir).status, FAILED)


class TestCli(_Tree):
    def test_env_template_and_script_meet_it_and_a_missing_script_fails_it(
        self,
    ) -> None:
        role_dir = cli_test(self._role("", None, PLAIN), "X=1\n", "true\n")
        met = cli_criterion(role_dir).status
        (role_dir / SCRIPT).unlink()
        self.assertEqual((met, cli_criterion(role_dir).status), (MET, FAILED))


class TestSso(_Tree):
    def test_oidc_against_keycloak_meets_it(self) -> None:
        self.assertEqual(sso_criterion(self._role(SSO_BLOCK, None, PLAIN)).status, MET)

    def test_ldap_meets_it_without_oidc(self) -> None:
        role_dir = self._role(LDAP_BLOCK, None, PLAIN)
        self.assertEqual(sso_criterion(role_dir).status, MET)

    def test_the_readme_banner_meets_it_without_any_adapter(self) -> None:
        role_dir = self._role("", None, f"# X\n\n{NO_SSO_BANNER} None.\n")
        self.assertEqual(sso_criterion(role_dir).status, MET)

    def test_saml_alone_fails_it(self) -> None:
        role_dir = self._role(SAML_BLOCK, None, PLAIN)
        self.assertEqual(sso_criterion(role_dir).status, FAILED)


class TestReadme(_Tree):
    def test_a_known_broken_banner_fails_it(self) -> None:
        role_dir = self._role("", None, f"# X\n\n{KNOWN_BROKEN_BANNER} Login.\n")
        self.assertEqual(known_broken_criterion(role_dir).status, FAILED)

    def test_the_words_outside_a_banner_do_not(self) -> None:
        role_dir = self._role("", None, "# X\n\nWhen SSH is known broken, ...\n")
        self.assertEqual(known_broken_criterion(role_dir).status, MET)


class TestIntegrations(_Tree):
    def _status(self, role_dir: Path, ci: dict[str, str]) -> str:
        return integration_criterion(role_dir, self.roles_dir, ci.__getitem__).status

    def test_a_peer_consumer_manifest_covers_it_with_the_peer_green(self) -> None:
        write(
            self.roles_dir / EMAIL / ENV_TEMPLATE,
            "T={{ lookup('roles_with_service', 'email') }}\n",
        )
        role_dir = self._role(EMAIL_BLOCK, "test('x')\n", PLAIN)
        self.assertEqual(self._status(role_dir, {EMAIL: MET}), MET)
        self.assertEqual(self._status(role_dir, {EMAIL: FAILED}), FAILED)

    def test_an_own_gate_counts_the_role_own_ci(self) -> None:
        role_dir = self._role(EMAIL_BLOCK, 'isServiceEnabled("email")\n', PLAIN)
        self.assertEqual(self._status(role_dir, {"web-app-x": MISSING}), MISSING)

    def test_reading_the_env_flag_counts_as_an_own_gate(self) -> None:
        spec = "if (env.EMAIL_SERVICE_ENABLED) {}\n"
        role_dir = self._role(EMAIL_BLOCK, spec, PLAIN)
        self.assertEqual(self._status(role_dir, {"web-app-x": MET}), MET)

    def test_a_suppressed_entry_is_no_integration(self) -> None:
        blocks = "# nocheck: playwright-service-flag  no surface\n" + EMAIL_BLOCK
        role_dir = self._role(blocks, "test('x')\n", PLAIN)
        self.assertEqual(self._status(role_dir, {}), MET)

    def _backend(self) -> Path:
        return role(
            self.roles_dir, BACKEND_ROLE, "beta", Body(EMAIL_BLOCK, None, PLAIN)
        )

    def test_the_cli_test_env_naming_the_flag_counts_the_role_own_ci(self) -> None:
        role_dir = cli_test(self._backend(), "EMAIL_SERVICE_ENABLED=true\n", "")
        self.assertEqual(self._status(role_dir, {BACKEND_ROLE: MET}), MET)

    def test_a_provider_cli_consumer_manifest_counts_the_provider_ci(self) -> None:
        manifest = "C={{ lookup('roles_with_service', 'email') }}\n"
        cli_test(self.roles_dir / EMAIL, manifest, "true\n")
        role_dir = self._backend()
        self.assertEqual(
            [self._status(role_dir, {EMAIL: s}) for s in (MET, FAILED)], [MET, FAILED]
        )

    def test_a_provider_script_naming_the_role_counts_the_provider_ci(self) -> None:
        cli_test(self.roles_dir / EMAIL, "X=1\n", f"check {BACKEND_ROLE}\n")
        self.assertEqual(self._status(self._backend(), {EMAIL: MET}), MET)

    def test_a_provider_script_naming_a_longer_role_id_does_not(self) -> None:
        cli_test(self.roles_dir / EMAIL, "X=1\n", f"check {BACKEND_ROLE}-two\n")
        self.assertEqual(self._status(self._backend(), {EMAIL: MET}), FAILED)


class TestInventory(unittest.TestCase):
    def test_hosts_of_nested_children_count_for_the_role_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write(
                Path(tmp) / "inv.yml",
                "all:\n  children:\n    web:\n      children:\n"
                "        web-app-x:\n          hosts:\n            h1:\n"
                "    web-app-y: {}\n",
            )
            groups = load_groups(path)
        self.assertEqual((groups["web-app-x"], groups["web-app-y"]), ({"h1"}, set()))


class TestReview(unittest.TestCase):
    def _pull(self, *approvals: Approval) -> PullRequest:
        return PullRequest(1, "https://pr/1", "bob", approvals)

    def test_self_bot_agent_and_outsider_approvals_do_not_count(self) -> None:
        pull = self._pull(
            Approval("bob", "MEMBER", False),
            Approval("ci[bot]", "MEMBER", True),
            Approval("agent-x", "MEMBER", False),
            Approval("eve", "NONE", False),
        )
        criterion = review_criterion([pull], frozenset({"agent-x"}))
        self.assertEqual(criterion.status, MISSING)

    def test_a_maintainer_approval_meets_it(self) -> None:
        pull = self._pull(Approval("alice", "OWNER", False))
        self.assertEqual(review_criterion([pull], frozenset()).status, MET)


class TestRelease(unittest.TestCase):
    def test_only_the_hotfix_label_marks_a_hotfix(self) -> None:
        self.assertEqual(
            [
                hotfix_reason(["🚑 hotfix"]) is not None,
                hotfix_reason(["bug", "🚑 hotfix"]) is not None,
                hotfix_reason(["bug"]) is not None,
                hotfix_reason([]) is not None,
            ],
            [True, True, False, False],
        )

    def test_status_follows_tag_and_hotfixes(self) -> None:
        hotfix = Hotfix("a" * 40, "https://pr/2", "label 🚑 hotfix")
        self.assertEqual(
            [
                release_criterion(Release(None, "", ())).status,
                release_criterion(Release("v1", "u", (hotfix,))).status,
                release_criterion(Release("v1", "u", ())).status,
            ],
            [FAILED, FAILED, MET],
        )


if __name__ == "__main__":
    unittest.main()
