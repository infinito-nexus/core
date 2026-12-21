from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import unittest
from unittest.mock import patch

from . import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/web-app-n8n/files/python/provision/probe.py"

PROVIDER = {
    "id": "web-app-gitea",
    "url": "http://gitea:3000/mcp/sse",
    "tools": ["gitea_list_repos", "gitea_get_issue"],
}
FIXTURE = [
    {
        "id": "web-app-gitea",
        "tool": "gitea_list_repos",
        "args": {"limit": 1},
        "expect": "repos",
    }
]
ENV = {
    "N8N_BASE": "http://n8n:5678",
    "N8N_OWNER_EMAIL": "administrator@example.org",
    "N8N_OWNER_PASSWORD": "x" * 48,
    "N8N_API_KEY_NAME": "infinito:mcp",
    "N8N_MCP_PROBE_WORKFLOW": "infinito:mcp-probe",
    "N8N_MCP_PROVIDERS": json.dumps([PROVIDER]),
    "N8N_MCP_FIXTURE": json.dumps(FIXTURE),
}
SERVED = "mcp_web_app_gitea_gitea_list_repos"


def load_script(overrides=None, drop=()) -> object:
    spec = importlib.util.spec_from_file_location("provision_probe", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    env = {**ENV, **(overrides or {})}
    for name in drop:
        env.pop(name)
    with patch.dict("os.environ", env, clear=True):
        spec.loader.exec_module(module)
    return module


class FakeApi:
    def __init__(self, answer, credentials=None, leftovers=()):
        self.answer = answer
        self.credentials = (
            [{"id": "c1", "name": "infinito:mcp-client:web-app-gitea"}]
            if credentials is None
            else credentials
        )
        self.leftovers = [dict(flow) for flow in leftovers]
        self.created = []
        self.events = []
        self.deleted = []
        self.deleted_keys = []

    def __call__(self, path, method, payload, api_key):
        route = path.split("?")[0]
        if route.startswith("/rest/"):
            return self.rest(route, method)
        if route.startswith("/webhook/"):
            self.events.append("webhook")
            return 200, self.answer
        return self.public(route, method, payload)

    def rest(self, route, method):
        if route == "/rest/login":
            return 200, {"data": {"id": "owner"}}
        if route == "/rest/credentials":
            return 200, {"data": self.credentials}
        if route == "/rest/api-keys":
            if method == "GET":
                return 200, {"data": {"items": []}}
            return 200, {"data": {"id": "k1", "rawApiKey": "raw"}}
        self.deleted_keys.append(route.rsplit("/", 1)[-1])
        return 200, {"success": True}

    def public(self, route, method, payload):
        if route == "/api/v1/workflows":
            if method == "GET":
                return 200, {"data": self.leftovers}
            self.created.append(payload)
            self.events.append("create")
            return 200, {"id": "w1"}
        if route.endswith(("/activate", "/deactivate")):
            self.events.append(route.rsplit("/", 1)[-1])
            return 200, {}
        if method == "DELETE":
            self.deleted.append(route.rsplit("/", 1)[-1])
            return 200, {}
        raise AssertionError(f"unexpected {method} {route}")


def run_main(api, overrides=None):
    module = load_script(overrides)
    out = io.StringIO()
    with patch.object(module, "call", api), contextlib.redirect_stdout(out):
        module.main()
    return out.getvalue().strip()


class TestProbe(unittest.TestCase):
    def test_the_executor_runs_the_fixture_tool_with_fixed_arguments(self) -> None:
        api = FakeApi([{"result": "repos"}])
        self.assertEqual("OK web-app-gitea", run_main(api))
        nodes = {node["name"]: node for node in api.created[0]["nodes"]}
        executor = nodes["Infinito Probe Call"]
        self.assertEqual("@n8n/n8n-nodes-langchain.toolExecutor", executor["type"])
        self.assertEqual(SERVED, executor["parameters"]["toolName"])
        self.assertEqual(
            {SERVED: {"limit": 1}}, json.loads(executor["parameters"]["query"])
        )
        client = nodes["mcp_web_app_gitea"]
        self.assertEqual(["gitea_list_repos"], client["parameters"]["includeTools"])
        self.assertEqual("selected", client["parameters"]["include"])

    def test_a_long_served_name_loses_prefix_characters_first(self) -> None:
        module = load_script()
        name = module.served_tool_name("mcp_" + "a" * 80, "list_things")
        self.assertEqual(64, len(name))
        self.assertTrue(name.endswith("_list_things"))

    def test_the_webhook_path_is_unguessable_and_fresh(self) -> None:
        paths = []
        for _ in range(2):
            api = FakeApi([{"result": "repos"}])
            run_main(api)
            webhook = api.created[0]["nodes"][0]
            paths.append(webhook["parameters"]["path"])
        self.assertNotEqual(paths[0], paths[1])
        self.assertGreaterEqual(len(paths[0]), 32)

    def test_the_probe_is_removed_and_the_key_revoked_after_the_call(self) -> None:
        api = FakeApi([{"result": "repos"}])
        run_main(api)
        self.assertEqual(
            ["create", "activate", "webhook", "deactivate"], api.events[-4:]
        )
        self.assertEqual(["w1"], api.deleted)
        self.assertEqual(["k1"], api.deleted_keys[-1:])

    def test_a_result_without_the_expected_content_fails_the_deploy(self) -> None:
        api = FakeApi([{"result": "nothing useful"}])
        with self.assertRaises(SystemExit) as exit_:
            run_main(api)
        self.assertIn("gitea_list_repos", str(exit_.exception))
        self.assertEqual(["w1"], api.deleted)
        self.assertEqual(["k1"], api.deleted_keys[-1:])

    def test_a_leftover_probe_of_a_dead_run_is_deleted_first(self) -> None:
        leftovers = [
            {"id": "old", "name": "infinito:mcp-probe"},
            {"id": "human", "name": "infinito:mcp-probe copy"},
        ]
        api = FakeApi([{"result": "repos"}], leftovers=leftovers)
        run_main(api)
        self.assertEqual(["old", "w1"], api.deleted)

    def test_a_mutating_fixture_tool_is_never_probed(self) -> None:
        provider = dict(PROVIDER, mutating=["gitea_list_repos"])
        api = FakeApi([{"result": "repos"}])
        out = run_main(api, {"N8N_MCP_PROVIDERS": json.dumps([provider])})
        self.assertEqual("SKIPPED", out)
        self.assertEqual([], api.created)

    def test_a_missing_bearer_credential_aborts(self) -> None:
        api = FakeApi([{"result": "repos"}], credentials=[])
        with self.assertRaises(SystemExit) as exit_:
            run_main(api)
        self.assertIn("0 credentials", str(exit_.exception))

    def test_an_unset_setting_names_itself_and_where_to_set_it(self) -> None:
        with self.assertRaises(SystemExit) as exit_:
            load_script(drop=("N8N_MCP_FIXTURE",))
        self.assertIn("N8N_MCP_FIXTURE", str(exit_.exception))
        self.assertIn("tasks/utils/mcp.yml", str(exit_.exception))


if __name__ == "__main__":
    unittest.main()
