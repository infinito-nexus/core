# covers: roles/web-svc-logout/** roles/web-svc-logout/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import re
import unittest
from functools import partial
from unittest.mock import MagicMock, patch

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from plugins.filter.mirror_filters import external_asset_origins
from plugins.lookup import asset as asset_mod
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.networks.instances import labelled
from utils.roles.mapping import ROLE_FILE_META_CSP, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

APP = "web-svc-logout"
ROLE = PROJECT_ROOT / "roles" / APP
VHOST = f"roles/{APP}/templates/proxy.conf.j2"
CDN = "https://cdn.example.test"
EXTERNAL = asset_mod.resolve_host({}, None, None)
LOADED = re.compile(r'(href|src)="(https://[^/"]+)/')
DIRECTIVES = {"href": "style-src-elem", "src": "script-src-elem"}
STUBS = {
    "roles/sys-svc-proxy/templates/vhost/basic.conf.j2": "{{ webserver_extra_configuration }}",
    "roles/sys-svc-proxy/templates/headers/forwarded_base.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/identity_request_strips.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/upstream_strips.conf.j2": "",
}
SUB_FILTER = re.compile(r"^\s*sub_filter '([^']*)' '([^']*)';", re.MULTILINE)
SUB_FILTER_ONCE_OFF = re.compile(r"^\s*sub_filter_once off;", re.MULTILINE)
GUARDED_COOKIE = re.compile(
    r'if \(\$cookie_(\w+) ~ "([^"]+)"\) \{\s*set \$(\w+) \$cookie_\1;\s*\}'
)
CONSENT = "infinito_consent"
HELD = re.compile(r'<html data-infinito-consent="([^"]*)" lang="en">')
SWEPT = re.compile(r"/logout\?consent=([^&]*)&t=")


def role_vars() -> dict:
    return load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))


def upstream_conductor() -> str:
    """Returns:
    The root, the asset tags and the address of the sweep of the conductor
    page the pinned universal-logout image serves, the assets under the
    prefix the role declares as upstream.
    """
    prefix = role_vars()["LOGOUT_CONDUCTOR_BOOTSTRAP_UPSTREAM"]
    return (
        '<html lang="en">\n'
        f'<link href="{prefix}dist/css/bootstrap.min.css" rel="stylesheet" />\n'
        f'<script src="{prefix}dist/js/bootstrap.bundle.min.js"></script>\n'
        "<script>const url = `${host}/logout?t=${bust}`;</script>\n"
    )


def asset_lookup(*terms, host: str = CDN) -> str:
    """Resolve lookup('asset') against the role's committed lockfile.

    Args:
        terms: application id, package and path within the package.
        host: the origin that serves the assets.
    """
    module = asset_mod.LookupModule.__new__(asset_mod.LookupModule)
    module._loader = MagicMock()
    module._templar = MagicMock(available_variables={})
    with patch.object(asset_mod, "resolve_host", return_value=host):
        return module.run(list(terms), variables={"group_names": [APP]})[0]


def lookup(name, *terms, host, **kwargs):
    """
    Args:
        name: the lookup plugin.
        terms: its positional terms.
        host: the origin that serves the assets.
        kwargs: its keyword arguments.
    """
    if name == "asset":
        return asset_lookup(*terms, host=host)
    if name == "asset_host":
        return host
    if name == "config":
        return 8048
    if name == "proxy_pass":
        return "proxy_pass http://logout;"
    raise AssertionError(f"unexpected lookup: {name} {terms} {kwargs}")


def render_vhost(host: str = CDN, group_names: tuple[str, ...] = (APP,)) -> str:
    """
    Args:
        host: the origin that serves the assets.
        group_names: the roles deployed on the node.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=ChoiceLoader([DictLoader(STUBS), FileSystemLoader(str(PROJECT_ROOT))]),
        undefined=StrictUndefined,
        trim_blocks=True,
    )
    env.filters.update(labelled=labelled, network_of=lambda _domain: "clearnet")
    env.globals["lookup"] = partial(lookup, host=host)
    return env.get_template(VHOST).render(
        application_id=APP,
        domain="logout.example.test",
        proxy_internal_port=8000,
        group_names=group_names,
        LEGAL_CONSENT_COOKIE=CONSENT,
        LEGAL_CONSENT_MAX_AGE=31536000,
        LOGOUT_INSTANCES=[{"label": "", "network": "clearnet"}],
        LOGOUT_CONDUCTOR_BOOTSTRAP_UPSTREAM=role_vars()[
            "LOGOUT_CONDUCTOR_BOOTSTRAP_UPSTREAM"
        ],
    )


def allowed_origins(directive: str, host: str) -> list[str]:
    """Args:
        directive: a directive of the role's CSP whitelist.
        host: the origin that serves the assets.

    Returns:
        the origins the role allows for it.
    """
    csp = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_CSP)))
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
    )
    env.globals["lookup"] = partial(lookup, host=host)
    return [
        env.from_string(token).render() for token in csp["whitelist"].get(directive, [])
    ]


def served_conductor(vhost: str) -> str:
    """Apply the vhost's sub_filter rules to the upstream conductor as nginx does.

    Args:
        vhost: the rendered vhost configuration.
    """
    body = upstream_conductor()
    count = -1 if SUB_FILTER_ONCE_OFF.search(vhost) else 1
    for search, replacement in SUB_FILTER.findall(vhost):
        body = body.replace(search, replacement, count)
    return body


def handed_over(vhost: str, cookie: str) -> tuple[str, str]:
    """Follow the guard of the vhost as nginx does.

    Args:
        vhost: the rendered vhost configuration.
        cookie: the consent cookie the browser sends.

    Returns:
        the choice the served conductor page carries and the one it sends to
        every site it signs out.
    """
    name, guard, variable = GUARDED_COOKIE.search(vhost).groups()
    value = cookie if name == CONSENT and re.search(guard, cookie) else ""
    page = served_conductor(vhost).replace(f"${variable}", value)
    return HELD.search(page).group(1), SWEPT.search(page).group(1)


class TestConsentChoice(unittest.TestCase):
    def test_the_conductor_page_carries_the_choice_its_own_answer_clears(self) -> None:
        vhost = render_vhost(group_names=(APP, "web-svc-legal"))
        for choice in ("", "0a-1f~statistics=0~preferences=1~seen=1"):
            with self.subTest(choice=choice):
                self.assertEqual(handed_over(vhost, choice), (choice, choice))

    def test_a_cookie_that_is_no_choice_never_reaches_the_page(self) -> None:
        vhost = render_vhost(group_names=(APP, "web-svc-legal"))
        for cookie in ('"><script>', "a b", "a&quot;", "a<"):
            with self.subTest(cookie=cookie):
                self.assertEqual(handed_over(vhost, cookie), ("", ""))

    def test_without_the_legal_pages_the_page_stays_as_the_image_serves_it(
        self,
    ) -> None:
        page = served_conductor(render_vhost())
        self.assertIn('<html lang="en">', page)
        self.assertIn("/logout?t=", page)


class TestConductorAssets(unittest.TestCase):
    def test_the_conductor_loads_bootstrap_from_the_internal_cdn(self) -> None:
        body = served_conductor(render_vhost())
        self.assertNotIn(
            "cdn.jsdelivr.net",
            body,
            "Keycloak's front-channel logout page redirects only once its conductor "
            "iframe has loaded, so a blocked external CDN holds every logout for the "
            "browser's connect timeout",
        )
        base = asset_lookup(APP, "bootstrap", "")
        self.assertTrue(base.startswith(f"{CDN}/npm/bootstrap@"), base)
        self.assertIn(f'href="{base}dist/css/bootstrap.min.css"', body)
        self.assertIn(f'src="{base}dist/js/bootstrap.bundle.min.js"', body)

    def test_the_page_may_load_its_assets_with_either_cdn_flavor(self) -> None:
        for host in (CDN, EXTERNAL):
            loaded = LOADED.findall(served_conductor(render_vhost(host)))
            self.assertEqual(len(loaded), 2)
            for attribute, origin in loaded:
                directive = DIRECTIVES[attribute]
                with self.subTest(host=host, directive=directive):
                    self.assertEqual(origin, host)
                    self.assertIn(origin, allowed_origins(directive, host))

    def test_the_mirror_of_the_onion_page_takes_no_host_of_the_conductor(self) -> None:
        csp = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_CSP)))
        mirrored = external_asset_origins({APP: {"csp": csp}}, APP)
        body = upstream_conductor()
        self.assertEqual(
            [],
            [host for host in mirrored if f"https://{host}/" in body],
            "the onion page sends each such host to the mirror before sub_filter "
            "can name the internal CDN",
        )


if __name__ == "__main__":
    unittest.main()
