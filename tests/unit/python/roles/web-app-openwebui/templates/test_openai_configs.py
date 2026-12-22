from __future__ import annotations

import ast
import importlib
import json
import posixpath
import unittest
from typing import ClassVar

from jinja2 import ChainableUndefined, DictLoader, Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-openwebui"
ENV = ROLE / "templates" / "env.j2"
INCLUDE = "roles/sys-svc-container/templates/env.j2"
VARIABLES = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
DOTENV = importlib.import_module("plugins.filter.dotenv")
BROKER = "http://agent-broker:8000/v1"
LITELLM = "http://litellm:4000"
AGENT_MODELS = ["hermes", "openclaw"]


def _environment() -> Environment:
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=DictLoader({INCLUDE: ""}),
        undefined=ChainableUndefined,
    )
    environment.filters["bool"] = lambda value: value is True
    environment.filters["zip"] = lambda first, second: list(zip(first, second, strict=True))
    environment.filters["dotenv_quote"] = DOTENV.dotenv_quote
    environment.filters["to_json"] = lambda value, **kwargs: json.dumps(
        value, default=str, **kwargs
    )
    environment.globals["lookup"] = lambda *_args: False
    return environment


def _evaluate(name: str, scope: dict) -> object:
    expression = VARIABLES[name].strip().removeprefix("{{").removesuffix("}}")
    return _environment().compile_expression(expression)(**scope)


def agent_model_ids(refused: list[str], profiles: dict) -> list[str]:
    """
    Args:
        refused: the value of ``AI_AGENT_PLATFORMS_REFUSED``.
        profiles: the value of ``OPENWEBUI_AGENT_PROFILES``.

    Returns:
        ``OPENWEBUI_AGENT_MODEL_IDS`` of the role's vars for that refusal.
    """
    return _evaluate(
        "OPENWEBUI_AGENT_MODEL_IDS",
        {
            "OPENWEBUI_AGENT_MODELS": dict.fromkeys(AGENT_MODELS, "/group"),
            "OPENWEBUI_AGENT_PROFILES": profiles,
            "AI_AGENT_PLATFORMS_REFUSED": refused,
        },
    )


def agent_profiles(runtimes: dict[str, str], refused: list[str]) -> dict:
    """
    Args:
        runtimes: agent role of ``agents/roles/`` -> its runtime.
        refused: the value of ``AI_AGENT_PLATFORMS_REFUSED``.

    Returns:
        ``OPENWEBUI_AGENT_PROFILES`` of the role's vars, parsed the way Ansible
        turns the rendered text back into a mapping.
    """
    environment = _environment()
    environment.filters["path_join"] = "/".join
    environment.filters["dirname"] = posixpath.dirname
    environment.filters["basename"] = posixpath.basename
    environment.globals["query"] = lambda *_args: [
        f"/agents/roles/{role}/agent.yml" for role in runtimes
    ]
    environment.globals["lookup"] = lambda name, *args: (
        "/agents/roles" if name == "path_absolute" else runtimes[args[0]]
    )
    text = environment.from_string(VARIABLES["OPENWEBUI_AGENT_PROFILES"]).render(
        OPENWEBUI_AGENT_MODELS={"hermes": "/hermes", "openclaw": "/openclaw"},
        AI_AGENT_PLATFORMS_REFUSED=refused,
    )
    return ast.literal_eval(text.strip())


def loaded_after_restart(connections: list[dict] | None = None) -> dict:
    """
    Args:
        connections: ``OPENWEBUI_OPENAI_CONNECTIONS`` to render, the role's own
            when omitted.

    Returns:
        The OpenAI connection settings Open WebUI 0.11.1 reads from the rendered
        env file on every start, as ``OPENAI_API_BASE_URLS`` and
        ``OPENAI_API_CONFIGS``.
    """
    scope = {
        "LITELLM_BASE_LOCAL_URL": LITELLM,
        "OPENWEBUI_LITELLM_API_KEY": "sk-litellm",
        "OPENWEBUI_LITELLM_ENABLED": True,
        "OPENWEBUI_AGENT_BROKER_URL": BROKER,
        "OPENWEBUI_AGENT_BROKER_ENABLED": True,
        "OPENWEBUI_AGENT_MODEL_IDS": AGENT_MODELS,
    }
    if connections is None:
        connections = _evaluate("OPENWEBUI_OPENAI_CONNECTIONS", scope)
    configs = _evaluate(
        "OPENWEBUI_OPENAI_CONFIGS", {"OPENWEBUI_OPENAI_CONNECTIONS": connections}
    )
    text = (
        _environment()
        .from_string(read_text(str(ENV)))
        .render(
            OPENWEBUI_OPENAI_CONNECTIONS=connections,
            OPENWEBUI_OPENAI_CONFIGS=configs,
        )
    )
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    env = {key: DOTENV.dotenv_unquote(value) for key, value in pairs}
    return {
        "OPENAI_API_BASE_URLS": env["OPENAI_API_BASE_URLS"].split(";"),
        "OPENAI_API_CONFIGS": json.loads(env["OPENAI_API_CONFIGS"]),
    }


def forwarding(config: dict) -> list[str]:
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


def fetched(config: dict) -> list[str]:
    """
    Returns:
        The base URLs whose models Open WebUI 0.11.1 fetches from ``<url>/models``:
        every enabled connection without ``model_ids``.
    """
    return [
        url
        for index, url in enumerate(config["OPENAI_API_BASE_URLS"])
        if (entry := config["OPENAI_API_CONFIGS"].get(str(index), {})).get(
            "enable", True
        )
        and not entry.get("model_ids")
    ]


class TestOpenAiConnectionsSurviveARestart(unittest.TestCase):
    def test_only_the_broker_connection_forwards_the_user_token(self):
        self.assertEqual([BROKER], forwarding(loaded_after_restart()))

    def test_open_webui_never_fetches_the_broker_model_list(self):
        config = loaded_after_restart()
        self.assertEqual([f"{LITELLM}/v1"], fetched(config))
        self.assertEqual(AGENT_MODELS, config["OPENAI_API_CONFIGS"]["1"]["model_ids"])

    def test_negative_control_connections_without_a_config_lose_the_broker_auth(
        self,
    ):
        bare = [
            {"url": f"{LITELLM}/v1", "key": "sk-litellm", "config": {}},
            {"url": BROKER, "key": "", "config": {}},
        ]
        config = loaded_after_restart(bare)
        self.assertEqual([], forwarding(config))
        self.assertIn(BROKER, fetched(config))


class TestAgentModelIds(unittest.TestCase):
    def test_a_platform_the_broker_refuses_is_not_listed(self):
        self.assertEqual(["openclaw"], agent_model_ids(["hermes"], {}))

    def test_negative_control_without_a_refusal_every_agent_model_is_listed(self):
        self.assertEqual(AGENT_MODELS, agent_model_ids([], {}))

    def test_the_profile_models_are_listed_after_the_platforms(self):
        self.assertEqual(
            [*AGENT_MODELS, "agent/robot"],
            agent_model_ids([], {"agent/robot": "/hermes"}),
        )


class TestAgentProfiles(unittest.TestCase):
    RUNTIMES: ClassVar[dict[str, str]] = {
        "robot": "hermes",
        "tuner": "openclaw",
        "tester": "claude-code",
    }

    def test_a_profile_is_granted_to_the_group_of_its_runtime(self):
        self.assertEqual(
            {"agent/robot": "/hermes", "agent/tuner": "/openclaw"},
            agent_profiles(self.RUNTIMES, []),
        )

    def test_a_profile_on_a_refused_runtime_is_left_out(self):
        self.assertEqual(
            {"agent/tuner": "/openclaw"}, agent_profiles(self.RUNTIMES, ["hermes"])
        )


if __name__ == "__main__":
    unittest.main()
