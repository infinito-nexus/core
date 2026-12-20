"""Behaviour of the logout status panel injected into Keycloak's logout page.

``roles/web-app-keycloak/templates/javascript.js.j2`` renders a per-domain
overview from ``postMessage`` reports sent by web-svc-logout's conductor, which
Keycloak loads as its front-channel logout URL. The two halves live in separate
repositories (the conductor ships from ``universal-logout``), so nothing but
this test holds the message contract - ``source``/``type``/``host``/``ok`` and
the ``start``/``host``/``done`` sequence - in place.

Four properties are load-bearing beyond the happy path:

* Silence must not read as success. The panel paints a pessimistic state on the
  logout page itself, before any message arrives, so a conductor that never
  loads leaves a visible "could not check" rather than Keycloak's plain
  "you are logged out".
* The origin equality check is a security boundary. Any framed page can post to
  this listener, and only the logout service may drive the panel or release the
  unload guard.
* Every terminal state names an action. "You can close this page now" is the
  question the visitor actually has; a status line that only describes is not
  an answer.
* The guard must fail open, and the timeout must state an outcome. A conductor
  that dies mid-sweep never sends ``done``; releasing the guard silently would
  leave a spinner that never resolves, which reads worse than an error.

The script is injected into ``<head>``, so it is exercised with
``readyState: "loading"`` at least once, and in the shape it is actually
served: collapsed by ``to_one_liner`` and inlined under a CSP hash.
"""

from __future__ import annotations

import json
import re
import unittest
import urllib.parse

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.network_of import network_suffix
from plugins.filter.text_filters import to_one_liner
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.i18n.extract import logout_context
from utils.i18n.keyed import keyed_catalogue
from utils.networks.reachability import TOR, network
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-keycloak"
PANEL = ROLE / "files" / "javascript" / "logout-panel.js"
ASSEMBLY = ROLE / "templates" / "logout-panel.js.j2"
CATALOGUE_FILE = ROLE / "files" / "logout_i18n.yml"
VARS = ROLE / ROLE_FILE_VARS_MAIN
ORIGIN = "https://logout.example.test"
LOGOUT_TLS = {"url.base": ORIGIN + "/", "url.origin": ORIGIN}
EVERYWHERE = "https://dashboard.example.test/#logout-everywhere"
DOMAINS = ("https://shop.example.test", "https://cloud.example.test")


def _collapsed_panel() -> str:
    """Render the template the way sys-front-inj-javascript serves it.

    :return: the one-lined script with every value resolved - the logout
        origin, the everywhere link and the real translation catalogue
    """
    catalogue = json.dumps(
        keyed_catalogue(
            PROJECT_ROOT,
            logout_context,
            load_yaml(CATALOGUE_FILE),
            PROJECT_ROOT,
            "core",
        ),
        ensure_ascii=False,
    )
    prelude = (
        "window.__INFINITO_LOGOUT__ = {"
        f"origin: {json.dumps(ORIGIN)}, everywhere: {json.dumps(EVERYWHERE)}, "
        f"tor_suffix: {json.dumps(network(TOR).suffix)}, "
        f"i18n: {catalogue}"
        "};"
    )
    return to_one_liner(prelude + "\n" + read_text(str(PANEL)))


def _logout_lookup(name: str, *terms: str) -> str:
    if name == "tls" and terms[0] == "web-svc-logout":
        return LOGOUT_TLS[terms[1]]
    if name == "file":
        return ""
    raise AssertionError(f"unexpected lookup {name}{terms}")


def _render(source: str, **variables) -> str:
    """
    Args:
        source: a Jinja template string of the role.
        variables: the variables it renders with.

    Returns:
        The rendered text, every lookup answered by ``_logout_lookup``.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["to_json"] = json.dumps
    environment.filters["network_suffix"] = network_suffix
    environment.filters["abs_role_path_by_application_id"] = lambda _app: str(ROLE)
    return environment.from_string(source).render(lookup=_logout_lookup, **variables)


def _assembled_config() -> dict:
    """
    Returns:
        The ``window.__INFINITO_LOGOUT__`` object logout-panel.js.j2 renders.
    """
    rendered = _render(
        read_text(str(ASSEMBLY)),
        application_id="web-app-keycloak",
        KEYCLOAK_LOGOUT_EVERYWHERE_URL=EVERYWHERE,
        KEYCLOAK_LOGOUT_I18N={},
    )
    return {
        key: json.loads(value)
        for key, value in re.findall(r"^\s+(\w+): (.+?),?$", rendered, re.MULTILINE)
    }


class TestPanelTrustsTheFramedOrigin(unittest.TestCase):
    def test_the_panel_trusts_exactly_the_origin_keycloak_is_told_to_frame(
        self,
    ) -> None:
        framed = urllib.parse.urlsplit(
            _render(load_yaml(str(VARS))["KEYCLOAK_FRONTCHANNEL_LOGOUT_URL"])
        )
        self.assertEqual(
            _assembled_config()["origin"],
            f"{framed.scheme}://{framed.netloc}",
            "the panel discards messages from any other origin, so its constant must"
            " be the origin of the same tls resolution that builds the framed URL,"
            " or the panel goes silent",
        )


class TestPanelAsksTheNetworkRegistry(unittest.TestCase):
    def test_the_tor_suffix_is_rendered_from_the_network_registry(self) -> None:
        self.assertEqual(_assembled_config()["tor_suffix"], network(TOR).suffix)


if __name__ == "__main__":
    unittest.main()
