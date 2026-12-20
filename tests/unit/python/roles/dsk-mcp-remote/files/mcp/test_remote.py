import importlib.util
import json
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

PYTHON_DIR = PROJECT_ROOT / "roles" / "dsk-mcp-remote" / "files" / "python" / "mcp"
CODEX_MODE = (
    PROJECT_ROOT / "roles" / "dsk-gnt-codex" / "files" / "python" / "codex_mode.py"
)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


renderer = _load("mcp_remote", PYTHON_DIR / "remote.py")
codex_mode = _load("codex_mode", CODEX_MODE)

BEARER = "fixture-only-bearer-0123456789"
SERVER = {
    "name": "mirofish",
    "url": "https://mirofish.example.org/mcp",
    "bearer": BEARER,
}
ENV_NAME = "INFINITO_MCP_MIROFISH_BEARER"  # nocheck: test-fixture
CALL_COMMAND = "/usr/local/bin/infinito-mcp-call"
ALL_TARGETS = {"claude": True, "codex": True, "cursor": True, "pi": True}


def _done(returncode=0, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


def _codex_json(server, env_name):
    return json.dumps(
        {
            "name": server["name"],
            "enabled": True,
            "transport": {
                "type": "streamable_http",
                "url": server["url"],
                "bearer_token_env_var": env_name,
                "http_headers": None,
                "env_http_headers": None,
            },
        }
    )


class FakeAgents:
    """Stand-in for the claude and codex CLIs.

    Args:
        claude: names Claude reports as registered.
        codex: mapping of name to the JSON ``codex mcp get --json`` prints.
        failing: first argv word and subcommand pair that exits non-zero.
    """

    def __init__(self, claude=(), codex=None, failing=None):
        self.claude = set(claude)
        self.codex = dict(codex or {})
        self.failing = failing
        self.calls = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        if self.failing == (argv[0], argv[2]):
            return _done(1)
        if argv[:3] == ["claude", "mcp", "get"]:
            return _done(0 if argv[3] in self.claude else 1)
        if argv[:3] == ["codex", "mcp", "get"]:
            if argv[3] in self.codex:
                return _done(0, self.codex[argv[3]])
            return _done(1)
        return _done(0)

    def writes(self):
        return [call for call in self.calls if call[2] in ("add", "remove")]


class RenderTargetsTests(unittest.TestCase):
    def test_claude_registers_the_url_with_a_bearer_header_at_user_scope(self):
        self.assertEqual(
            renderer.claude_add(SERVER),
            [
                "claude",
                "mcp",
                "add",
                "--transport",
                "http",
                "--scope",
                "user",
                "mirofish",
                "https://mirofish.example.org/mcp",
                "--header",
                f"Authorization: Bearer {BEARER}",
            ],
        )

    def test_codex_registers_the_url_with_the_bearer_variable_name(self):
        self.assertEqual(
            renderer.codex_add(SERVER),
            [
                "codex",
                "mcp",
                "add",
                "mirofish",
                "--url",
                "https://mirofish.example.org/mcp",
                "--bearer-token-env-var",
                ENV_NAME,
            ],
        )

    def test_codex_never_receives_the_bearer_inline(self):
        self.assertNotIn(BEARER, " ".join(renderer.codex_add(SERVER)))

    def test_codex_bearer_lands_in_its_env_file(self):
        self.assertEqual(
            renderer.dotenv_content("", [SERVER], []), f"{ENV_NAME}={BEARER}\n"
        )

    def test_cursor_carries_url_and_authorization_header(self):
        document = renderer.cursor_document({}, [SERVER], [])
        self.assertEqual(
            document["mcpServers"]["mirofish"],
            {
                "url": "https://mirofish.example.org/mcp",
                "headers": {"Authorization": f"Bearer {BEARER}"},
            },
        )

    def test_pi_skill_runs_the_helper_against_the_credential_file(self):
        home = Path("/home/alice")
        skill = renderer.skill_document(home, SERVER, CALL_COMMAND)
        credential = "/home/alice/.config/infinito/mcp-remote/mirofish.json"
        self.assertIn(f"{CALL_COMMAND} {credential} list", skill)
        self.assertIn(f"{CALL_COMMAND} {credential} call <tool>", skill)

    def test_pi_skill_frontmatter_names_the_skill_and_describes_it(self):
        skill = renderer.skill_document(Path("/home/alice"), SERVER, CALL_COMMAND)
        frontmatter = load_yaml_str(skill.split("---\n")[1])
        self.assertEqual(frontmatter["name"], "mcp-mirofish")
        self.assertIn("https://mirofish.example.org/mcp", frontmatter["description"])

    def test_pi_skill_does_not_carry_the_bearer(self):
        skill = renderer.skill_document(Path("/home/alice"), SERVER, CALL_COMMAND)
        self.assertNotIn(BEARER, skill)


class MergeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)

    def _cursor(self):
        return json.loads(
            (self.home / ".cursor/mcp.json").read_text()  # nocheck: cache-read
        )

    def test_cursor_keeps_foreign_servers_and_keys(self):
        path = self.home / ".cursor/mcp.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps({"theme": "dark", "mcpServers": {"github": {"url": "u"}}})
        )
        renderer.apply_cursor(self.home, [SERVER], [])
        document = self._cursor()
        self.assertEqual(document["theme"], "dark")
        self.assertEqual(document["mcpServers"]["github"], {"url": "u"})
        self.assertIn("mirofish", document["mcpServers"])

    def test_cursor_file_is_private(self):
        renderer.apply_cursor(self.home, [SERVER], [])
        mode = (self.home / ".cursor/mcp.json").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_cursor_drops_only_the_stale_owned_server(self):
        path = self.home / ".cursor/mcp.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps({"mcpServers": {"github": {"url": "u"}, "old": {"url": "o"}}})
        )
        renderer.apply_cursor(self.home, [], ["old"])
        self.assertEqual(self._cursor()["mcpServers"], {"github": {"url": "u"}})

    def test_cursor_without_servers_leaves_a_missing_file_missing(self):
        self.assertFalse(renderer.apply_cursor(self.home, [], []))
        self.assertFalse((self.home / ".cursor/mcp.json").exists())

    def test_codex_env_keeps_foreign_variables_and_drops_stale_ones(self):
        text = "OPENAI_ORG=example\nINFINITO_MCP_OLD_BEARER=gone\n"
        self.assertEqual(
            renderer.dotenv_content(text, [SERVER], ["old"]),
            f"OPENAI_ORG=example\n{ENV_NAME}={BEARER}\n",
        )

    def test_codex_env_replaces_a_rotated_bearer(self):
        text = f"export {ENV_NAME}=rotated-away\n"
        self.assertEqual(
            renderer.dotenv_content(text, [SERVER], []), f"{ENV_NAME}={BEARER}\n"
        )

    def test_pi_credential_and_skill_are_private(self):
        renderer.apply_pi(self.home, [SERVER], [], CALL_COMMAND)
        credential = self.home / ".config/infinito/mcp-remote/mirofish.json"
        skill = self.home / ".pi/agent/skills/mcp-mirofish/SKILL.md"
        self.assertEqual(credential.stat().st_mode & 0o777, 0o600)
        self.assertEqual(skill.stat().st_mode & 0o777, 0o600)
        self.assertEqual(skill.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(
            json.loads(credential.read_text()),  # nocheck: cache-read
            {"url": SERVER["url"], "bearer": BEARER},
        )

    def test_pi_removes_the_skill_of_a_stale_server(self):
        renderer.apply_pi(self.home, [SERVER], [], CALL_COMMAND)
        renderer.apply_pi(self.home, [], ["mirofish"], CALL_COMMAND)
        self.assertFalse((self.home / ".pi/agent/skills/mcp-mirofish").exists())
        self.assertFalse(
            (self.home / ".config/infinito/mcp-remote/mirofish.json").exists()
        )


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)

    def _payload(self, servers, targets=ALL_TARGETS):
        return {"servers": servers, "targets": targets, "call_command": CALL_COMMAND}

    def test_one_entry_reaches_every_agent(self):
        agents = FakeAgents()
        self.assertTrue(renderer.configure(self.home, self._payload([SERVER]), agents))
        self.assertEqual(
            agents.writes(), [renderer.claude_add(SERVER), renderer.codex_add(SERVER)]
        )
        for relative in (
            ".codex/.env",
            ".cursor/mcp.json",
            ".pi/agent/skills/mcp-mirofish/SKILL.md",
            ".config/infinito/mcp-remote/mirofish.json",
        ):
            self.assertTrue((self.home / relative).exists(), relative)

    def test_second_run_changes_nothing(self):
        renderer.configure(self.home, self._payload([SERVER]), FakeAgents())
        agents = FakeAgents(
            claude=["mirofish"], codex={"mirofish": _codex_json(SERVER, ENV_NAME)}
        )
        self.assertFalse(renderer.configure(self.home, self._payload([SERVER]), agents))
        self.assertEqual(agents.writes(), [])

    def test_rotated_bearer_reregisters_claude(self):
        renderer.configure(self.home, self._payload([SERVER]), FakeAgents())
        rotated = dict(SERVER, bearer="rotated-fixture-bearer")
        agents = FakeAgents(
            claude=["mirofish"], codex={"mirofish": _codex_json(SERVER, ENV_NAME)}
        )
        renderer.configure(self.home, self._payload([rotated]), agents)
        self.assertEqual(
            agents.writes(),
            [renderer.claude_remove("mirofish"), renderer.claude_add(rotated)],
        )

    def test_moved_url_reregisters_codex(self):
        moved = dict(SERVER, url="https://moved.example.org/mcp")
        agents = FakeAgents(codex={"mirofish": _codex_json(SERVER, ENV_NAME)})
        targets = dict(ALL_TARGETS, claude=False, cursor=False, pi=False)
        renderer.configure(self.home, self._payload([moved], targets), agents)
        self.assertEqual(
            agents.writes(),
            [renderer.codex_remove("mirofish"), renderer.codex_add(moved)],
        )

    def test_dropped_server_leaves_every_agent(self):
        renderer.configure(self.home, self._payload([SERVER]), FakeAgents())
        agents = FakeAgents(
            claude=["mirofish"], codex={"mirofish": _codex_json(SERVER, ENV_NAME)}
        )
        renderer.configure(self.home, self._payload([]), agents)
        self.assertEqual(
            agents.writes(),
            [renderer.claude_remove("mirofish"), renderer.codex_remove("mirofish")],
        )
        self.assertEqual(self._read(".cursor/mcp.json"), '{\n  "mcpServers": {}\n}\n')
        self.assertEqual(self._read(".codex/.env"), "")

    def test_server_added_by_hand_is_never_removed(self):
        agents = FakeAgents(claude=["github"], codex={"github": "{}"})
        renderer.configure(self.home, self._payload([]), agents)
        self.assertEqual(agents.writes(), [])

    def test_agents_the_host_lacks_stay_untouched(self):
        targets = dict.fromkeys(ALL_TARGETS, False)
        agents = FakeAgents()
        renderer.configure(self.home, self._payload([SERVER], targets), agents)
        self.assertEqual(agents.calls, [])
        self.assertFalse((self.home / ".cursor").exists())
        self.assertFalse((self.home / ".pi").exists())

    def test_string_target_flags_are_refused_before_any_write(self):
        targets = dict(ALL_TARGETS, cursor="False")
        with self.assertRaises(ValueError):
            renderer.configure(
                self.home, self._payload([SERVER], targets), FakeAgents()
            )
        self.assertFalse((self.home / ".config").exists())

    def test_failed_registration_names_the_server_but_not_the_bearer(self):
        agents = FakeAgents(failing=("claude", "add"))
        with self.assertRaises(RuntimeError) as raised:
            renderer.configure(self.home, self._payload([SERVER]), agents)
        self.assertIn("mirofish", str(raised.exception))
        self.assertNotIn(BEARER, str(raised.exception))

    def _read(self, relative):
        return (self.home / relative).read_text()  # nocheck: cache-read


class ValidationTests(unittest.TestCase):
    def _rejects(self, **override):
        with self.assertRaises(ValueError) as raised:
            renderer.validate([dict(SERVER, **override)])
        return str(raised.exception)

    def test_name_must_be_a_pi_skill_name(self):
        for name in ("MiroFish", "miro_fish", "miro--fish", "-mirofish", "a" * 61):
            with self.subTest(name=name):
                self._rejects(name=name)

    def test_url_must_be_http_without_credentials(self):
        for url in ("ftp://example.org/mcp", "https://user:pw@example.org/mcp", "/mcp"):
            with self.subTest(url=url):
                self._rejects(url=url)

    def test_bearer_must_be_a_token_and_is_not_echoed(self):
        message = self._rejects(bearer="not a token")
        self.assertNotIn("not a token", message)

    def test_duplicate_names_are_rejected(self):
        with self.assertRaises(ValueError):
            renderer.validate([SERVER, SERVER])

    def test_bearer_variable_follows_the_name(self):
        expected = "INFINITO_MCP_MIROFISH_LAB_BEARER"  # nocheck: test-fixture
        self.assertEqual(renderer.env_name("mirofish-lab"), expected)


class CodexModeSwitchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.payload = {
            "gateway_url": "http://127.0.0.1:18081/v1",
            "gateway_key": "fixture-only-key",
            "model": "lmstudio/qwen3-coder",
            "initial_mode": "gateway",
            "reasoning_effort": "medium",
            "subscription_model": "",
            "context_tokens": 0,
            "auto_compact_tokens": 0,
            "editor_data_dir": "",
            "helper_path": str(CODEX_MODE),
            "credential_timeout_ms": 5000,
        }
        folder = self.home / ".codex"
        folder.mkdir()
        (folder / "config.toml").write_text(
            "[mcp_servers.mirofish]\n"
            f'url = "{SERVER["url"]}"\n'
            f'bearer_token_env_var = "{ENV_NAME}"\n'
            "[mcp_servers.github]\n"
            'command = "github-mcp"\n'
        )
        self.servers = self._servers()

    def _text(self):
        return (self.home / ".codex/config.toml").read_text()  # nocheck: cache-read

    def _servers(self):
        return tomllib.loads(self._text())["mcp_servers"]

    def test_gateway_and_abo_keep_the_mcp_servers(self):
        for mode in ("gateway", "abo", "gateway"):
            with self.subTest(mode=mode):
                codex_mode.configure(self.home, self.payload, mode)
                self.assertEqual(self._servers(), self.servers)

    def test_mode_switch_keeps_the_bearer_out_of_the_toml(self):
        codex_mode.configure(self.home, self.payload, "abo")
        self.assertNotIn(BEARER, self._text())
        self.assertEqual(self._servers()["mirofish"]["bearer_token_env_var"], ENV_NAME)


if __name__ == "__main__":
    unittest.main()
