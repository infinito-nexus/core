from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-hermes"


def _module(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SETTINGS = _module("hermes_settings", ROLE / "filter_plugins/hermes_settings.py")
_rendered = _module(
    "hermes_config_render", Path(__file__).with_name("test_managed_dashboard.py")
)._rendered

API = "https://incus.example:8443"
LXC_GUEST = {"virtualization_role": "guest", "virtualization_type": "lxc"}
KVM_GUEST = {"virtualization_role": "guest", "virtualization_type": "kvm"}
BARE_HOST = {"virtualization_role": "host", "virtualization_type": "kvm"}
DOCKER_GUEST = {"virtualization_role": "guest", "virtualization_type": "docker"}
VAULT_OFF = {"enabled": False, "url": ""}
MATRIX_OFF = {"enabled": False, "homeserver": "", "user": "", "entry": "Matrix"}
TELEGRAM_OFF = {"enabled": False, "token": "", "allowed_users": []}
SSH = {
    "host": "host.docker.internal",
    "port": "22",
    "user": "hermes",
    "key": "/run/secrets/key",
    "cwd": "/srv/local",
    "env": ["GITHUB_TOKEN"],
}
USER = "hermes"
LOG_DIR = "/var/log/sudo-io"
SERVER_CERTIFICATE = "/etc/infinito/incus-snapshot/server.crt"


def _refusals(
    mode: str,
    facts: dict,
    api: str = API,
    vault: dict = VAULT_OFF,
    matrix: dict = MATRIX_OFF,
    server_certificate: str = SERVER_CERTIFICATE,
    required: bool = True,
    telegram: dict = TELEGRAM_OFF,
) -> list:
    return SETTINGS.hermes_refusals(
        {
            "mode": mode,
            "snapshot_required": required,
            "snapshot_api": api,
            "snapshot_server_certificate": server_certificate,
        },
        facts,
        vault,
        matrix,
        telegram,
    )


def _environment() -> Environment:
    return Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )


def _task(file: str, name_start: str) -> dict:
    return next(
        task
        for task in load_yaml_any(str(ROLE / file))
        if str(task["name"]).startswith(name_start)
    )


def _when(task: dict, **variables: object) -> bool:
    conditions = task["when"] if isinstance(task["when"], list) else [task["when"]]
    environment = _environment()
    environment.filters["bool"] = bool
    return all(
        environment.compile_expression(condition)(**variables)
        for condition in conditions
    )


class TestTerminalGuard(unittest.TestCase):
    def test_root_is_admitted_on_an_incus_container_and_vm(self) -> None:
        for facts in (LXC_GUEST, KVM_GUEST):
            with self.subTest(facts=facts):
                self.assertEqual([], _refusals("root", facts))

    def test_root_on_a_bare_host_is_refused_naming_the_mode_and_type(self) -> None:
        for facts in (BARE_HOST, DOCKER_GUEST, {}):
            with self.subTest(facts=facts):
                [refusal] = _refusals("root", facts)
                self.assertIn("'root'", refusal)
                self.assertIn(
                    f"type '{facts.get('virtualization_type', 'none')}'", refusal
                )

    def test_root_without_the_snapshot_api_is_refused(self) -> None:
        self.assertEqual(1, len(_refusals("root", LXC_GUEST, api="")))

    def test_user_without_the_snapshot_api_is_refused(self) -> None:
        self.assertEqual(1, len(_refusals("user", LXC_GUEST, api="")))

    def test_snapshots_not_required_admit_user_and_root_without_the_api(
        self,
    ) -> None:
        for mode in ("user", "root"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    [],
                    _refusals(
                        mode, LXC_GUEST, api="", server_certificate="", required=False
                    ),
                )

    def test_root_on_a_bare_host_is_refused_even_without_required_snapshots(
        self,
    ) -> None:
        self.assertEqual(1, len(_refusals("root", BARE_HOST, api="", required=False)))

    def test_a_set_api_still_needs_the_certificate_when_not_required(self) -> None:
        self.assertEqual(
            1,
            len(_refusals("root", LXC_GUEST, server_certificate="", required=False)),
        )

    def test_user_with_the_snapshot_api_passes_on_any_host(self) -> None:
        self.assertEqual([], _refusals("user", BARE_HOST))

    def test_a_snapshot_api_without_a_server_certificate_is_refused(self) -> None:
        for mode in ("user", "root"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    1, len(_refusals(mode, LXC_GUEST, server_certificate=""))
                )

    def test_sandbox_passes_on_any_host_without_the_snapshot_settings(self) -> None:
        self.assertEqual(
            [], _refusals("sandbox", BARE_HOST, api="", server_certificate="")
        )

    def test_an_unknown_mode_is_refused(self) -> None:
        self.assertEqual(1, len(_refusals("admin", LXC_GUEST)))


VAULT_CREDENTIALS = {
    "vault_nextcloud_app_password": "app-password-placeholder",
    "vault_master_password": "master-password-placeholder",
}
VAULT_ON = {
    "enabled": True,
    "url": "https://cloud.example",
    "credentials": VAULT_CREDENTIALS,
}
MATRIX_ON = {
    "enabled": True,
    "homeserver": "https://matrix.example",
    "user": "@agent:example",
    "entry": "Matrix",
}
MATRIX_TOKEN = "matrix-token-placeholder"
ACCOUNT_PASSWORD = "account-password-placeholder"


class TestVaultAndMatrixSettings(unittest.TestCase):
    def test_complete_settings_pass(self) -> None:
        self.assertEqual([], _refusals("sandbox", {}, vault=VAULT_ON, matrix=MATRIX_ON))

    def test_a_vault_without_a_url_is_refused(self) -> None:
        self.assertEqual(
            1, len(_refusals("sandbox", {}, vault={**VAULT_ON, "url": ""}))
        )

    def test_a_vault_url_without_https_is_refused(self) -> None:
        for url in ("http://cloud.example", "cloud.example", "ftp://cloud.example"):
            with self.subTest(url=url):
                [refusal] = _refusals("sandbox", {}, vault={**VAULT_ON, "url": url})
                self.assertIn("https://", refusal)

    def test_a_vault_without_a_bootstrap_secret_is_refused_naming_only_its_key(
        self,
    ) -> None:
        for key in VAULT_CREDENTIALS:
            with self.subTest(key=key):
                credentials = {**VAULT_CREDENTIALS, key: ""}
                [refusal] = _refusals(
                    "sandbox", {}, vault={**VAULT_ON, "credentials": credentials}
                )
                self.assertIn(key, refusal)
                for value in VAULT_CREDENTIALS.values():
                    self.assertNotIn(value, refusal)

    def test_a_disabled_vault_needs_neither_url_nor_bootstrap_secrets(self) -> None:
        self.assertEqual([], _refusals("sandbox", {}, vault=VAULT_OFF))

    def test_matrix_without_the_vault_is_refused(self) -> None:
        self.assertEqual(1, len(_refusals("sandbox", {}, matrix=MATRIX_ON)))

    def test_matrix_without_homeserver_or_user_is_refused(self) -> None:
        for key in ("homeserver", "user"):
            with self.subTest(key=key):
                self.assertEqual(
                    1,
                    len(
                        _refusals(
                            "sandbox", {}, vault=VAULT_ON, matrix={**MATRIX_ON, key: ""}
                        )
                    ),
                )

    def test_matrix_with_an_inventory_token_needs_no_vault(self) -> None:
        self.assertEqual(
            [], _refusals("sandbox", {}, matrix={**MATRIX_ON, "token": MATRIX_TOKEN})
        )

    def test_matrix_with_the_account_password_needs_no_vault(self) -> None:
        self.assertEqual(
            [],
            _refusals(
                "sandbox", {}, matrix={**MATRIX_ON, "password": ACCOUNT_PASSWORD}
            ),
        )

    def test_matrix_with_an_inventory_token_still_needs_homeserver_and_user(
        self,
    ) -> None:
        for key in ("homeserver", "user"):
            with self.subTest(key=key):
                matrix = {**MATRIX_ON, "token": MATRIX_TOKEN, key: ""}
                self.assertEqual(1, len(_refusals("sandbox", {}, matrix=matrix)))


BOT_TOKEN = "bot-token-placeholder"
TELEGRAM_USERS = [100000001, 100000002]
TELEGRAM_ON = {"enabled": True, "token": BOT_TOKEN, "allowed_users": TELEGRAM_USERS}


class TestTelegramSettings(unittest.TestCase):
    def test_a_complete_telegram_gateway_passes(self) -> None:
        self.assertEqual([], _refusals("sandbox", {}, telegram=TELEGRAM_ON))

    def test_telegram_without_the_bot_token_or_allowed_users_is_refused(
        self,
    ) -> None:
        for key, empty in (("token", ""), ("allowed_users", [])):
            with self.subTest(key=key):
                [refusal] = _refusals(
                    "sandbox", {}, telegram={**TELEGRAM_ON, key: empty}
                )
                self.assertNotIn(BOT_TOKEN, refusal)

    def test_a_disabled_telegram_gateway_needs_neither(self) -> None:
        self.assertEqual([], _refusals("sandbox", {}, telegram=TELEGRAM_OFF))


MATRIX_USERS = ["@operator:example", "@roommate:example"]


def _chat_env(matrix: dict = MATRIX_OFF, telegram: dict = TELEGRAM_OFF) -> dict:
    return SETTINGS.hermes_chat_env(matrix, telegram)


class TestChatEnvironment(unittest.TestCase):
    def test_both_gateways_off_render_nothing(self) -> None:
        self.assertEqual({}, _chat_env())

    def test_telegram_receives_its_bot_token_and_every_allowed_user(self) -> None:
        env = _chat_env(telegram=TELEGRAM_ON)
        self.assertEqual(BOT_TOKEN, env["TELEGRAM_BOT_TOKEN"])
        self.assertEqual(
            TELEGRAM_USERS,
            [int(user) for user in env["TELEGRAM_ALLOWED_USERS"].split(",")],
        )

    def test_matrix_receives_the_inventory_token_directly(self) -> None:
        env = _chat_env(
            matrix={**MATRIX_ON, "allowed_users": MATRIX_USERS, "token": MATRIX_TOKEN}
        )
        self.assertEqual(MATRIX_TOKEN, env["MATRIX_ACCESS_TOKEN"])
        self.assertEqual(MATRIX_USERS, env["MATRIX_ALLOWED_USERS"].split(","))

    def test_matrix_without_an_inventory_token_leaves_it_to_the_vault(self) -> None:
        env = _chat_env(
            matrix={**MATRIX_ON, "allowed_users": MATRIX_USERS, "token": ""}
        )
        self.assertNotIn("MATRIX_ACCESS_TOKEN", env)
        self.assertNotIn("MATRIX_PASSWORD", env)
        self.assertEqual(MATRIX_ON["homeserver"], env["MATRIX_HOMESERVER"])

    def test_matrix_signs_in_with_the_account_password_without_a_token(self) -> None:
        env = _chat_env(
            matrix={
                **MATRIX_ON,
                "allowed_users": MATRIX_USERS,
                "token": "",
                "password": ACCOUNT_PASSWORD,
            }
        )
        self.assertEqual(ACCOUNT_PASSWORD, env["MATRIX_PASSWORD"])
        self.assertNotIn("MATRIX_ACCESS_TOKEN", env)

    def test_an_inventory_token_wins_over_the_account_password(self) -> None:
        env = _chat_env(
            matrix={
                **MATRIX_ON,
                "allowed_users": MATRIX_USERS,
                "token": MATRIX_TOKEN,
                "password": ACCOUNT_PASSWORD,
            }
        )
        self.assertEqual(MATRIX_TOKEN, env["MATRIX_ACCESS_TOKEN"])
        self.assertNotIn("MATRIX_PASSWORD", env)


def _vault_exports(enabled: bool, token: str, password: str = "") -> dict:
    expression = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))["HERMES_VAULT_EXPORTS"]
    environment = _environment()
    environment.filters.update({"bool": bool, "combine": lambda a, b: {**a, **b}})
    return environment.compile_expression(
        expression.strip().removeprefix("{{").removesuffix("}}")
    )(
        HERMES_VAULT={"exports": {}},
        HERMES_MATRIX={**MATRIX_ON, "enabled": enabled},
        HERMES_MATRIX_ENABLED=enabled,
        HERMES_MATRIX_ACCESS_TOKEN=token,
        HERMES_ACCOUNT_PASSWORD=password,
    )


class TestMatrixVaultExport(unittest.TestCase):
    def test_the_vault_exports_the_matrix_token_only_without_an_inventory_token(
        self,
    ) -> None:
        self.assertIn("MATRIX_ACCESS_TOKEN", _vault_exports(True, ""))
        self.assertNotIn("MATRIX_ACCESS_TOKEN", _vault_exports(True, MATRIX_TOKEN))
        self.assertNotIn("MATRIX_ACCESS_TOKEN", _vault_exports(False, ""))

    def test_the_vault_exports_no_matrix_token_while_the_account_password_signs_in(
        self,
    ) -> None:
        self.assertNotIn(
            "MATRIX_ACCESS_TOKEN", _vault_exports(True, "", ACCOUNT_PASSWORD)
        )


class TestTerminalRendering(unittest.TestCase):
    def _parsed(self, mode: str) -> dict:
        terminal = SETTINGS.hermes_terminal_config(mode, SSH)
        return (
            _rendered(False, {}, [], agent={"HERMES_TERMINAL_CONFIG": terminal})[
                "parsed"
            ]
            or {}
        )

    def test_sandbox_renders_no_terminal_section(self) -> None:
        self.assertNotIn("terminal", self._parsed("sandbox"))

    def test_user_and_root_switch_the_terminal_to_ssh_into_the_instance(self) -> None:
        for mode in ("user", "root"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    {
                        "backend": "ssh",
                        "ssh_host": SSH["host"],
                        "ssh_port": 22,
                        "ssh_user": USER,
                        "ssh_key": SSH["key"],
                        "cwd": SSH["cwd"],
                        "env_passthrough": ["GITHUB_TOKEN"],
                    },
                    self._parsed(mode)["terminal"],
                )


class TestVaultRendering(unittest.TestCase):
    TOOL = "/opt/data/plugins/sample/__init__.py"

    def test_without_the_vault_no_plugin_or_secret_source_is_rendered(self) -> None:
        parsed = _rendered(False, {}, [])["parsed"] or {}
        self.assertNotIn("plugins", parsed)
        self.assertNotIn("secrets", parsed)

    def test_the_vault_enables_its_plugin_and_exports_through_the_secret_command(
        self,
    ) -> None:
        parsed = _rendered(
            False,
            {},
            [],
            agent={"HERMES_VAULT_ENABLED": True, "HERMES_VAULT_TOOL": self.TOOL},
        )["parsed"]
        self.assertEqual(["sample-plugin"], parsed["plugins"]["enabled"])
        self.assertTrue(parsed["secrets"]["command"]["enabled"])
        self.assertEqual(
            ["python3", self.TOOL, "env"],
            parsed["secrets"]["command"]["command"].split(),
        )


MODES = ("sandbox", "user", "root")


def _include(target: str) -> dict:
    return next(
        task
        for task in load_yaml_any(str(ROLE / "tasks/utils/terminal.yml"))
        if task["ansible.builtin.include_tasks"] == target
    )


class TestTerminalReconcile(unittest.TestCase):
    def _runs(self, target: str, **variables: object) -> dict:
        task = _include(target)
        return {
            mode: _when(
                task,
                HERMES_TERMINAL_MODE=mode,
                HERMES_TERMINAL_ENABLED=mode != "sandbox",
                **variables,
            )
            for mode in MODES
        }

    def test_the_sudoers_file_is_rendered_only_in_root_mode(self) -> None:
        self.assertEqual(
            {"sandbox": False, "user": False, "root": True},
            self._runs("terminal/sudo.yml"),
        )

    def test_the_account_exists_in_user_and_root_and_is_removed_in_sandbox(
        self,
    ) -> None:
        self.assertEqual(
            {"sandbox": False, "user": True, "root": True},
            self._runs("terminal/account.yml"),
        )
        self.assertEqual(
            {"sandbox": True, "user": False, "root": False},
            self._runs("terminal/remove.yml"),
        )

    def test_the_root_rights_are_revoked_outside_root_mode(self) -> None:
        self.assertEqual(
            {"sandbox": True, "user": True, "root": False},
            self._runs("terminal/revoke.yml"),
        )


SUDOERS = "/etc/sudoers.d/hermes"
TMPFILES = "/etc/tmpfiles.d/web-app-hermes-sudo-io.conf"
COMMENT = "Hermes terminal of web-app-hermes"
GRANT_VARIABLES = {
    "HERMES_TERMINAL_SUDOERS": SUDOERS,
    "HERMES_TERMINAL_SUDO_LOG_TMPFILES": TMPFILES,
    "HERMES_TERMINAL": {"sudo_log_dir": LOG_DIR, "sudo_log_retention_days": 30},
}


def _render(text: str, **variables: object) -> str:
    return _environment().from_string(text).render(**variables)


def _granted(module: str) -> dict:
    return next(
        task
        for task in load_yaml_any(str(ROLE / "tasks/utils/terminal/sudo.yml"))
        if module in task
    )


def _unconditional_removals() -> list:
    return [
        _render(task["ansible.builtin.file"]["path"], **GRANT_VARIABLES)
        for task in load_yaml_any(str(ROLE / "tasks/utils/terminal/revoke.yml"))
        if task.get("ansible.builtin.file", {}).get("state") == "absent"
        and "when" not in task
    ]


class TestSudoRetentionAndRevoke(unittest.TestCase):
    def test_the_sudo_log_is_cleaned_after_the_configured_days(self) -> None:
        line = _render(
            _granted("ansible.builtin.copy")["ansible.builtin.copy"]["content"],
            **GRANT_VARIABLES,
        ).split()
        self.assertEqual(("d", LOG_DIR, "30d"), (line[0], line[1], line[-1]))

    def test_leaving_root_removes_the_sudoers_file_whatever_it_holds(self) -> None:
        granted = _render(
            _granted("stack_host_template")["stack_host_template"]["dest"],
            **GRANT_VARIABLES,
        )
        self.assertIn(granted, _unconditional_removals())

    def test_leaving_root_removes_the_retention_rule_the_grant_wrote(self) -> None:
        granted = _render(
            _granted("ansible.builtin.copy")["ansible.builtin.copy"]["dest"],
            **GRANT_VARIABLES,
        )
        self.assertIn(granted, _unconditional_removals())


def _passwd_row(comment: str) -> list:
    return ["x", "1001", "1001", comment, "/home/hermes", "/bin/bash"]


def _account_removal_runs(row: list | None) -> bool:
    removal = _task(
        "tasks/utils/terminal/remove.yml", "🗑️ Remove the terminal account this role"
    )
    return _when(
        removal,
        HERMES_TERMINAL_USER=USER,
        HERMES_TERMINAL_COMMENT=COMMENT,
        ansible_facts={"getent_passwd": {USER: row}},
    )


class TestAccountRemoval(unittest.TestCase):
    def test_the_sandbox_switch_removes_the_account_the_role_created(self) -> None:
        account = _task("tasks/utils/terminal/account.yml", "👤 Create the terminal")
        comment = _render(
            account["ansible.builtin.user"]["comment"], HERMES_TERMINAL_COMMENT=COMMENT
        )
        self.assertTrue(_account_removal_runs(_passwd_row(comment)))

    def test_the_sandbox_switch_keeps_an_account_the_role_did_not_create(
        self,
    ) -> None:
        self.assertFalse(_account_removal_runs(_passwd_row("Someone else")))

    def test_the_sandbox_switch_skips_a_missing_account(self) -> None:
        self.assertFalse(_account_removal_runs(None))


if __name__ == "__main__":
    unittest.main()
