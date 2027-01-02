# covers: roles/web-app-gitea/** roles/web-app-gitea/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-container/templates/env.j2
from __future__ import annotations

import configparser
import re
import unittest
from urllib.parse import quote

from ansible.plugins.filter.core import regex_escape
from jinja2 import (
    Environment,
    FileSystemLoader,
    StrictUndefined,
    UndefinedError,
    select_autoescape,
)
from jinja2.meta import find_undeclared_variables

from plugins.filter.dotenv import dotenv_quote, dotenv_unquote
from plugins.filter.swarm.env_literal import (
    GO_TEMPLATE_OPEN,
    GO_TEMPLATE_OPEN_LITERAL,
    swarm_env_literal,
)
from plugins.lookup.redirect_uris import build_redirect_uris
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

APP = "web-app-gitea"
ROLE_DIR = PROJECT_ROOT / "roles" / APP
OIDC_VARS = PROJECT_ROOT / "group_vars" / "all" / "11_oidc.yml"
DOMAIN = "code.example.org"
STALE_ROOT_URL = "https://git.example.net/"
LEGACY_SOURCE_NAME = "SSO Login (INFINITO.NEXUS)"
GO_PATH_SEGMENT_SAFE = "$&+:=@"
JAVA_URI = re.compile(r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=]|%[0-9A-Fa-f]{2})+")
PLACEHOLDER = "x"
PROXY_HOPS = ("192.168.41.1", "192.168.201.1")


def role_vars() -> dict:
    return load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))


def shipped_gitea() -> dict:
    return load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_META_SERVICES)))["gitea"]


def source_name() -> str:
    return shipped_gitea()["auth"]["oauth"]["names"][0]


def shipped_oauth2_client() -> dict:
    return shipped_gitea()["configuration"]["oauth2_client"]


def oidc_constants() -> dict:
    return load_yaml_str(read_text(str(OIDC_VARS)))["defaults_oidc"]


def render_env(
    oauth2_client: dict | None = None, without_oidc: bool = False
) -> dict[str, str]:
    """Render the role's env.j2 for a Gitea served on ``DOMAIN``.

    Args:
        oauth2_client: the ``services.gitea.configuration.oauth2_client`` block
            an inventory sets; None renders the one meta/services.yml ships.
        without_oidc: render a Gitea without the Keycloak source.

    Returns:
        The KEY=VALUE pairs the container receives in a Compose deployment.
    """
    client = shipped_oauth2_client() if oauth2_client is None else oauth2_client
    return render_deployment("compose", PROXY_HOPS, client, without_oidc)


def render_deployment(
    mode: str, hops: tuple[str, ...], client: dict, without_oidc: bool
) -> dict[str, str]:
    """
    Args:
        mode: the ``DEPLOYMENT_MODE``, compose or swarm.
        hops: what ``lookup('proxy_hops')`` answers.
        client: the ``services.gitea.configuration.oauth2_client`` block.
        without_oidc: render a Gitea without the Keycloak source.

    Returns:
        The KEY=VALUE pairs the container receives.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        keep_trailing_newline=True,
    )
    config = {
        **{
            f"services.gitea.configuration.oauth2_client.{key}": value
            for key, value in client.items()
        },
        "services.gitea.ports.public.ssh": 2201,
        "services.gitea.configuration.service.require_signin_view": "expensive",
        "services.gitea.configuration.repository.enable_push_create_user": True,
        "services.gitea.configuration.repository.default_private": "last",
        "services.gitea.configuration.repository.default_push_create_private": True,
        "services.gitea.configuration.git.gc_args": "--prune=1.day.ago",
        "services.gitea.configuration.git.timeout.gc": 1800,
        "services.gitea.configuration.git.timeout.migrate": 3600,
        "services.gitea.configuration.git.timeout.mirror": 3600,
        "services.gitea.configuration.cron.git_gc_repos.enabled": True,
        "services.gitea.configuration.cron.git_gc_repos.schedule": "@every 72h",
        "services.gitea.configuration.cron.git_gc_repos.timeout": "60m",
        "services.prometheus.native_metrics.enabled": False,
    }

    def lookup(name: str, *terms):
        if name == "debug":
            return False
        if name == "domain":
            return DOMAIN
        if name == "tls" and terms[1:] == ("url.base",):
            return f"https://{DOMAIN}/"
        if name == "design":
            return {"title": ""}
        if name == "proxy_hops":
            return list(hops)
        if name == "file":
            return read_text(str(ROLE_DIR / "files" / terms[0])).rstrip()
        if name == "database":
            return PLACEHOLDER
        if name == "objstore":
            return False
        if name == "email":
            return {"enabled": False}
        if name == "config":
            value = config[terms[1]]
            if isinstance(value, str):
                return env.from_string(value).render(OIDC=oidc_constants())
            return value
        raise AssertionError(f"env.j2 renders an unexpected lookup {name}{terms}")

    env.globals["lookup"] = lookup
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = dotenv_quote
    env.filters["dotenv_unquote"] = dotenv_unquote
    env.filters["swarm_env_literal"] = swarm_env_literal
    env.filters["regex_escape"] = regex_escape
    constants = role_vars()

    def constant(name: str) -> str | list[str]:
        value = constants[name]
        if isinstance(value, list):
            return [resolved(item) for item in value]
        return resolved(value)

    def resolved(text: str) -> str:
        names = find_undeclared_variables(env.parse(text)) & constants.keys()
        return env.from_string(text).render({name: constant(name) for name in names})

    received = env.from_string("{{ value | dotenv_unquote }}")
    rendered = env.get_template(f"roles/{APP}/templates/env.j2").render(
        application_id=APP,
        HOST_TIMEZONE="UTC",
        ENVIRONMENT="production",
        DEPLOYMENT_MODE=mode,
        IS_SWARM_MODE=mode == "swarm",
        GITEA_REDIS_ENABLED=False,
        GITEA_REGISTRATION_OPEN=True,
        GITEA_LOG_LEVEL="info",
        GITEA_LOG_ACCESS_TEMPLATE=constant("GITEA_LOG_ACCESS_TEMPLATE"),
        GITEA_LOG_EXPRESSION=constant("GITEA_LOG_EXPRESSION"),
        GITEA_TRUSTED_PROXIES=constant("GITEA_TRUSTED_PROXIES"),
        GITEA_DB_MAX_OPEN_CONNS=50,
        GITEA_DB_MAX_IDLE_CONNS=25,
        GITEA_DB_CONN_MAX_LIFETIME="1h",
        GITEA_DESIGN_ENABLED=False,
        GITEA_THEMES={"auto": "corporate-auto"},
        GITEA_THEMES_OFFERED=[],
        GITEA_OIDC_ENABLED=not without_oidc,
        GITEA_LDAP_ENABLED=False,
        GITEA_IAM_ENABLED=not without_oidc,
        GITEA_OAUTH2_USERNAME_SOURCES=constants["GITEA_OAUTH2_USERNAME_SOURCES"],
        GITEA_LOGIN_OPENID2=False,
        GITEA_LOGIN_FORM=False,
        GITEA_LOGIN_PASSKEY=False,
        GITEA_LOGIN_REGISTRATION=False,
        GITEA_LOGIN_2FA=False,
        GITEA_LOGIN_2FA_ENFORCED=False,
    )
    pairs = (
        line.split("=", 1)
        for line in rendered.splitlines()
        if "=" in line and not line.startswith("#")
    )
    return {
        key: received.render(value=value, DEPLOYMENT_MODE=mode).replace(
            GO_TEMPLATE_OPEN_LITERAL, GO_TEMPLATE_OPEN
        )
        for key, value in pairs
    }


def restart_long_lived(env: dict[str, str], root_url: str) -> str:
    """Start the pinned image on an app.ini written by an earlier deploy.

    Args:
        env: the container environment.
        root_url: the ROOT_URL that app.ini already holds.

    Returns:
        The ROOT_URL Gitea runs with.
    """
    app_ini = configparser.ConfigParser(interpolation=None)
    app_ini.optionxform = str
    app_ini["server"] = {"ROOT_URL": root_url}
    for name, value in env.items():
        if not name.startswith("GITEA__"):
            continue
        section, _, key = name.removeprefix("GITEA__").partition("__")
        if section.lower() == "server":
            app_ini["server"][key] = value
    app_url = app_ini["server"]["ROOT_URL"]
    return app_url if app_url.endswith("/") else app_url + "/"


def gitea_callback(app_url: str, name: str) -> str:
    return f"{app_url}user/oauth2/{quote(name, safe=GO_PATH_SEGMENT_SAFE)}/callback"


def keycloak_accepts(redirect_uri: str, valid_redirects: list[str]) -> bool:
    """Port of Keycloak 26 ``RedirectUtils.matchesRedirects`` for wildcard entries.

    Args:
        redirect_uri: the redirect_uri the client sends.
        valid_redirects: the client's registered redirect URIs.

    Returns:
        Whether Keycloak accepts the redirect_uri.
    """
    if not JAVA_URI.fullmatch(redirect_uri):
        return False
    bare = re.split(r"[?#]", redirect_uri, maxsplit=1)[0]
    for valid in valid_redirects:
        if valid.endswith("*") and "?" not in valid and "#" not in valid:
            prefix = valid[:-1]
            if bare.startswith(prefix) or bare == prefix.rstrip("/"):
                return True
        elif valid == redirect_uri:
            return True
    return False


def registered_redirects() -> list[str]:
    return build_redirect_uris(
        {APP: DOMAIN},
        {APP: {"services": {"sso": {"enabled": True}}}},
        True,
        deployed=[APP],
    )


class TestGiteaOAuth2Callback(unittest.TestCase):
    def test_a_long_lived_instance_sends_a_registered_callback(self) -> None:
        app_url = restart_long_lived(render_env(), STALE_ROOT_URL)
        self.assertEqual(app_url, f"https://{DOMAIN}/")
        self.assertTrue(
            keycloak_accepts(
                gitea_callback(app_url, source_name()), registered_redirects()
            ),
            "Keycloak answers 'Invalid parameter: redirect_uri' to a callback outside the client's redirect URIs",
        )

    def test_a_stale_root_url_sends_an_unregistered_callback(self) -> None:
        self.assertFalse(
            keycloak_accepts(
                gitea_callback(STALE_ROOT_URL, source_name()), registered_redirects()
            )
        )

    def test_an_escaped_source_name_stays_inside_the_wildcard(self) -> None:
        callback = gitea_callback(f"https://{DOMAIN}/", LEGACY_SOURCE_NAME)
        self.assertIn("%20", callback)
        self.assertTrue(keycloak_accepts(callback, registered_redirects()))

    def test_the_openid2_button_stays_off_under_oidc(self) -> None:
        env = render_env()
        self.assertEqual(env["GITEA__openid__ENABLE_OPENID_SIGNIN"], "false")
        self.assertEqual(env["GITEA__openid__ENABLE_OPENID_SIGNUP"], "false")


class TestGiteaOAuth2AccountLinking(unittest.TestCase):
    def test_a_keycloak_login_links_the_existing_account(self) -> None:
        env = render_env()
        self.assertEqual(env["GITEA__oauth2_client__ENABLE_AUTO_REGISTRATION"], "true")
        self.assertEqual(env["GITEA__oauth2_client__ACCOUNT_LINKING"], "auto")
        self.assertEqual(env["GITEA__oauth2_client__USERNAME"], "preferred_username")

    def test_an_inventory_override_reaches_gitea(self) -> None:
        env = render_env(
            {
                "enable_auto_registration": False,
                "account_linking": "login",
                "username": "email",
            }
        )
        self.assertEqual(env["GITEA__oauth2_client__ENABLE_AUTO_REGISTRATION"], "false")
        self.assertEqual(env["GITEA__oauth2_client__ACCOUNT_LINKING"], "login")
        self.assertEqual(env["GITEA__oauth2_client__USERNAME"], "email")

    def test_a_sub_claim_selects_the_gitea_user_id(self) -> None:
        env = render_env({**shipped_oauth2_client(), "username": "sub"})
        self.assertEqual(env["GITEA__oauth2_client__USERNAME"], "userid")

    def test_a_claim_gitea_cannot_select_fails_the_render(self) -> None:
        with self.assertRaises(UndefinedError):
            render_env({**shipped_oauth2_client(), "username": "uid"})

    def test_without_keycloak_gitea_turns_auto_linking_off(self) -> None:
        env = render_env(without_oidc=True)
        self.assertEqual(
            {
                key: value
                for key, value in env.items()
                if key.startswith("GITEA__oauth2_client__")
            },
            {
                "GITEA__oauth2_client__ENABLE_AUTO_REGISTRATION": "false",
                "GITEA__oauth2_client__ACCOUNT_LINKING": "login",
            },
        )


if __name__ == "__main__":
    unittest.main()
