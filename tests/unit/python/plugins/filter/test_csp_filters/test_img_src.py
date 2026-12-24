# covers: ansible.cfg default.env meta/categories.yml meta/distros.yml roles/**
import copy
import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.csp_filters import FilterModule
from utils.domains.default_primary import default_domain_primary

NODE = "ndck3kzcxbcem2oskbhytxwevvpzwn7j5dj6q36vbijyrnw3rjf2heqd.onion"
PRIMARY = default_domain_primary()
VHOST = f"app1.{PRIMARY}"
PROVIDERS = {
    "design": "web-svc-cdn",
    "matomo": "web-app-matomo",
    "simpleicons": "web-svc-simpleicons",
    "tor": "web-svc-mirror",
}


class TestCspImgSrc(unittest.TestCase):
    def setUp(self):
        self.filter = FilterModule()
        self.domains = {
            app: [f"{app}.{PRIMARY}", f"{app}.{NODE}"]
            for app in ("app1", *PROVIDERS.values())
        }

    def _tokens(self, csp, services, vhost, extra):
        apps = {
            "app1": {
                "csp": copy.deepcopy(csp),
                "services": {name: {"enabled": True} for name in services},
            },
            "svc-net-tor": {"services": {"tor": {"node": NODE}}},
        }
        header = self.filter.build_csp_header(
            apps,
            "app1",
            self.domains,
            "https",
            extra_whitelist=extra,
            domain_primary=PRIMARY,
            vhost_domain=vhost,
        )
        parts = [part.split() for part in header.split(";") if part.strip()]
        found = [part[1:] for part in parts if part[0] == "img-src"]
        self.assertEqual(len(found), 1, header)
        return found[0]

    def test_a_role_that_says_nothing_keeps_the_wide_rule(self):
        for csp in (
            {},
            {"whitelist": {"img-src": ["https://img.example.com"]}},
            {"flags": {"img-src": {"any-origin": True}}},
        ):
            with self.subTest(csp=csp):
                self.assertEqual(
                    self._tokens(csp, services=PROVIDERS, vhost=VHOST, extra=None),
                    ["*", "data:", "blob:"],
                )

    def test_a_flag_that_is_misspelled_or_no_boolean_fails(self):
        for flags in (
            {"any-origin": "false"},
            {"any-origin": 0},
            {"any-origin": None},
            {"any_origin": False},
            {"any-origin": False, "unsafe-inline": True},
        ):
            with (
                self.subTest(flags=flags),
                self.assertRaisesRegex(AnsibleFilterError, "app1.*any-origin"),
            ):
                self._tokens(
                    {"flags": {"img-src": flags}}, services=(), vhost=VHOST, extra=None
                )

    def test_a_narrow_role_gets_only_its_own_origin(self):
        self.assertEqual(
            self._tokens(
                {"flags": {"img-src": {"any-origin": False}}},
                services=(),
                vhost=VHOST,
                extra=None,
            ),
            ["'self'"],
        )

    def test_a_narrow_role_gets_its_whitelist_and_extras(self):
        self.assertEqual(
            self._tokens(
                {
                    "flags": {"img-src": {"any-origin": False}},
                    "whitelist": {"img-src": ["data:"]},
                },
                extra={"img-src": ["https://img.example.com"]},
                services=(),
                vhost=VHOST,
            ),
            ["'self'", "data:", "https://img.example.com"],
        )

    def test_each_enabled_image_provider_is_admitted_alone(self):
        csp = {"flags": {"img-src": {"any-origin": False}}}
        for service, provider in PROVIDERS.items():
            with self.subTest(service=service):
                self.assertEqual(
                    self._tokens(csp, services=[service], vhost=VHOST, extra=None),
                    ["'self'", f"https://{provider}.{PRIMARY}"],
                )

    def test_an_onion_vhost_names_the_onion_providers(self):
        tokens = self._tokens(
            {
                "flags": {"img-src": {"any-origin": False}},
                "whitelist": {"img-src": [f"https://file.{PRIMARY}"]},
            },
            services=PROVIDERS,
            vhost=f"app1.{NODE}",
            extra=None,
        )
        self.assertEqual(
            tokens,
            [
                "'self'",
                *sorted(
                    f"http://{host}.{NODE}" for host in ("file", *PROVIDERS.values())
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()
