from __future__ import annotations

import importlib.util
import unittest

from jinja2 import Environment

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/web-app-openwebui/files/python/connection_auth.py"
ROLE_VARS = PROJECT_ROOT / "roles/web-app-openwebui/vars/main.yml"
BROKER = "http://agent-broker:8000/v1"
LITELLM = "http://litellm:4000/v1"
AGENT_MODELS = ["hermes", "openclaw"]


def load():
    spec = importlib.util.spec_from_file_location("connection_auth", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def current():
    return {
        "ENABLE_OPENAI_API": True,
        "OPENAI_API_BASE_URLS": [LITELLM, BROKER],
        "OPENAI_API_KEYS": ["sk-litellm", ""],
        "OPENAI_API_CONFIGS": {"0": {"enable": True}, "1": {"enable": True}},
    }


def forwarding(config):
    """
    Returns:
        The base URLs of ``config`` whose connection forwards the user's token.
    """
    return [
        url
        for index, url in enumerate(config["OPENAI_API_BASE_URLS"])
        if config["OPENAI_API_CONFIGS"].get(str(index), {}).get("auth_type")
        == "system_oauth"
    ]


def fetched(config):
    """
    Returns:
        The base URLs whose models Open WebUI 0.11.1 fetches from ``<url>/models``:
        every enabled connection without ``model_ids``, as
        ``get_all_models_responses`` of ``backend/open_webui/routers/openai.py``
        decides.
    """
    return [
        url
        for index, url in enumerate(config["OPENAI_API_BASE_URLS"])
        if (entry := config["OPENAI_API_CONFIGS"].get(str(index), {})).get(
            "enable", True
        )
        and not entry.get("model_ids")
    ]


def agent_model_ids(refused):
    """
    Args:
        refused: the value of ``AI_AGENT_PLATFORMS_REFUSED``.

    Returns:
        ``OPENWEBUI_AGENT_MODEL_IDS`` of the role's vars for that refusal.
    """
    expression = load_yaml_any(str(ROLE_VARS))["OPENWEBUI_AGENT_MODEL_IDS"]
    compiled = Environment(autoescape=True).compile_expression(
        expression.strip().removeprefix("{{").removesuffix("}}")
    )
    return compiled(
        OPENWEBUI_AGENT_MODELS=dict.fromkeys(AGENT_MODELS, "/group"),
        AI_AGENT_PLATFORMS_REFUSED=refused,
    )


class TestWithSystemOauth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load()

    def converge(self, config=None):
        return self.module.with_system_oauth(
            config or current(), {BROKER: AGENT_MODELS}
        )

    def test_only_the_broker_connection_forwards_the_user_token(self):
        updated, changed = self.converge()
        self.assertTrue(changed)
        self.assertEqual([BROKER], forwarding(updated))
        self.assertEqual(["sk-litellm", ""], updated["OPENAI_API_KEYS"])

    def test_the_forwarding_check_catches_an_unconverged_config(self):
        self.assertEqual([], forwarding(current()))

    def test_open_webui_never_fetches_the_broker_model_list(self):
        updated, _ = self.converge()
        self.assertEqual([LITELLM], fetched(updated))
        self.assertEqual(AGENT_MODELS, updated["OPENAI_API_CONFIGS"]["1"]["model_ids"])

    def test_negative_control_an_unpinned_broker_connection_is_fetched(self):
        self.assertIn(BROKER, fetched(current()))

    def test_a_converged_config_is_left_alone(self):
        updated, _ = self.converge()
        again, changed = self.converge(updated)
        self.assertFalse(changed)
        self.assertEqual(updated, again)

    def test_changed_model_ids_are_converged(self):
        updated, _ = self.converge()
        again, changed = self.module.with_system_oauth(updated, {BROKER: ["openclaw"]})
        self.assertTrue(changed)
        self.assertEqual(["openclaw"], again["OPENAI_API_CONFIGS"]["1"]["model_ids"])

    def test_a_missing_connection_is_an_error(self):
        with self.assertRaises(LookupError):
            self.module.with_system_oauth(current(), {"http://absent:1/v1": []})


class TestAgentModelIds(unittest.TestCase):
    def test_a_platform_the_broker_refuses_is_not_listed(self):
        self.assertEqual(["openclaw"], agent_model_ids(["hermes"]))

    def test_negative_control_without_a_refusal_every_agent_model_is_listed(self):
        self.assertEqual(AGENT_MODELS, agent_model_ids([]))


if __name__ == "__main__":
    unittest.main()
