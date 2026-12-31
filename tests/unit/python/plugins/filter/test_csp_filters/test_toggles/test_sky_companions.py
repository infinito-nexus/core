# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
import unittest
import unittest.mock as mock

from plugins.filter import csp_filters
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
)

APP = "web-svc-html"
DESIGN = "web-svc-design"
PRIMARY = "example.org"
ONION = f"{'a' * 56}.onion"
PROVIDERS = {
    "cosmos": "web-app-cst-cosmos",
    "horizon": "web-app-cst-horizon",
    "weather": "web-app-weather",
}
HORIZON_ORIGIN = f"https://horizon.{PRIMARY}"
WEATHER_ORIGIN = f"https://weather.{PRIMARY}"
DESIGNED = {"design": {"enabled": True}}
PAGE = f"html.{PRIMARY}"


def _applications(app_services):
    switches = {key: {"enabled": True, "shared": True} for key in PROVIDERS}
    return {
        DESIGN: {"services": switches},
        APP: {"services": app_services},
        **{
            role: {"services": {key: {"enabled": True, "shared": True}}}
            for key, role in PROVIDERS.items()
        },
    }


def _policy(app_services, vhost):
    """
    Args:
        app_services: the ``services`` map of the designed role.
        vhost: the vhost the header is rendered for.

    Returns:
        ``{directive: [source, ...]}`` of the header.
    """
    apps = _applications(app_services)
    domains = {
        APP: [f"html.{PRIMARY}", f"html.{ONION}"],
        "web-svc-cdn": [f"cdn.{PRIMARY}", f"cdn.{ONION}"],
        **{
            role: [f"{key}.{PRIMARY}", f"{key}.{ONION}"]
            for key, role in PROVIDERS.items()
        },
    }
    registry = build_service_registry_from_applications(apps)
    with mock.patch.object(
        csp_filters, "build_service_registry_from_roles_dir", return_value=registry
    ):
        header = csp_filters.FilterModule().build_csp_header(
            apps, APP, domains, "https", None, None, PRIMARY, vhost
        )
    parts = (part.split() for part in header.split(";") if part.strip())
    return {name: sources for name, *sources in parts}


class TestThePolicyFollowsTheSky(unittest.TestCase):
    def test_a_page_with_the_sky_may_reach_the_landscape_and_the_weather(self):
        policy = _policy(DESIGNED, PAGE)
        self.assertIn(HORIZON_ORIGIN, policy["connect-src"])
        self.assertIn(WEATHER_ORIGIN, policy["connect-src"])

    def test_they_open_no_other_directive(self):
        plain = _policy({**DESIGNED, "cosmos": {"enabled": False}}, PAGE)
        policy = _policy(DESIGNED, PAGE)
        opened = {
            name: sorted(set(sources) - set(plain[name]))
            for name, sources in policy.items()
            if sources != plain[name]
        }
        self.assertEqual(opened, {"connect-src": [HORIZON_ORIGIN, WEATHER_ORIGIN]})

    def test_a_page_without_the_sky_reaches_neither(self):
        for label, services in (
            ("no design", {}),
            ("design off", {"design": {"enabled": False}}),
            ("sky off", {**DESIGNED, "cosmos": {"enabled": False}}),
        ):
            with self.subTest(case=label):
                sources = _policy(services, PAGE)["connect-src"]
                self.assertNotIn(HORIZON_ORIGIN, sources)
                self.assertNotIn(WEATHER_ORIGIN, sources)

    def test_each_switch_closes_its_own_origin(self):
        for key, closed, kept in (
            ("horizon", HORIZON_ORIGIN, WEATHER_ORIGIN),
            ("weather", WEATHER_ORIGIN, HORIZON_ORIGIN),
        ):
            with self.subTest(off=key):
                services = {**DESIGNED, key: {"enabled": False}}
                sources = _policy(services, PAGE)["connect-src"]
                self.assertNotIn(closed, sources)
                self.assertIn(kept, sources)

    def test_the_onion_page_names_neither_service(self):
        policy = _policy(DESIGNED, f"html.{ONION}")
        for host in ("horizon.", "weather."):
            with self.subTest(host=host):
                self.assertEqual(
                    [source for source in policy["connect-src"] if host in source], []
                )


if __name__ == "__main__":
    unittest.main()
