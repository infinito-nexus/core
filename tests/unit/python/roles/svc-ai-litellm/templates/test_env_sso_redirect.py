# covers: roles/svc-ai-litellm/** tests/unit/*/roles/svc-ai-litellm/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-container/templates/env.j2
from __future__ import annotations

import posixpath
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.litellm.key_pool import litellm_key_env

from . import PROJECT_ROOT

_TEMPLATE = "roles/svc-ai-litellm/templates/env.j2"
_REDIRECT = "AUTO_REDIRECT_UI_LOGIN_TO_SSO"
_OIDC = {
    "CLIENT": {
        "ID": "litellm",
        "SECRET": "fixture",
        "AUTHORIZE_URL": "https://auth.example/auth",
        "TOKEN_URL": "https://auth.example/token",
        "USER_INFO_URL": "https://auth.example/userinfo",
    },
    "ATTRIBUTES": {
        "USERNAME": "preferred_username",
        "EMAIL": "email",
        "NAME": "name",
        "GIVEN_NAME": "given_name",
        "FAMILY_NAME": "family_name",
    },
}


def _lookup(kind: str, *terms: str) -> object:
    """
    Args:
      kind: lookup plugin name the template calls.
      terms: positional terms of that lookup.

    Returns:
      a user record for "users", else a fixture string naming the call.
    """
    if kind == "users":
        return {"username": "administrator"}
    return "-".join((kind, *terms))


def _render(sso: bool, pools: dict[str, list[str]] | None = None) -> dict[str, str]:
    """
    Args:
      sso: value of LITELLM_UI_SSO.
      pools: LITELLM_PROVIDER_KEY_POOLS; every provider with a key is keyed.

    Returns:
      the rendered gateway dotenv as a key to value mapping.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["dirname"] = posixpath.dirname
    env.filters["dotenv_quote"] = str
    env.filters["litellm_key_env"] = litellm_key_env
    text = env.get_template(_TEMPLATE).render(
        application_id="svc-ai-litellm",
        lookup=_lookup,
        HOST_TIMEZONE="UTC",
        LITELLM_CONFIG_PATH_DOCKER="/app/config/config.yaml",
        LITELLM_MASTER_KEY="fixture",
        LITELLM_S1_KEY="fixture",
        LITELLM_KEYED_PROVIDERS=[name for name, keys in (pools or {}).items() if keys],
        LITELLM_PROVIDER_KEY_POOLS=pools or {},
        LITELLM_UI_SSO=sso,
        LITELLM_UI_ORIGIN="https://llm.example",
        LITELLM_UI_ADMIN="administrator",
        LITELLM_UI_EMAIL_TLD="test",
        OIDC=_OIDC,
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


class TestEnvSsoRedirect(unittest.TestCase):
    def test_sso_login_sends_the_ui_login_straight_to_keycloak(self) -> None:
        self.assertEqual(_render(True).get(_REDIRECT), "true")

    def test_without_sso_the_ui_keeps_its_own_password_form(self) -> None:
        self.assertNotIn(_REDIRECT, _render(False))

    def test_sso_hands_the_platform_email_tld_to_the_interpreter_hook(self) -> None:
        self.assertEqual(_render(True).get("LITELLM_EMAIL_TLD"), "test")


class TestEnvKeyPools(unittest.TestCase):
    def test_one_key_keeps_the_single_provider_variable(self) -> None:
        env = _render(False, {"anthropic": ["sk-ant-one"]})
        self.assertEqual(env.get("ANTHROPIC_API_KEY"), "sk-ant-one")
        self.assertNotIn("ANTHROPIC_API_KEY_2", env)

    def test_each_pooled_key_gets_its_own_variable(self) -> None:
        keys = ["sk-ant-one", "sk-ant-two", "sk-ant-three"]
        env = _render(False, {"anthropic": keys, "openai": ["sk-oa"]})
        self.assertEqual(
            [
                env.get(name)
                for name in (
                    "ANTHROPIC_API_KEY",
                    "ANTHROPIC_API_KEY_2",
                    "ANTHROPIC_API_KEY_3",
                )
            ],
            keys,
        )
        self.assertEqual(env.get("OPENAI_API_KEY"), "sk-oa")

    def test_an_unkeyed_provider_writes_no_variable(self) -> None:
        env = _render(False, {"anthropic": []})
        self.assertFalse([name for name in env if name.startswith("ANTHROPIC_")])


if __name__ == "__main__":
    unittest.main()
