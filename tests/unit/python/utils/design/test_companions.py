# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/web-svc-design/vars/main.yml roles/web-svc-html/vars/main.yml
from __future__ import annotations

import unittest

from utils.design.companions import (
    COMPANIONS,
    HORIZON,
    WEATHER,
    companion_roles,
    companions,
)
from utils.design.cosmos import DESIGN_PROVIDER, SERVICE_KEY
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
)
from utils.tls.aligned import RenderedPage

APP = "web-svc-html"
PRIMARY = "example.org"
ONION = f"{'a' * 56}.onion"
PROVIDERS = {
    SERVICE_KEY: "web-app-cst-cosmos",
    HORIZON: "web-app-cst-horizon",
    WEATHER: "web-app-weather",
}
ORIGINS = {
    HORIZON: f"https://horizon.{PRIMARY}",
    WEATHER: f"https://weather.{PRIMARY}",
}


def applications(design=None, app=None, missing=()):
    """
    Args:
        design: ``{service key: enabled}`` of the design role beside the keys
            it switches on by default.
        app: ``{service key: enabled}`` of the designed role.
        missing: the services whose provider role is not placed.

    Returns:
        An applications map with the design role, the designed role and the
        placed provider roles.
    """
    switches = {**dict.fromkeys(PROVIDERS, True), **(design or {})}
    apps = {
        DESIGN_PROVIDER: {
            "services": {
                key: {"enabled": enabled, "shared": True}
                for key, enabled in switches.items()
            }
        },
        APP: {
            "services": {
                key: {"enabled": enabled} for key, enabled in (app or {}).items()
            }
        },
    }
    for key in PROVIDERS.keys() - set(missing):
        apps[PROVIDERS[key]] = {"services": {key: {"enabled": True, "shared": True}}}
    return apps


def roles(apps, application_id):
    return companion_roles(
        apps, application_id, build_service_registry_from_applications(apps)
    )


def reached(apps, vhost, protocol):
    """
    Args:
        apps: an applications map :func:`applications` built.
        vhost: the vhost being rendered.
        protocol: the scheme of the node.

    Returns:
        ``{service key: origin}`` of the companions the page can reach.
    """
    served = {
        APP: [f"html.{PRIMARY}", f"html.{ONION}"],
        PROVIDERS[HORIZON]: [f"horizon.{PRIMARY}", f"horizon.{ONION}"],
        PROVIDERS[WEATHER]: [f"weather.{PRIMARY}", f"weather.{ONION}"],
    }
    found = companions(
        RenderedPage(apps, served, APP, protocol, vhost),
        build_service_registry_from_applications(apps),
        PRIMARY,
    )
    return {key: entry["origin"] for key, entry in found.items()}


class TestTheCompanionsFollowTheSwitchOfTheSky(unittest.TestCase):
    def test_both_stand_behind_a_role_that_has_the_sky(self) -> None:
        self.assertEqual(
            roles(applications(), APP), {key: PROVIDERS[key] for key in COMPANIONS}
        )

    def test_none_stands_behind_a_role_without_the_sky(self) -> None:
        for label, apps in (
            ("the role forbids the sky", applications(app={SERVICE_KEY: False})),
            ("the design role is off", applications(design={SERVICE_KEY: False})),
            ("the sky is not pulled", applications(missing=(SERVICE_KEY,))),
        ):
            with self.subTest(case=label):
                self.assertEqual(roles(apps, APP), {})
                self.assertEqual(reached(apps, "", "https"), {})

    def test_each_one_has_a_switch_of_its_own(self) -> None:
        for off, kept in ((HORIZON, WEATHER), (WEATHER, HORIZON)):
            for label, apps in (
                ("for every role", applications(design={off: False})),
                ("for one role", applications(app={off: False})),
                ("not pulled", applications(missing=(off,))),
            ):
                with self.subTest(off=off, case=label):
                    self.assertEqual(roles(apps, APP), {kept: PROVIDERS[kept]})

    def test_a_library_is_no_companion_of_its_own_page(self) -> None:
        self.assertEqual(
            roles(applications(), PROVIDERS[WEATHER]), {HORIZON: PROVIDERS[HORIZON]}
        )


class TestOnlyAPageTheServicesAnswerGetsThem(unittest.TestCase):
    def test_a_page_on_the_primary_domain_or_below_it(self) -> None:
        for vhost in (PRIMARY, f"html.{PRIMARY}", ""):
            with self.subTest(vhost=vhost):
                self.assertEqual(reached(applications(), vhost, "https"), ORIGINS)

    def test_no_page_on_an_onion_or_a_foreign_domain(self) -> None:
        for vhost in (f"html.{ONION}", "html.example.net", f"html-{PRIMARY}"):
            with self.subTest(vhost=vhost):
                self.assertEqual(reached(applications(), vhost, "https"), {})

    def test_no_page_of_a_node_or_a_role_without_https(self) -> None:
        self.assertEqual(reached(applications(), "", "http"), {})
        apps = applications()
        apps[APP]["server"] = {"tls": {"enabled": False}}
        self.assertEqual(reached(apps, "", "https"), {})

    def test_no_service_that_answers_without_https(self) -> None:
        apps = applications()
        apps[PROVIDERS[WEATHER]]["server"] = {"tls": {"enabled": False}}
        self.assertEqual(reached(apps, "", "https"), {HORIZON: ORIGINS[HORIZON]})


if __name__ == "__main__":
    unittest.main()
