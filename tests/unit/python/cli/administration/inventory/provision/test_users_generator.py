# covers: ansible.cfg meta/distros.yml roles/**
import importlib.util
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from cli.administration.inventory.provision.credentials_generator import (
    generate_credentials_for_roles,
)
from cli.administration.inventory.provision.passwords import (
    generate_declared_user_password,
    generate_user_password,
)
from cli.administration.inventory.provision.users_generator import (
    generate_user_passwords,
    has_pinned_password,
    required_user_policies,
)
from cli.administration.inventory.validate.users import compare_user_keys
from plugins.filter.reserved_users import non_reserved_users
from utils.cache import ROLES_DIR
from utils.cache.files import read_text
from utils.cache.users import FALLBACK_USER_PASSWORD, get_user_defaults
from utils.roles.mapping import ROLE_FILE_META_USERS

MODULE = "cli.administration.inventory.provision.users_generator"
CREDENTIALS_MODULE = "cli.administration.inventory.provision.credentials_generator"
RUAMEL_MODULE = "cli.administration.inventory.ruamel_io"

REALISTIC_HOST_VARS = """\
---
# Deployment-wide switches. This comment must survive the round trip.
TLS_ENABLED: true

ansible_become_password: !vault |
  $ANSIBLE_VAULT;1.1;AES256
  36613066303561353835
  3131316536383864370a

applications:
  web-app-a:
    credentials:
      # The role's own generated secret.
      api_key: !vault |
        $ANSIBLE_VAULT;1.1;AES256
        62343439323132313
        6161326533353863
    features:
      matomo: true   # trailing comment
"""

VAULTED = """\
{name}: !vault |
  $ANSIBLE_VAULT;1.1;AES256
    ENCRYPTEDVALUE
"""


def _yaml():
    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True
    return yaml_rt


def _write_role_users(roles_dir: Path, application_id: str, body: str) -> None:
    users_file = roles_dir / application_id / ROLE_FILE_META_USERS
    users_file.parent.mkdir(parents=True, exist_ok=True)
    users_file.write_text(body, encoding="utf-8")


class TestRequiredUserPolicies(unittest.TestCase):
    def test_a_reservation_of_an_unresolved_role_is_not_required(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-a", "alice: {}\n")
            _write_role_users(roles_dir, "web-app-b", "bob:\n  accounts: []\n")

            self.assertEqual(
                ["alice"], list(required_user_policies(roles_dir, ["web-app-a"]))
            )

    def test_a_reservation_of_a_resolved_role_is_required(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir, "web-app-a", "stalwartadmin:\n  accounts: []\n"
            )

            self.assertEqual(
                ["stalwartadmin"],
                list(required_user_policies(roles_dir, ["web-app-a"])),
            )

    def test_a_directory_only_principal_needs_no_password_resolved_or_not(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir,
                "web-app-a",
                "probe:\n  accounts: [directory]\n"
                "both:\n  accounts: [directory, identity]\n",
            )

            self.assertEqual(["both"], list(required_user_policies(roles_dir, [])))
            self.assertEqual(
                ["both"], list(required_user_policies(roles_dir, ["web-app-a"]))
            )

    def test_a_bot_of_an_unresolved_role_is_required(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-a", "alice: {}\n")
            _write_role_users(
                roles_dir,
                "web-app-b",
                "no-reply:\n  roles: [bot]\n  accounts: [mailbox]\n",
            )

            self.assertIn("no-reply", required_user_policies(roles_dir, ["web-app-a"]))

    def test_a_bot_without_an_account_of_its_own_is_required(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir, "web-app-b", "relay:\n  roles: [bot]\n  accounts: []\n"
            )

            self.assertEqual(["relay"], list(required_user_policies(roles_dir, [])))

    def test_an_identity_user_of_an_unresolved_role_is_required(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-b", "hermes: {}\n")

            self.assertEqual(["hermes"], list(required_user_policies(roles_dir, [])))

    def test_a_password_an_unresolved_role_states_outright_is_left_to_it(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir,
                "web-app-b",
                "breakglass:\n  password: '{{ ansible_become_password }}'\n",
            )

            self.assertEqual({}, required_user_policies(roles_dir, []))

    def test_a_provisioned_user_takes_the_policy_of_its_unresolved_role(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir,
                "web-app-b",
                "relay:\n  roles: [bot]\n  password:\n    algorithm: alphanumeric\n",
            )

            self.assertEqual(
                {"relay": {"algorithm": "alphanumeric", "validation": None}},
                required_user_policies(roles_dir, []),
            )

    def test_a_user_declared_by_two_roles_appears_once(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-a", "administrator: {}\nalice: {}\n")
            _write_role_users(roles_dir, "web-app-b", "administrator: {}\n")

            self.assertEqual(
                ["administrator", "alice"],
                list(required_user_policies(roles_dir, ["web-app-a", "web-app-b"])),
            )

    def test_a_role_without_users_contributes_none(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-a", "alice: {}\n")

            self.assertEqual(
                ["alice"],
                list(
                    required_user_policies(roles_dir, ["web-app-a", "web-app-missing"])
                ),
            )

    def test_a_malformed_definition_aborts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-a", "alice: not-a-mapping\n")

            with self.assertRaises(SystemExit):
                required_user_policies(roles_dir, ["web-app-a"])


class TestHasPinnedPassword(unittest.TestCase):
    def test_a_vaulted_password_is_a_pin(self):
        node = _yaml().load(VAULTED.format(name="password"))
        self.assertTrue(has_pinned_password(node))

    def test_a_missing_or_empty_password_is_no_pin(self):
        for user in ({}, {"password": ""}, {"password": None}, None, "x"):
            with self.subTest(user=user):
                self.assertFalse(has_pinned_password(user))


class TestGenerateUserPasswords(unittest.TestCase):
    def _run(self, declared, application_ids, existing=None):
        yaml_rt = _yaml()
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir) / "roles"
            for application_id, body in declared.items():
                _write_role_users(roles_dir, application_id, body)

            host_vars_file = Path(tmpdir) / "host.yml"
            vault_pw_file = Path(tmpdir) / ".password"
            vault_pw_file.write_text("dummy\n", encoding="utf-8")

            if existing is not None:
                with host_vars_file.open("w", encoding="utf-8") as handle:
                    yaml_rt.dump(existing, handle)

            with (
                patch(f"{RUAMEL_MODULE}.VaultHandler") as vault,
                patch(
                    f"{MODULE}.generate_declared_user_password", return_value="plain"
                ),
            ):
                vault.return_value.encrypt_string.side_effect = lambda _plain, name: (
                    VAULTED.format(name=name)
                )
                count = generate_user_passwords(
                    roles_dir=roles_dir,
                    application_ids=application_ids,
                    host_vars_file=host_vars_file,
                    vault_password_file=vault_pw_file,
                )

            if not host_vars_file.exists():
                return count, None
            with host_vars_file.open("r", encoding="utf-8") as handle:
                return count, yaml_rt.load(handle)

    def test_every_required_user_gets_a_vaulted_password(self):
        count, doc = self._run(
            {"web-app-a": "administrator: {}\nbiber: {}\n"}, ["web-app-a"]
        )

        self.assertEqual(2, count)
        for username in ("administrator", "biber"):
            node = doc["users"][username]["password"]
            self.assertEqual("!vault", getattr(node, "tag", None))

    def test_a_reservation_of_an_unresolved_role_is_not_pinned(self):
        count, doc = self._run(
            {"web-app-a": "alice: {}\n", "web-app-b": "bob:\n  accounts: []\n"},
            ["web-app-a"],
        )

        self.assertEqual(1, count)
        self.assertIn("alice", doc["users"])
        self.assertNotIn("bob", doc["users"])

    def test_a_bot_of_an_unresolved_role_is_pinned(self):
        count, doc = self._run(
            {
                "web-app-a": "alice:\n  accounts: []\n",
                "web-app-b": "no-reply:\n  roles: [bot]\n  accounts: [mailbox]\n",
            },
            ["web-app-a"],
        )

        self.assertEqual(2, count)
        self.assertEqual(
            "!vault", getattr(doc["users"]["no-reply"]["password"], "tag", None)
        )

    def test_an_existing_password_is_never_overwritten(self):
        existing = CommentedMap()
        users = CommentedMap()
        biber = CommentedMap()
        biber["password"] = "KEEP_ME"
        users["biber"] = biber
        existing["users"] = users

        count, doc = self._run(
            {"web-app-a": "administrator: {}\nbiber: {}\n"},
            ["web-app-a"],
            existing=existing,
        )

        self.assertEqual(1, count)
        self.assertEqual("KEEP_ME", doc["users"]["biber"]["password"])
        self.assertEqual(
            "!vault", getattr(doc["users"]["administrator"]["password"], "tag", None)
        )

    def test_a_second_run_writes_nothing(self):
        yaml_rt = _yaml()
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir) / "roles"
            _write_role_users(roles_dir, "web-app-a", "biber: {}\n")

            host_vars_file = Path(tmpdir) / "host.yml"
            vault_pw_file = Path(tmpdir) / ".password"
            vault_pw_file.write_text("dummy\n", encoding="utf-8")

            with (
                patch(f"{RUAMEL_MODULE}.VaultHandler") as vault,
                patch(
                    f"{MODULE}.generate_declared_user_password", return_value="plain"
                ),
            ):
                vault.return_value.encrypt_string.side_effect = lambda _plain, name: (
                    VAULTED.format(name=name)
                )
                first = generate_user_passwords(
                    roles_dir=roles_dir,
                    application_ids=["web-app-a"],
                    host_vars_file=host_vars_file,
                    vault_password_file=vault_pw_file,
                )
                with host_vars_file.open("r", encoding="utf-8") as handle:
                    after_first = yaml_rt.load(handle)
                second = generate_user_passwords(
                    roles_dir=roles_dir,
                    application_ids=["web-app-a"],
                    host_vars_file=host_vars_file,
                    vault_password_file=vault_pw_file,
                )
                with host_vars_file.open("r", encoding="utf-8") as handle:
                    after_second = yaml_rt.load(handle)

        self.assertEqual(1, first)
        self.assertEqual(0, second)
        self.assertEqual(
            str(after_first["users"]["biber"]["password"]),
            str(after_second["users"]["biber"]["password"]),
        )

    def test_other_inventory_keys_survive(self):
        existing = CommentedMap()
        existing["TLS_ENABLED"] = True

        _count, doc = self._run({"web-app-a": "biber: {}\n"}, ["web-app-a"], existing)

        self.assertIs(True, doc["TLS_ENABLED"])

    def test_no_required_users_writes_no_file(self):
        count, doc = self._run({"web-app-a": "alice:\n  accounts: []\n"}, [])

        self.assertEqual(0, count)
        self.assertIsNone(doc)


class TestGeneratedPasswordIsShellSafe(unittest.TestCase):
    """The value travels Ansible -> shell -> container exec -> runtime env."""

    SHELL_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    REALM_POLICY = re.compile(
        r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{16,}$"
    )

    def test_only_unreserved_marks_survive_into_a_user_password(self):
        for _ in range(200):
            password = generate_user_password()
            self.assertRegex(
                password,
                self.SHELL_SAFE,
                f"{password!r} carries punctuation the exec chain mangles; only "
                "the URL-unreserved marks - _ . are known to survive it",
            )

    def test_every_password_satisfies_the_realm_policy(self):
        for _ in range(200):
            password = generate_user_password()
            self.assertRegex(password, self.REALM_POLICY)
            self.assertRegex(password, r"[-_.]")

    def test_the_password_is_long_enough_to_afford_the_smaller_alphabet(self):
        self.assertGreaterEqual(len(generate_user_password()), 64)

    def test_a_password_shorter_than_the_realm_minimum_is_refused(self):
        with self.assertRaises(ValueError):
            generate_user_password(8)


class TestRealisticInventoryRoundTrip(unittest.TestCase):
    """The generator rewrites the whole host_vars, so nothing else may shift."""

    def _pin(self, tmpdir: Path):
        roles_dir = tmpdir / "roles"
        _write_role_users(roles_dir, "web-app-a", "biber: {}\n")

        host_vars_file = tmpdir / "host.yml"
        host_vars_file.write_text(REALISTIC_HOST_VARS, encoding="utf-8")
        vault_pw_file = tmpdir / ".password"
        vault_pw_file.write_text("dummy\n", encoding="utf-8")

        with (
            patch(f"{RUAMEL_MODULE}.VaultHandler") as vault,
            patch(f"{MODULE}.generate_declared_user_password", return_value="plain"),
        ):
            vault.return_value.encrypt_string.side_effect = lambda _plain, name: (
                VAULTED.format(name=name)
            )
            generate_user_passwords(
                roles_dir=roles_dir,
                application_ids=["web-app-a"],
                host_vars_file=host_vars_file,
                vault_password_file=vault_pw_file,
            )
        return host_vars_file

    def test_comments_and_vault_scalars_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            host_vars_file = self._pin(Path(tmp))
            written = read_text(host_vars_file)

        self.assertIn(
            "# Deployment-wide switches. This comment must survive the round trip.",
            written,
        )
        self.assertIn("# The role's own generated secret.", written)
        self.assertIn("# trailing comment", written)
        self.assertIn("ansible_become_password: !vault |", written)
        self.assertIn("api_key: !vault |", written)
        self.assertIn("3131316536383864370a", written)
        self.assertIn("6161326533353863", written)

    def test_every_pre_existing_value_is_unchanged(self):
        yaml_rt = _yaml()
        with tempfile.TemporaryDirectory() as tmp:
            host_vars_file = self._pin(Path(tmp))
            with host_vars_file.open("r", encoding="utf-8") as handle:
                doc = yaml_rt.load(handle)

        self.assertIs(True, doc["TLS_ENABLED"])
        self.assertIs(True, doc["applications"]["web-app-a"]["features"]["matomo"])
        self.assertEqual(
            "!vault",
            getattr(
                doc["applications"]["web-app-a"]["credentials"]["api_key"], "tag", None
            ),
        )
        self.assertEqual(
            "!vault", getattr(doc["users"]["biber"]["password"], "tag", None)
        )

    def test_the_generated_block_passes_the_inventory_validator(self):
        yaml_rt = _yaml()
        with tempfile.TemporaryDirectory() as tmp:
            host_vars_file = self._pin(Path(tmp))
            with host_vars_file.open("r", encoding="utf-8") as handle:
                doc = yaml_rt.load(handle)

        errors = compare_user_keys(
            doc["users"], {"biber": {"username": "biber"}}, "test"
        )

        self.assertEqual([], errors)


class TestHandoffToCredentialsGenerator(unittest.TestCase):
    """Credential generation rewrites the same document immediately afterwards."""

    def test_the_pinned_users_survive_credentials_generation(self):
        yaml_rt = _yaml()
        snippet = yaml_rt.load(
            "applications:\n"
            "  web-app-a:\n"
            "    secrets:\n"
            "      credentials:\n"
            "        api_key: generated\n"
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            roles_dir = tmpdir / "roles"
            _write_role_users(roles_dir, "web-app-a", "biber: {}\n")

            host_vars_file = tmpdir / "host.yml"
            vault_pw_file = tmpdir / ".password"
            vault_pw_file.write_text("dummy\n", encoding="utf-8")

            with (
                patch(f"{RUAMEL_MODULE}.VaultHandler") as vault,
                patch(
                    f"{MODULE}.generate_declared_user_password", return_value="plain"
                ),
            ):
                vault.return_value.encrypt_string.side_effect = lambda _plain, name: (
                    VAULTED.format(name=name)
                )
                generate_user_passwords(
                    roles_dir=roles_dir,
                    application_ids=["web-app-a"],
                    host_vars_file=host_vars_file,
                    vault_password_file=vault_pw_file,
                )

            with patch(
                f"{CREDENTIALS_MODULE}._generate_credentials_snippet_for_app",
                return_value=snippet,
            ):
                generate_credentials_for_roles(
                    application_ids=["web-app-a"],
                    roles_dir=roles_dir,
                    host_vars_file=host_vars_file,
                    vault_password_file=vault_pw_file,
                    project_root=tmpdir,
                    env=None,
                )

            with host_vars_file.open("r", encoding="utf-8") as handle:
                doc = yaml_rt.load(handle)

        self.assertEqual(
            "!vault", getattr(doc["users"]["biber"]["password"], "tag", None)
        )
        self.assertEqual(
            "generated",
            doc["applications"]["web-app-a"]["secrets"]["credentials"]["api_key"],
        )


@unittest.skipIf(
    shutil.which("ansible-vault") is None, "ansible-vault is not installed"
)
class TestAgainstRealAnsibleVault(unittest.TestCase):
    """The mocked snippet shape is an assumption until ansible-vault confirms it."""

    def test_a_real_vault_value_is_written_and_reparsed(self):
        yaml_rt = _yaml()
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            roles_dir = tmpdir / "roles"
            _write_role_users(roles_dir, "web-app-a", "biber: {}\n")

            host_vars_file = tmpdir / "host.yml"
            vault_pw_file = tmpdir / ".password"
            vault_pw_file.write_text("s3cr3t-vault-password\n", encoding="utf-8")

            count = generate_user_passwords(
                roles_dir=roles_dir,
                application_ids=["web-app-a"],
                host_vars_file=host_vars_file,
                vault_password_file=vault_pw_file,
            )

            written = read_text(host_vars_file)
            with host_vars_file.open("r", encoding="utf-8") as handle:
                doc = yaml_rt.load(handle)

            second = generate_user_passwords(
                roles_dir=roles_dir,
                application_ids=["web-app-a"],
                host_vars_file=host_vars_file,
                vault_password_file=vault_pw_file,
            )

        self.assertEqual(1, count)
        self.assertEqual(0, second)
        self.assertIn("$ANSIBLE_VAULT;1.1;AES256", written)
        self.assertEqual(
            "!vault", getattr(doc["users"]["biber"]["password"], "tag", None)
        )


class TestDeclaredPasswordPolicy(unittest.TestCase):
    def test_a_role_declares_the_algorithm_its_application_accepts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir,
                "web-app-a",
                "bot:\n  password:\n    algorithm: strong_password\n"
                "    validation: '[^A-Za-z0-9]'\n",
            )

            self.assertEqual(
                {
                    "bot": {
                        "algorithm": "strong_password",
                        "validation": "[^A-Za-z0-9]",
                    }
                },
                required_user_policies(roles_dir, ["web-app-a"]),
            )

    def test_two_roles_disagreeing_on_one_account_abort(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir,
                "web-app-a",
                "bot:\n  password:\n    algorithm: strong_password\n",
            )
            _write_role_users(
                roles_dir,
                "web-app-b",
                "bot:\n  password:\n    algorithm: alphanumeric\n",
            )

            with self.assertRaises(SystemExit):
                required_user_policies(roles_dir, ["web-app-a", "web-app-b"])

    def test_a_role_that_asks_for_nothing_leaves_the_declared_policy_alone(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(
                roles_dir,
                "web-app-a",
                "bot:\n  password:\n    algorithm: strong_password\n",
            )
            _write_role_users(roles_dir, "web-app-b", "bot: {}\n")

            self.assertEqual(
                "strong_password",
                required_user_policies(roles_dir, ["web-app-a", "web-app-b"])["bot"][
                    "algorithm"
                ],
            )

    def test_a_role_that_asks_for_nothing_first_does_not_conflict(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            roles_dir = Path(tmpdir)
            _write_role_users(roles_dir, "web-app-a", "bot: {}\n")
            _write_role_users(
                roles_dir,
                "web-app-b",
                "bot:\n  password:\n    algorithm: strong_password\n",
            )

            self.assertEqual(
                "strong_password",
                required_user_policies(roles_dir, ["web-app-a", "web-app-b"])["bot"][
                    "algorithm"
                ],
            )

    def test_the_generated_value_satisfies_the_declared_regex(self):
        password = generate_declared_user_password(
            "bot", "strong_password", "[^A-Za-z0-9]"
        )
        self.assertRegex(password, "[^A-Za-z0-9]")

    def test_an_unsatisfiable_pair_aborts_instead_of_looping(self):
        with self.assertRaises(SystemExit):
            generate_declared_user_password("bot", "alphanumeric", "[^A-Za-z0-9]")

    def test_no_declaration_keeps_the_shell_safe_default(self):
        password = generate_declared_user_password("bot", None, None)
        self.assertRegex(password, r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
        self.assertRegex(password, r"[-_.]")


def _role_plugin(role: str, name: str):
    path = ROLES_DIR / role / "lookup_plugins" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_users_generator_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestRepositoryCatalogue(unittest.TestCase):
    """The roles of the local Stalwart stack whose bots re-rendered per deploy."""

    STALWART_STACK: ClassVar[list[str]] = [
        "svc-bkp-secrets-2-local",
        "svc-bkp-volume-2-local",
        "svc-net-tor-smtp",
        "web-app-stalwart",
    ]

    def test_every_user_a_provider_creates_on_the_fallback_is_pinned(self):
        stalwart = _role_plugin("web-app-stalwart", "stalwart_users")
        mailu = _role_plugin("web-app-mailu", "mailu_users")
        catalogue = get_user_defaults(roles_dir=ROLES_DIR)
        directory = non_reserved_users(catalogue)
        required = required_user_policies(ROLES_DIR, self.STALWART_STACK)

        for username, user in catalogue.items():
            created = (
                stalwart.provisioned_by_stalwart(user)
                or mailu.provisioned_by_mailu(user)
                or username in directory
            )
            rerendered = user["password"] == FALLBACK_USER_PASSWORD or (
                "strong_password" in str(user["password"])
            )
            if created and rerendered:
                with self.subTest(username=username):
                    self.assertIn(username, required)

    def test_the_bots_stalwart_provisions_are_pinned(self):
        required = required_user_policies(ROLES_DIR, self.STALWART_STACK)

        for username in (
            "blackhole",
            "bounce",
            "contact",
            "helpdesk",
            "newsletter",
            "no-reply",
        ):
            with self.subTest(username=username):
                self.assertIn(username, required)


if __name__ == "__main__":
    unittest.main()
