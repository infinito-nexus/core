from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import Environment

from plugins.filter.text_filters import to_inline_js, to_one_liner
from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.applications import forms

TEMPLATES = "roles/sys-front-inj-javascript/templates"
RENDERER = f"{TEMPLATES}/profile_lock.js.j2"
CATALOGUE_TEMPLATE = f"{TEMPLATES}/profile_lock_catalogue.json.j2"
CATALOGUE_FILE = "roles/sys-front-inj-javascript/files/profile_lock_i18n.yml"
APPLICATION = "web-app-demo"
SELECTORS = {"name": "#name[data-locked]", "language": "#language[data-locked]"}
LANGUAGES = ["en", "de"]
CATALOGUE = {
    "en": {
        "locked": "Managed centrally.",
        "managed": "Managed by the deployment at",
        "banner": "Managed here:",
        "unlock": "Edit anyway?",
        "dir": "ltr",
    },
    "de": {
        "locked": "Zentral verwaltet.",
        "managed": "Vom Deployment verwaltet unter",
        "banner": "Hier verwaltet:",
        "unlock": "Trotzdem bearbeiten?",
        "dir": "ltr",
    },
    "fr": {"locked": "Géré de manière centrale.", "dir": "ltr"},
}
HOSTILE_TEXT = ']=] /*x*/ </script> // a=b "q" \\ end'
HOSTILE_SELECTOR = '#name[data-note="]=] /*x*/ </script>"]'
PAGE = "/admin/settings"
FORMS = {
    "general": {
        "path": PAGE,
        "fields": {
            "title": {
                "source": "design.label",
                "mode": "enforced",
                "selector": "#title",
                "label": "Site title",
                "type": "text",
            },
            "smtp_password": {
                "source": "secrets.credentials.smtp_password",
                "mode": "enforced",
                "selector": "#smtp_password",
                "type": "password",
            },
            "admin_email": {
                "source": "users.administrator.email",
                "mode": "seeded",
                "selector": "#admin_email",
                "type": "email",
            },
        },
    },
    "mail": {
        "path": "/admin/mail",
        "fields": {
            "sender": {
                "source": "mail.sender",
                "mode": "enforced",
                "selector": "#sender",
                "type": "email",
            },
        },
    },
}
TITLE_PATH = f"applications.{APPLICATION}.design.label"
SECRET_PATH = f"applications.{APPLICATION}.secrets.credentials.smtp_password"
CONSOLE = "/admin/console/"
ROUTE = f"{CONSOLE}#/demo/clients/"
CLIENT_HASH = "#/demo/clients/9f2c/settings"
REALM_HASH = "#/demo/realm-settings"
ROUTED_FORMS = {
    "client": {
        "path": ROUTE,
        "fields": {
            "redirects": {
                "source": "design.label",
                "mode": "enforced",
                "selector": "#redirects",
                "label": "Redirect URIs",
                "type": "text",
            },
        },
    },
}
CREATED = ["web-app-demo", "web-app-demo-saml"]
RECORD_FORMS = {
    "client": {
        **ROUTED_FORMS["client"],
        "record": {"selector": "#clientId", "source": "clients.created"},
    },
}


def _render(
    selectors: dict,
    catalogue: dict,
    managed: dict | None = None,
    languages: list[str] | None = LANGUAGES,
    application: dict | None = None,
) -> str:
    """Render the renderer the way the injector serves it.

    Args:
        selectors: the selector of each ``sso.<claim>`` field of a profile
            form on every page; empty for a role without.
        catalogue: what ``lookup('i18n_catalogue', ...)`` returns.
        managed: the other forms of the role's ``meta/forms.yml``, if it
            ships one.
        languages: ``services.sso.profile.languages``; ``None`` for a role
            that declares none.
        application: the rendered ``applications.<role>`` the forms resolve against.
    """
    environment = Environment(autoescape=False)  # noqa: S701 - renders JavaScript, not HTML
    environment.filters.update(CoreFilters().filters())
    environment.filters["to_inline_js"] = to_inline_js
    profile = {
        field: {"source": f"sso.{field}", "mode": "enforced", "selector": selector}
        for field, selector in selectors.items()
    }
    declared = {"profile": {"path": "/", "fields": profile}} if profile else {}
    field_locks = {
        "locks": forms.locks(
            APPLICATION, declared | (managed or {}), application or {}, {}, {}
        ),
        "languages": languages,
    }

    def lookup(name: str, *terms: str):
        if name == "field_locks" and terms == (APPLICATION,):
            return field_locks
        if name == "i18n_catalogue" and terms == ("profile_lock", CATALOGUE_FILE):
            return catalogue
        if name == "template" and terms == (CATALOGUE_TEMPLATE,):
            return render(CATALOGUE_TEMPLATE)
        raise AssertionError(f"unexpected lookup({name!r}, {terms!r})")

    def render(path: str) -> str:
        template = environment.from_string(read_text(str(PROJECT_ROOT / path)))
        return template.render(application_id=APPLICATION, lookup=lookup)

    return to_one_liner(render(RENDERER))


class TestRecordGuard(unittest.TestCase):
    def test_only_the_ids_the_deployment_created_reach_the_page(self):
        script = _render(
            {},
            CATALOGUE,
            RECORD_FORMS,
            application={"clients": {"created": CREATED}},
        )

        for client_id in CREATED:
            self.assertIn(to_inline_js(client_id)[1:-1], script)


if __name__ == "__main__":
    unittest.main()
