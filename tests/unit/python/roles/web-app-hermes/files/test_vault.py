from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "hermes_vault_fakes", Path(__file__).with_name("_vault_fakes.py")
)
FAKES = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(FAKES)
VAULT = FAKES.VAULT


class TestCommandLine(FAKES.VaultCase, unittest.TestCase):
    def test_init_creates_the_database_once(self) -> None:
        self.assertEqual((0, "created\n"), self.main("init")[:2])
        self.assertEqual((0, "exists\n"), self.main("init")[:2])

    def test_a_missing_bootstrap_value_exits_without_printing_values(self) -> None:
        self.write_bootstrap(FAKES.APP_PASSWORD, "")
        code, out, err = self.main("init")
        self.assertEqual(1, code)
        self.assertIn("vault_master_password", err)
        self.assertNotIn(FAKES.APP_PASSWORD, out + err)
        self.assertIsNone(self.store.body)

    def test_import_file_attaches_it_to_a_new_entry(self) -> None:
        self.main("init")
        source = self.tmp / "key"
        source.write_text("key-placeholder")
        self.assertEqual(
            0, self.main("import-file", "Hermes/terminal", "id_ed25519", str(source))[0]
        )
        self.assertEqual(
            {"id_ed25519": "key-placeholder"},
            self.stored()["Hermes/terminal"]["attachments"],
        )

    def test_import_file_of_an_unchanged_file_leaves_the_database_untouched(
        self,
    ) -> None:
        self.main("init")
        source = self.tmp / "key"
        source.write_text("key-placeholder")
        argv = ("import-file", "Hermes/terminal", "id_ed25519", str(source))
        self.assertEqual((0, "stored\n"), self.main(*argv)[:2])
        before, puts = self.store.body, self.store.puts
        self.assertEqual((0, "unchanged\n"), self.main(*argv)[:2])
        self.assertEqual((before, puts), (self.store.body, self.store.puts))

    def test_import_file_of_a_changed_file_uploads_it(self) -> None:
        self.main("init")
        source = self.tmp / "key"
        source.write_text("key-placeholder")
        argv = ("import-file", "Hermes/terminal", "id_ed25519", str(source))
        self.main(*argv)
        source.write_text("rotated-key-placeholder")
        self.assertEqual((0, "stored\n"), self.main(*argv)[:2])
        self.assertEqual(
            {"id_ed25519": "rotated-key-placeholder"},
            self.stored()["Hermes/terminal"]["attachments"],
        )

    def test_env_prints_the_configured_exports_only(self) -> None:
        self.main("init")
        self.vault().add("Matrix")
        password = self.stored()["Matrix"]["Password"]
        self.assertEqual(
            (0, f"MATRIX_ACCESS_TOKEN={password}\n"),
            self.main("env", exports={"MATRIX_ACCESS_TOKEN": "Matrix"})[:2],
        )
        self.assertEqual((0, ""), self.main("env")[:2])


class TestTool(FAKES.VaultCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.vault().init()

    def call(self, **args: object) -> dict:
        return json.loads(VAULT.handle(args, self.vault))

    def test_register_offers_one_tool_and_gates_it_before_dispatch(self) -> None:
        calls = []
        hooks = []

        class Context:
            def register_tool(self, **kwargs: object) -> None:
                calls.append(kwargs)

            def register_hook(self, name: str, callback: object) -> None:
                hooks.append((name, callback))

        VAULT.register(Context())
        self.assertEqual([VAULT.TOOL_NAME], [call["name"] for call in calls])
        self.assertIs(VAULT.handle, calls[0]["handler"])
        self.assertEqual([("pre_tool_call", VAULT.approval_gate)], hooks)

    def test_a_delete_asks_the_operator_and_nothing_else_does(self) -> None:
        directive = VAULT.approval_gate(
            VAULT.TOOL_NAME, {"action": "delete", "entry": "Mail/agent"}
        )
        self.assertEqual("approve", directive["action"])
        self.assertIn("Mail/agent", directive["rule_key"])
        self.assertIsNone(VAULT.approval_gate(VAULT.TOOL_NAME, {"action": "show"}))
        self.assertIsNone(VAULT.approval_gate("terminal", {"action": "delete"}))

    def test_the_tool_adds_shows_and_never_returns_a_password(self) -> None:
        self.assertEqual(
            "stored",
            self.call(action="add", entry="Mail/agent", username="agent")["result"],
        )
        answer = self.call(action="show", entry="Mail/agent")
        self.assertNotIn("Password", answer["fields"])
        self.assertNotIn(self.stored()["Mail/agent"]["Password"], json.dumps(answer))

    def test_the_tool_lists_and_edits(self) -> None:
        self.call(action="add", entry="Mail/agent")
        self.assertEqual(["Mail/agent"], self.call(action="list")["entries"])
        self.assertEqual(
            "stored",
            self.call(action="edit", entry="Mail/agent", username="renamed")["result"],
        )
        self.assertEqual("renamed", self.stored()["Mail/agent"]["UserName"])

    def test_import_env_stores_the_variable_and_answers_without_its_value(
        self,
    ) -> None:
        token = "token-placeholder-value"
        answer = json.loads(
            VAULT.handle(
                {
                    "action": "import_env",
                    "entry": "GitHub/token",
                    "variable": "GITHUB_TOKEN",
                },
                lambda: self.vault(importable=["GITHUB_TOKEN"]),
                {"GITHUB_TOKEN": token},
            )
        )
        self.assertEqual(
            {"entry": "GitHub/token", "variable": "GITHUB_TOKEN", "result": "stored"},
            answer,
        )
        self.assertEqual(token, self.stored()["GitHub/token"]["Password"])
        self.assertNotIn(token, json.dumps(answer))

    def test_import_env_refuses_a_name_off_the_allowlist_and_an_empty_value(
        self,
    ) -> None:
        for variable, env in (
            ("AWS_SECRET", {"AWS_SECRET": "x"}),
            ("GITHUB_TOKEN", {}),
        ):
            with self.subTest(variable=variable):
                answer = json.loads(
                    VAULT.handle(
                        {"action": "import_env", "entry": "Aws", "variable": variable},
                        lambda: self.vault(importable=["GITHUB_TOKEN"]),
                        env,
                    )
                )
                self.assertIn("error", answer)
                self.assertNotIn("Aws", self.stored())

    def test_import_env_needs_no_approval_like_add_and_edit(self) -> None:
        self.assertIsNone(
            VAULT.approval_gate(
                VAULT.TOOL_NAME, {"action": "import_env", "entry": "GitHub/token"}
            )
        )

    def test_a_delete_the_gate_let_through_removes_the_entry(self) -> None:
        self.call(action="add", entry="Mail/agent")
        self.assertEqual(
            "deleted",
            self.call(action="delete", entry="Mail/agent")["result"],
        )
        self.assertEqual([], self.call(action="list")["entries"])

    def test_the_tool_reports_an_unknown_action_or_missing_entry_as_an_error(
        self,
    ) -> None:
        self.assertIn("error", self.call(action="pay"))
        self.assertIn("error", self.call(action="show"))

    def test_an_out_of_range_or_non_integer_length_is_an_error_and_stores_nothing(
        self,
    ) -> None:
        for length in (15, 129, 0, "32", 32.0, True, [32], {"value": 32}):
            with self.subTest(length=length):
                answer = self.call(action="add", entry="Mail/agent", length=length)
                self.assertIn("error", answer)
                self.assertNotIn("Mail/agent", self.stored())

    def test_a_length_at_the_bounds_sets_the_generated_password_length(self) -> None:
        store = VAULT.store
        for length in (store.PASSWORD_LENGTH_MIN, store.PASSWORD_LENGTH_MAX):
            with self.subTest(length=length):
                entry = f"Mail/agent-{length}"
                self.assertEqual(
                    "stored",
                    self.call(action="add", entry=entry, length=length)["result"],
                )
                password = self.stored()[entry]["Password"]
                self.assertEqual(
                    ("g" * length, False),
                    (password[:length], password[length:].startswith("g")),
                )


if __name__ == "__main__":
    unittest.main()
