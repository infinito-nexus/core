# covers: roles/web-app-keycloak/** roles/web-app-keycloak/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import re
import unittest
from fnmatch import fnmatch
from urllib.parse import urlsplit

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from plugins.filter.network_of import network_of
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-keycloak"
VHOST_EXTRA = "roles/web-app-keycloak/templates/nginx/vhost_extra.conf.j2"
HELPER_IFRAMES = "roles/web-app-keycloak/templates/nginx/helper_iframes.conf.j2"
NODE = "a" * 56 + ".onion"
ISSUER = "https://auth.example.test"
CLEAR = "https://logout.example.test/"
ONION = f"http://logout.{NODE}/"
REDIRECT = re.compile(r"location = (?P<path>\S+) \{\s*return 302 (?P<target>\S+);\s*\}")
DASHBOARD = "web-app-dashboard"
CLEAR_DASHBOARD = "https://dashboard.example.test/"
ONION_DASHBOARD = f"http://dashboard.{NODE}/"
DASHBOARD_RETURN = {
    "/infinito/logout-return/dashboard/tor": f"{ONION_DASHBOARD}$is_args$args"
}


def environment(conductors: list[str]) -> Environment:
    """
    Args:
        conductors: the conductor per network that has one, canonical first.
    """
    siblings = {
        DASHBOARD: [CLEAR_DASHBOARD, ONION_DASHBOARD],
        "web-svc-logout": conductors,
    }
    canonical = network_of(urlsplit(conductors[0]).hostname)

    def lookup(name, *terms):
        if name == "logout_networks":
            served = {network_of(urlsplit(url).hostname) for url in siblings[terms[0]]}
            return sorted(served - {canonical})
        if name == "tls":
            return siblings[terms[0]][0]
        if name == "network_urls":
            asked, urls = next(
                (url, urls)
                for urls in siblings.values()
                for url in urls
                if terms[0].startswith(url)
            )
            return [url + terms[0].removeprefix(asked) for url in urls]
        raise AssertionError(f"unexpected lookup: {name!r} {terms!r}")

    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({HELPER_IFRAMES: ""}),
                FileSystemLoader(str(PROJECT_ROOT)),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    env.filters["network_of"] = network_of
    env.filters["bool"] = bool
    env.filters["urlsplit"] = lambda url, part: getattr(urlsplit(url), part)
    env.globals.update(lookup=lookup, OIDC=oidc())
    return env


def oidc() -> dict:
    """
    Returns:
        The part of the ``OIDC`` tree the templates read, for ``ISSUER``.
    """
    source = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/11_oidc.yml"))
    client = source["defaults_oidc"]["CLIENT"]
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    return {
        "URL": ISSUER,
        "CLIENT": {
            key: env.from_string(client[key]).render(_oidc_url=ISSUER)
            for key in ("LOGOUT_RETURN_URL", "LOGOUT_RETURN_DASHBOARD_URL")
        },
    }


def returns(
    conductors: list[str], conductor: str, apps: tuple[str, ...]
) -> dict[str, str]:
    """
    Args:
        conductors: the conductor per network that has one, canonical first.
        conductor: the one on the network of the issuer vhost being rendered.
        apps: the deployed apps with a Keycloak client of their own.

    Returns:
        The issuer paths that answer with a redirect, mapped to their targets.
    """
    rendered = (
        environment(conductors)
        .get_template(VHOST_EXTRA)
        .render(
            KEYCLOAK_ADMIN_NETWORKS=[],
            KEYCLOAK_LOGOUT_PANEL_ENABLED=False,
            KEYCLOAK_JAVASCRIPT_ENABLED=False,
            KEYCLOAK_FRONTCHANNEL_LOGOUT_URL=conductor,
            KEYCLOAK_DECLARED_CLIENT_APPS=apps,
        )
    )
    return dict(REDIRECT.findall(rendered))


def allowed(conductors: list[str]) -> list[str]:
    """
    Args:
        conductors: the conductor per network that has one, canonical first.
    """
    client = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))["keycloak"]["client"]
    return (
        environment(conductors)
        .from_string(client["post_logout_redirect_uris"])
        .render()
        .split("##")
    )


class TestLogoutReturn(unittest.TestCase):
    def test_a_mixed_node_sends_an_onion_logout_back_to_the_onion_conductor(self):
        self.assertEqual(
            returns([CLEAR, ONION], CLEAR, ()), {"/infinito/logout-return/tor": ONION}
        )

    def test_a_deployed_dashboard_gets_its_outcome_back_on_the_onion(self):
        for conductor in (CLEAR, ONION):
            with self.subTest(conductor=conductor):
                self.assertEqual(
                    returns([CLEAR, ONION], conductor, (DASHBOARD,)),
                    {
                        "/infinito/logout-return/tor": ONION,
                        **DASHBOARD_RETURN,
                    },
                )

    def test_a_network_without_a_conductor_gets_no_return_to_one(self):
        self.assertEqual(returns([CLEAR], CLEAR, ()), {})
        self.assertEqual(
            returns([CLEAR], CLEAR, (DASHBOARD,)),
            DASHBOARD_RETURN,
        )

    def test_keycloak_accepts_the_return_and_every_conductor(self):
        patterns = allowed([CLEAR, ONION])
        paths = returns([CLEAR, ONION], CLEAR, ())
        for url in (CLEAR, ONION, *(ISSUER + path for path in paths)):
            with self.subTest(url=url):
                self.assertTrue(any(fnmatch(url, pattern) for pattern in patterns))


if __name__ == "__main__":
    unittest.main()
