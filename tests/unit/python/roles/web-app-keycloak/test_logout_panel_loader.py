from __future__ import annotations

import hashlib
import json
import re
import unittest

from plugins.filter.text_filters import to_one_liner
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.i18n.extract import logout_context
from utils.i18n.keyed import keyed_catalogue
from utils.networks.reachability import TOR, network
from utils.roles.mapping import ROLE_FILE_META_FORMS

ROLE = PROJECT_ROOT / "roles" / "web-app-keycloak"
LOADER = ROLE / "templates" / "javascript.js.j2"
ASSEMBLY = ROLE / "templates" / "logout-panel.js.j2"
PANEL = ROLE / "files" / "javascript" / "logout-panel.js"
CATALOGUE = ROLE / "files" / "logout_i18n.yml"
NGINX = ROLE / "templates" / "nginx" / "logout_panel.conf.j2"
FIELD_LOCK_NGINX = ROLE / "templates" / "nginx" / "field_lock.conf.j2"
FORMS = ROLE / ROLE_FILE_META_FORMS
ORIGIN = "https://logout.example.test"
EVERYWHERE = "https://dashboard.example.test/#logout-everywhere"
LOGOUT_PATH = "/realms/x/protocol/openid-connect/logout"
ADMIN_PATH = "/admin/master/console/"
BUDGET_BYTES = 2048


def _render_panel() -> str:
    """Assemble what stack_host_template writes and nginx then serves."""
    source = read_text(str(ASSEMBLY))
    catalogue = json.dumps(
        keyed_catalogue(
            PROJECT_ROOT, logout_context, load_yaml(CATALOGUE), PROJECT_ROOT, "core"
        ),
        ensure_ascii=False,
    )

    def resolve(match: re.Match) -> str:
        expression = match.group(0)
        if "KEYCLOAK_LOGOUT_I18N" in expression:
            return catalogue
        if "KEYCLOAK_LOGOUT_EVERYWHERE_URL" in expression:
            return json.dumps(EVERYWHERE)
        if "javascript/logout-panel.js" in expression:
            return read_text(str(PANEL))
        if "'tls'" in expression:
            return json.dumps(ORIGIN)
        if "network_suffix" in expression:
            return json.dumps(network(TOR).suffix)
        raise AssertionError(f"unrenderable expression in the assembly: {expression}")

    return re.sub(r"\{\{.*?\}\}", resolve, source, flags=re.DOTALL)


def _render_loader() -> str:
    digest = hashlib.sha1(_render_panel().encode(), usedforsecurity=False).hexdigest()
    english = load_yaml(CATALOGUE)
    source = read_text(str(LOADER))
    source = re.sub(r"\{%-.*?-%\}", "", source, flags=re.DOTALL)

    def resolve(match: re.Match) -> str:
        expression = match.group(0)
        for key in ("no_check_hint", "no_check"):
            if key in expression:
                return json.dumps(english[key], ensure_ascii=False)
        if "field_pages" in expression:
            return json.dumps(_field_pages())
        return digest

    return to_one_liner(re.sub(r"\{\{.*?\}\}", resolve, source, flags=re.DOTALL))


def _field_pages() -> list[str]:
    return sorted(
        {re.sub(r"[?#].*$", "", form["path"]) for form in load_yaml(FORMS).values()}
    )


class TestLoaderShape(unittest.TestCase):
    def test_the_loader_stays_far_below_the_panel_it_replaces(self) -> None:
        size = len(_render_loader().encode())
        self.assertLess(
            size,
            BUDGET_BYTES,
            "the loader rides on every Keycloak page; growing it defeats the split",
        )

    def test_the_loader_carries_no_catalogue(self) -> None:
        loader = _render_loader()
        for word in ("Signing you out", "abgemeldet", "st_done"):
            self.assertNotIn(word, loader, "translations belong in the fetched panel")

    def test_the_requested_url_matches_what_nginx_serves(self) -> None:
        requested = re.search(r'src = "([^"]+)"', _render_loader())
        self.assertIsNotNone(requested, "the loader must request a panel")

        pattern = re.search(r"location\s+~\s+\^(\S+)\$", read_text(str(NGINX)))
        self.assertIsNotNone(
            pattern, "the nginx snippet must match on a regex location"
        )
        self.assertRegex(requested.group(1), pattern.group(1).replace("\\.", r"\."))

    def test_the_field_lock_url_matches_what_nginx_serves(self) -> None:
        requested = re.search(r'src = "(/infinito/field-lock[^"]+)"', _render_loader())
        self.assertIsNotNone(requested, "the loader must request the field lock")

        pattern = re.search(
            r"location\s+~\s+\^(\S+)\$", read_text(str(FIELD_LOCK_NGINX))
        )
        self.assertIsNotNone(
            pattern, "the nginx snippet must match on a regex location"
        )
        self.assertRegex(requested.group(1), pattern.group(1).replace("\\.", r"\."))
        self.assertIn("immutable", read_text(str(FIELD_LOCK_NGINX)))

    def test_the_cache_entry_is_busted_by_content(self) -> None:
        first = _render_loader()
        digest = re.search(r"logout-panel\.([0-9a-f]+)\.js", first).group(1)
        self.assertEqual(
            digest,
            hashlib.sha1(_render_panel().encode(), usedforsecurity=False).hexdigest(),
        )
        self.assertIn(
            "immutable", read_text(str(NGINX)), "immutable needs a busted URL"
        )


if __name__ == "__main__":
    unittest.main()
