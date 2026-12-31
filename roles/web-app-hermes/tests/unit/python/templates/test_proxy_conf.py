# covers: roles/web-app-hermes/** roles/web-app-hermes/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-proxy/templates/location/sso_acl.conf.j2 roles/sys-svc-proxy/templates/location/html.conf.j2
from __future__ import annotations

import re
import unittest

from ._vhost import (
    API_PORT,
    GATE,
    HSTS,
    IDENTITY_STRIPS,
    PLATFORM_POLICY,
    WEBAPP_PORT,
    WHITELIST,
    render_vhost,
)

SANDBOXED = [
    "/assets/webapp-preview.html",
    "/assets/webapp-guest.html",
    "/api/relay/",
]


def locations(
    gated: bool, deployment_mode: str = "compose", tls: bool = True
) -> dict[str, str]:
    """Args:
        gated: whether the single sign-on gate stands in front.
        deployment_mode: the mode `proxy_pass` renders for.
        tls: whether the domain is served over https.

    Returns:
        The body of every rendered location by its matcher.
    """
    text = render_vhost(gated, deployment_mode, tls)
    return dict(re.findall(r"\blocation\s+(\S+)\s*\{((?:[^{}]|\{[^{}]*\})*)\}", text))


class TestProxy(unittest.TestCase):
    def test_the_root_is_the_page_and_the_listed_paths_stay_the_api(self) -> None:
        for gated in (True, False):
            for mode in ("compose", "swarm"):
                with self.subTest(gated=gated, mode=mode):
                    served = locations(gated, mode)
                    self.assertEqual({"/", *WHITELIST, *SANDBOXED}, set(served))
                    for path in ("/", *SANDBOXED):
                        self.assertIn(f"127.0.0.1:{WEBAPP_PORT}", served[path])
                    for path in WHITELIST:
                        self.assertIn(f"127.0.0.1:{API_PORT}", served[path])

    def test_with_keycloak_every_way_to_the_page_passes_the_gate(self) -> None:
        served = locations(gated=True)
        self.assertEqual(
            {"/", *SANDBOXED}, {path for path, body in served.items() if GATE in body}
        )

    def test_no_way_lets_an_identity_of_the_caller_through(self) -> None:
        for gated in (True, False):
            for path, body in locations(gated).items():
                with self.subTest(gated=gated, path=path):
                    self.assertTrue(GATE in body or IDENTITY_STRIPS in body)

    def test_a_preview_keeps_the_sandbox_the_page_puts_it_in(self) -> None:
        served = locations(gated=False)
        self.assertEqual(
            set(SANDBOXED),
            {path for path, body in served.items() if PLATFORM_POLICY not in body},
        )

    def test_no_detour_takes_a_relayed_page_out_of_its_sandbox(self) -> None:
        refused = [
            re.compile(pattern, re.IGNORECASE)
            for pattern in re.findall(
                r'if \(\$request_uri ~\* "([^"]+)"\) \{\s*return 400;',
                locations(gated=False)["/"],
            )
        ]
        for request, expected in {
            "/api/relay/id/..%2f..%2fx": True,
            "/api/relay/id/%2E%2e%2Fx": True,
            "/api/relay/id/..%5cx": True,
            "/api/%72elay/id/../../x": True,
            "/api/fs/read?path=../notes": False,
            "/assets/index..js": False,
        }.items():
            with self.subTest(request=request):
                self.assertEqual(
                    expected, any(pattern.search(request) for pattern in refused)
                )

    def test_a_preview_keeps_the_transport_header_of_the_server(self) -> None:
        header = f'add_header Strict-Transport-Security "{HSTS}" always;'
        for tls in (True, False):
            served = locations(gated=False, tls=tls)
            for path in SANDBOXED:
                with self.subTest(tls=tls, path=path):
                    self.assertEqual(tls, header in served[path])

    def test_a_preview_reaches_no_foreign_host(self) -> None:
        served = locations(gated=False)
        for path in SANDBOXED:
            with self.subTest(path=path):
                policy = re.search(
                    r'add_header Content-Security-Policy "([^"]+)" always;',
                    served[path],
                )
                self.assertIsNotNone(policy)
                directive, *sources = policy.group(1).split()
                self.assertEqual("default-src", directive)
                self.assertLessEqual(
                    set(sources),
                    {"'unsafe-inline'", "'unsafe-eval'", "data:", "blob:"},
                )


if __name__ == "__main__":
    unittest.main()
