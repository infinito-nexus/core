from __future__ import annotations

import os
import unittest
from pathlib import Path

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.filter.dotenv import dotenv_quote, dotenv_unquote, dotenv_value
from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

APP = "web-app-mirofish"
ROLE = PROJECT_ROOT / "roles" / APP
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
SECRETS = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SECRETS)))
VARS = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
ENV_TEMPLATE = ROLE / "templates" / "env" / "backend.j2"
UPSTREAM_FALLBACK_SECRET = "mirofish-secret-key"

GATEWAY_URL = "http://litellm:4000/v1"
GATEWAY_ALIAS = "gateway-chat-alias"
CONSUMER_KEY = "sk-" + "c" * 60
GENERATED_SECRET = "f" * 64
ZEP_KEY = "z_operator-zep-key"

ENV_VARS = (
    "MIROFISH_SECRET_KEY",
    "MIROFISH_ZEP_API_KEY",
    "MIROFISH_MAX_ROUNDS",
    "MIROFISH_LLM_BASE_URL",
    "MIROFISH_LLM_API_KEY",
    "MIROFISH_LLM_MODEL_NAME",
)


def _lookup(name: str, *terms, **_kwargs):
    if name == "config":
        if terms[1] == "secrets.credentials.secret_key":
            return GENERATED_SECRET
        if terms[1] == "secrets.credentials.zep_api_key":
            return ZEP_KEY
        node = {"services": SERVICES}
        for part in terms[1].split("."):
            node = node[part]
        return node
    if name == "litellm_api_key" and terms == (APP,):
        return CONSUMER_KEY
    raise AssertionError(f"unexpected lookup {name}{terms}")


def _environment() -> Environment:
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        loader=DictLoader(
            {"roles/sys-svc-container/templates/env.j2": "TZ=UTC\nLANG=C.UTF-8\n"}
        ),
    )
    env.filters["dotenv_quote"] = dotenv_quote
    env.globals["lookup"] = _lookup
    return env


def render() -> str:
    """Render the backend env file with every value from ``vars/main.yml``.

    Returns:
        The rendered ``.env`` text.
    """
    env = _environment()
    context = {
        "application_id": APP,
        "LITELLM_OPENAI_BASE_LOCAL_URL": GATEWAY_URL,
        "LITELLM_CHAT_MODEL": GATEWAY_ALIAS,
        "DEPLOYMENT_MODE": "compose",
    }
    for name in ENV_VARS:
        expression = VARS[name].strip().removeprefix("{{").removesuffix("}}")
        context[name] = env.compile_expression(expression)(**context)
    return env.from_string(read_text(str(ENV_TEMPLATE))).render(**context)


def value(rendered: str, key: str) -> str:
    """Return the unquoted value of ``key`` in a rendered env file.

    Args:
        rendered: the env file text.
        key: the variable name.
    """
    return dotenv_unquote(dotenv_value(rendered, key))


class TestBackendEnv(unittest.TestCase):
    def setUp(self) -> None:
        self.rendered = render()

    def test_flask_debug_is_off(self) -> None:
        self.assertEqual(value(self.rendered, "FLASK_DEBUG"), "false")

    def test_the_model_base_url_is_the_gateway_service_url(self) -> None:
        self.assertEqual(value(self.rendered, "LLM_BASE_URL"), GATEWAY_URL)

    def test_the_model_key_is_this_applications_virtual_key(self) -> None:
        self.assertEqual(value(self.rendered, "LLM_API_KEY"), CONSUMER_KEY)

    def test_the_model_name_is_the_gateway_alias(self) -> None:
        self.assertEqual(value(self.rendered, "LLM_MODEL_NAME"), GATEWAY_ALIAS)

    def test_the_round_cap_defaults_to_ten(self) -> None:
        self.assertEqual(value(self.rendered, "OASIS_DEFAULT_MAX_ROUNDS"), "10")

    def test_the_secret_key_is_the_generated_credential(self) -> None:
        self.assertEqual(value(self.rendered, "SECRET_KEY"), GENERATED_SECRET)

    def test_the_zep_key_is_the_operator_key(self) -> None:
        self.assertEqual(value(self.rendered, "ZEP_API_KEY"), ZEP_KEY)

    def test_no_zep_url_is_rendered(self) -> None:
        self.assertNotIn("ZEP_API_URL", self.rendered)

    def test_the_upstream_fallback_secret_is_not_rendered(self) -> None:
        self.assertNotIn(UPSTREAM_FALLBACK_SECRET, self.rendered)


class TestSecretKeyCredential(unittest.TestCase):
    def test_the_secret_key_is_generated(self) -> None:
        self.assertIn("algorithm", SECRETS["credentials"]["secret_key"])
        self.assertNotIn("default", SECRETS["credentials"]["secret_key"])

    def test_the_upstream_fallback_secret_appears_in_no_role_file(self) -> None:
        role_files = [
            Path(path)
            for path in iter_project_files()
            if path.startswith(f"{ROLE}{os.sep}")
        ]
        self.assertTrue(role_files, "the role ships no file to scan")
        for path in role_files:
            with self.subTest(path=path.name):
                self.assertNotIn(UPSTREAM_FALLBACK_SECRET, read_text(str(path)))


if __name__ == "__main__":
    unittest.main()
