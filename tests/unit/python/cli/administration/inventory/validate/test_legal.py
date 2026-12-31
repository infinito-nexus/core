# covers: ansible.cfg group_vars/** plugins/filter/** plugins/lookup/** roles/*/meta/** roles/web-svc-legal/vars/main.yml
from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cli.administration.inventory.validate.legal import validate_legal_pages

from . import PROJECT_ROOT

ROLES_DIR = PROJECT_ROOT / "roles"
SITES = ["web-svc-legal", "web-app-littlejs", "svc-ai-freellmapi"]
PROVIDER_KEY = "service_provider.legal.providers.svc-ai-freellmapi"
VAULTED_CREDENTIAL = (
    "applications:\n"
    "  web-app-keycloak:\n"
    "    credentials:\n"
    "      database_password: !vault |\n"
    "        $ANSIBLE_VAULT;1.1;AES256\n"
    "        61626364\n"
)
PROVIDERS = (
    "service_provider:\n"
    "  legal:\n"
    "    providers:\n"
    "      svc-ai-freellmapi:\n"
    "        - name: Example AI\n"
    "          country: DE\n"
)
VAULTED_COUNTRY = PROVIDERS.replace(
    "DE", "!vault |\n            $ANSIBLE_VAULT;1.1;AES256\n            61626364"
)


class _Inventory(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def groups(self, relative: str, host: str, groups: list[str]) -> Path:
        members = "".join(
            f"    {group}:\n      hosts:\n        {host}:\n" for group in groups
        )
        return self.write(relative, f"all:\n  children:\n{members}")


class TestRefusedInventory(_Inventory):
    def test_the_missing_group_and_the_missing_provider_are_both_named(self):
        self.groups("servers.yml", "bare", SITES)
        unlinked, undeclared = validate_legal_pages(self.root, ROLES_DIR)
        self.assertIn("bare: the group web-svc-menu is missing", unlinked)
        self.assertIn("web-app-littlejs (", unlinked)
        self.assertIn(f"bare: {PROVIDER_KEY} is missing", undeclared)


class TestRefusedProviders(_Inventory):
    def judge(self, legal: str) -> list[str]:
        self.groups("servers.yml", "ready", [*SITES, "web-svc-menu"])
        self.write("host_vars/ready.yml", f"service_provider: {{legal: {legal}}}\n")
        return validate_legal_pages(self.root, ROLES_DIR)

    def test_a_provider_the_deploy_does_not_accept_is_named(self):
        no_list = self.judge("{providers: {svc-ai-freellmapi: }}")
        self.assertEqual(len(no_list), 1)
        self.assertIn(f"ready: {PROVIDER_KEY}: must be a list", no_list[0])

    def test_every_wrong_provider_and_processor_is_named_at_once(self):
        abroad, processor = sorted(
            self.judge(
                "{processors: [{name: Example Hosting, country: DE}],"
                " providers: {svc-ai-freellmapi: [{name: Example AI, country: US}]}}"
            ),
            key=lambda message: "processors" in message,
        )
        self.assertIn(f"ready: {PROVIDER_KEY}[0]: missing `safeguard`", abroad)
        self.assertIn(
            "ready: service_provider.legal.processors[0]: missing `purpose`", processor
        )

    def test_a_list_in_place_of_a_word_is_named(self):
        errors = self.judge(
            "{processors: [{name: Example, purpose: [hosting], country: DE}],"
            " providers: {svc-ai-freellmapi:"
            " [{name: Example AI, country: US, safeguard: [adequacy]}]}}"
        )
        self.assertEqual(len(errors), 2)

    def test_keys_of_two_types_are_both_named(self):
        errors = self.judge(
            "{providers: {svc-ai-freellmapi:"
            " [{name: Example AI, country: DE, 1: one, two: 2}]}}"
        )
        self.assertEqual(len(errors), 2)

    def test_a_text_in_place_of_the_settings_is_left_to_the_deploy(self):
        self.groups("servers.yml", "ready", [*SITES, "web-svc-menu"])
        self.write("host_vars/ready.yml", "service_provider: Example\n")
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_legal_pages(self.root, ROLES_DIR)
        self.assertEqual(errors, [])
        self.assertIn(
            "ready: the legal pages could not be checked", warnings.getvalue()
        )

    def test_a_vaulted_country_is_left_to_the_deploy(self):
        self.groups("servers.yml", "ready", [*SITES, "web-svc-menu"])
        self.write("host_vars/ready.yml", VAULTED_COUNTRY)
        self.assertEqual(validate_legal_pages(self.root, ROLES_DIR), [])

    def test_a_wrong_provider_of_a_role_not_on_the_host_stops_nothing(self):
        errors = self.judge(
            "{providers: {svc-ai-freellmapi: [{name: Example AI, country: DE}],"
            " web-app-x: broken}}"
        )
        self.assertEqual(errors, [])


class TestAcceptedInventory(_Inventory):
    def test_the_group_and_the_provider_pass_beside_a_vaulted_credential(self):
        self.groups("servers.yml", "ready", [*SITES, "web-svc-menu"])
        self.write("host_vars/ready/main.yml", PROVIDERS)
        self.write("host_vars/ready/vault.yml", VAULTED_CREDENTIAL)
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_legal_pages(self.root, ROLES_DIR)
        self.assertEqual((errors, warnings.getvalue()), ([], ""))


class TestSwitchedOffBar(_Inventory):
    def test_a_bar_an_inventory_switches_off_is_named_by_its_switch(self):
        self.groups(
            "servers.yml", "dark", ["web-svc-legal", "web-app-littlejs", "web-svc-menu"]
        )
        self.write(
            "host_vars/dark.yml",
            "applications:\n"
            "  web-app-littlejs:\n"
            "    services:\n"
            "      menu:\n"
            "        enabled: false\n",
        )
        errors = validate_legal_pages(self.root, ROLES_DIR)
        self.assertEqual(len(errors), 1)
        self.assertIn("dark: services.menu.enabled is off", errors[0])
        self.assertIn("web-app-littlejs (", errors[0])


class TestDeployOfOneApplication(_Inventory):
    def judge(self, *applications: str) -> tuple[list[str], str]:
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_legal_pages(
                self.root, ROLES_DIR, applications=applications
            )
        return errors, warnings.getvalue()

    def test_a_deploy_that_never_runs_the_legal_role_only_warns(self):
        self.groups("servers.yml", "bare", [*SITES, "web-app-gitea"])
        errors, warnings = self.judge("web-app-gitea")
        self.assertEqual(errors, [])
        self.assertIn("bare: the group web-svc-menu is missing", warnings)
        self.assertIn(f"bare: {PROVIDER_KEY} is missing", warnings)
        self.assertIn("a deploy of the whole server stops", warnings)

    def test_a_deploy_that_pulls_the_legal_role_in_is_refused(self):
        self.groups("servers.yml", "bare", [*SITES, "web-app-dashboard"])
        errors, warnings = self.judge("web-app-gitea", "web-app-dashboard")
        self.assertEqual((len(errors), warnings), (2, ""))


class TestDeployOfOneHost(_Inventory):
    def test_another_host_of_the_inventory_does_not_stop_it(self):
        self.write(
            "servers.yml",
            "all:\n"
            "  children:\n"
            "    web-svc-legal: {hosts: {bare: , ready: }}\n"
            "    web-app-littlejs: {hosts: {bare: , ready: }}\n"
            "    web-svc-menu: {hosts: {ready: }}\n",
        )
        self.assertEqual(validate_legal_pages(self.root, ROLES_DIR, limit="ready"), [])
        refused = validate_legal_pages(self.root, ROLES_DIR, limit="bare")
        self.assertEqual(len(refused), 1)
        self.assertIn("bare: the group web-svc-menu is missing", refused[0])


class TestUncheckedInventory(_Inventory):
    def test_a_host_without_the_legal_pages_has_nothing_to_check(self):
        self.groups("servers.yml", "plain", ["web-app-littlejs", "svc-ai-freellmapi"])
        self.assertEqual(validate_legal_pages(self.root, ROLES_DIR), [])

    def test_a_deploy_judges_only_the_hosts_of_its_inventory_file(self):
        self.groups("bare.yml", "bare", SITES)
        plain = self.groups("plain.yml", "plain", ["web-app-littlejs"])
        self.assertEqual(validate_legal_pages(self.root, ROLES_DIR, str(plain)), [])

    def test_a_roles_tree_without_the_legal_role_has_nothing_to_check(self):
        self.groups("servers.yml", "bare", SITES)
        self.assertEqual(validate_legal_pages(self.root, self.root / "roles"), [])

    def test_a_directory_without_an_inventory_file_has_nothing_to_check(self):
        self.write("notes.yml", "users: {}\n")
        self.assertEqual(validate_legal_pages(self.root, ROLES_DIR), [])

    def test_variables_that_do_not_resolve_leave_a_warning_for_the_deploy(self):
        self.groups("servers.yml", "sealed", SITES)
        self.write("host_vars/sealed.yml", "$ANSIBLE_VAULT;1.1;AES256\n61626364\n")
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_legal_pages(self.root, ROLES_DIR)
        self.assertEqual(errors, [])
        self.assertIn(
            "sealed: the legal pages could not be checked", warnings.getvalue()
        )


if __name__ == "__main__":
    unittest.main()
