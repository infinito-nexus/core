from __future__ import annotations

import json
import unittest

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.has.domain import has_domain
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.domains.default_primary import default_domain_primary
from utils.domains.unserved import served_domains
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = "roles/web-app-uptime-kuma"
OWN = "web-app-uptime-kuma"
DOMAIN = default_domain_primary()
ONION = "a" * 56 + ".onion"
DOMAINS = {
    OWN: [f"status.{DOMAIN}"],
    "web-app-gitea": [f"git.{DOMAIN}"],
    "web-app-nextcloud": [f"cloud.{ONION}"],
    "web-app-seaweedfs": {"console": f"console.{DOMAIN}"},
    "web-app-yourls": [f"s.{DOMAIN}"],
    "web-svc-cdn": [f"cdn.{DOMAIN}"],
}
WITHOUT_DOMAIN = "web-app-email"
SERVICES = {"web-app-seaweedfs": {"ui": {"enabled": False, "domains": ["console"]}}}
SELF_SIGNED = f"git.{DOMAIN}"
WITH_PROMETHEUS = {"web-app-gitea", "web-app-yourls"}
PROBED = "web-app-gitea"
FRONT_PAGE_CODES = [200, 301]
ADMIN = {
    "username": "administrator",
    "password": "example",
    "email": f"administrator@{DOMAIN}",
}
EMAIL = {
    "host": f"mail.{DOMAIN}",
    "port": "465",
    "tls": True,
    "start_tls": False,
    "auth": False,
    "username": "unused",
    "password": "unused",
    "from": f"no-reply@{DOMAIN}",
}


def tls(domain: str, want: str) -> str | bool:
    scheme = "http" if domain.endswith(".onion") else "https"
    return {
        "enabled": True,
        "mode": "self_signed" if domain == SELF_SIGNED else "letsencrypt",
        "url.base": f"{scheme}://{domain}/",
    }[want]


def design(app: str) -> dict:
    return {
        "name": f"Name of {app}",
        "label": "Example Status",
        "logo": "logo.svg",
        "relative_urls": {"logo": {"svg": "/design/logo.svg"}},
    }


def environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["to_json"] = json.dumps
    env.filters["from_yaml"] = yaml.safe_load
    env.filters["has_domain"] = has_domain
    env.filters["served_domains"] = served_domains
    env.filters["accepted_status_codes"] = lambda _apps, _app, _domain: FRONT_PAGE_CODES
    env.tests["match"] = lambda value, pattern: value.startswith(pattern.lstrip("^"))
    return env


def render(*, gated: bool, public: bool, mail: bool, ca_injected: bool) -> dict:
    """Render the wishes the deploy hands to the app.

    Args:
        gated: whether the proxy signs people in.
        public: whether the status page is open to visitors.
        mail: whether the platform's mail service is on.
        ca_injected: whether the container trusts the platform's own CA.
    """
    env = environment()
    switches = {"services.design.enabled": True, "services.email.enabled": mail}
    answers = {
        "applications": dict,
        "ca_injected": lambda _app: ca_injected,
        "config": lambda app, path: (
            SERVICES.get(app, {}) if path == "services" else switches[path]
        ),
        "design": design,
        "domains": lambda: DOMAINS,
        "prometheus_integration_active": lambda app: app in WITH_PROMETHEUS,
        "roles_with_service": lambda _service: [{"id": PROBED}],
        "template": lambda path: env.get_template(path).render(
            lookup=lookup, application_id=OWN
        ),
        "timeout": lambda seconds: seconds,
        "tls": tls,
    }

    def lookup(name, *terms):
        return answers[name](*terms)

    declared = load_yaml_any(str(PROJECT_ROOT / ROLE / ROLE_FILE_VARS_MAIN))

    def variable(name, last):
        expression = declared[name].replace(last, last.replace(" }}", " | to_json }}"))
        return json.loads(
            env.from_string(expression).render(
                lookup=lookup, CURRENT_PLAY_APPLICATIONS=[*DOMAINS, WITHOUT_DOMAIN]
            )
        )

    return json.loads(
        env.get_template(f"{ROLE}/templates/wishes.json.j2").render(
            lookup=lookup,
            application_id=OWN,
            container_port=3001,
            UPTIME_KUMA_WATCHED_DOMAINS=variable(
                "UPTIME_KUMA_WATCHED_DOMAINS", "{{ watched }}"
            ),
            UPTIME_KUMA_READY_STATUS_CODES=variable(
                "UPTIME_KUMA_READY_STATUS_CODES", "valid_status_codes }}"
            ),
            UPTIME_KUMA_MONITOR={"interval": "60", "retries": "2", "timeout": "30"},
            UPTIME_KUMA_STATUS_PAGE={
                "slug": "default",
                "group": "Apps",
                "public": public,
                "hidden": [WITHOUT_DOMAIN],
            },
            UPTIME_KUMA_GATED=gated,
            UPTIME_KUMA_ADMIN=ADMIN,
            UPTIME_KUMA_EMAIL=EMAIL,
        )
    )


def monitors(*, ca_injected: bool) -> dict[str, dict]:
    wishes = render(gated=True, public=False, mail=True, ca_injected=ca_injected)
    return {monitor["key"]: monitor for monitor in wishes["monitors"]}


class TestWishes(unittest.TestCase):
    def test_every_app_that_serves_a_domain_is_watched_and_nothing_else(self):
        self.assertEqual(
            set(monitors(ca_injected=True)),
            {OWN, "web-app-gitea", "web-app-nextcloud", "web-app-yourls"},
        )

    def test_an_app_prometheus_probes_is_asked_for_its_readiness(self):
        gitea = monitors(ca_injected=True)["web-app-gitea"]
        self.assertEqual(gitea["url"], f"https://git.{DOMAIN}/healthz/ready")
        self.assertLessEqual({"200", "403"}, set(gitea["accepted_statuscodes"]))
        self.assertNotIn("404", gitea["accepted_statuscodes"])

    def test_an_app_prometheus_leaves_out_is_asked_for_its_front_page(self):
        yourls = monitors(ca_injected=True)["web-app-yourls"]
        self.assertEqual(
            (yourls["url"], yourls["accepted_statuscodes"]),
            (f"https://s.{DOMAIN}/", ["200", "301"]),
        )

    def test_an_onion_app_is_asked_over_http(self):
        nextcloud = monitors(ca_injected=True)["web-app-nextcloud"]
        self.assertEqual(nextcloud["url"], f"http://cloud.{ONION}/")

    def test_certificates_go_unchecked_only_where_the_ca_is_unknown_to_the_app(self):
        unchecked = {
            injected: [
                app
                for app, monitor in monitors(ca_injected=injected).items()
                if monitor["ignoreTls"]
            ]
            for injected in (True, False)
        }
        self.assertEqual(unchecked, {True: [], False: ["web-app-gitea"]})

    def test_the_database_never_says_that_nobody_needs_a_password(self):
        stored = [
            render(gated=gated, public=False, mail=True, ca_injected=True)["settings"][
                "disableAuth"
            ]
            for gated in (True, False)
        ]
        self.assertEqual(stored, [False, False])

    def test_no_status_page_exists_where_the_app_would_show_it_to_everybody(self):
        kept = {
            (gated, public): render(
                gated=gated, public=public, mail=True, ca_injected=True
            )["status_page"]
            is not None
            for gated in (True, False)
            for public in (True, False)
        }
        self.assertEqual(
            kept,
            {
                (True, True): True,
                (True, False): True,
                (False, True): True,
                (False, False): False,
            },
        )

    def test_an_outage_is_mailed_only_with_the_mail_service_on(self):
        mailed, silent = (
            render(gated=True, public=False, mail=mail, ca_injected=True)[
                "notification"
            ]
            for mail in (True, False)
        )
        self.assertEqual(
            (mailed["smtpTo"], mailed["smtpSecure"], mailed["smtpPassword"], silent),
            (ADMIN["email"], True, "", None),
        )


if __name__ == "__main__":
    unittest.main()
