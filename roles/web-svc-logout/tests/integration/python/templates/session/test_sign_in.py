# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest

from .fixtures._browser import (
    ALIAS,
    ALIVE,
    LATER_SID,
    MARK_COOKIE,
    NEXT,
    SID,
    SIGNED_IN,
    SWEPT,
    drive,
    keycloak_answers,
    logout,
    logs_out,
    lua,
    opens,
    page,
    signs_in,
)
from .fixtures._node import NODE, ONION

IDENTITY = "KEYCLOAK_IDENTITY=token; Path=/realms/x/; HttpOnly"


class TestOnlyKeycloakOpensASession(unittest.TestCase):
    def test_a_request_without_a_sign_in_leaves_no_entry(self):
        self.assertEqual(
            drive(
                NODE,
                page("forum", "/?code=c&session_state=unknown"),
                page("conductor", "/?sid=unknown"),
                page("conductor", "/"),
                keycloak_answers({"Location": "https://auth.example.test/account"}),
                "size_of_memory()",
                ALIAS,
            )[-2:],
            ["0", "-"],
        )

    def test_an_address_with_a_session_but_without_a_code_returns_from_no_sign_in(
        self,
    ):
        self.assertEqual(
            drive(
                NODE,
                opens(SID),
                'use_browser("second")',
                page("forum", f"/?session_state={SID}"),
                ALIAS,
            )[-1],
            "-",
        )

    def test_a_logout_during_a_sign_in_stays_a_logout(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                'another_worker_ends_after_the_next_read("m:")',
                opens(SID),
                NEXT,
            )[-1],
            f"{SWEPT} wiped",
        )

    def test_a_logout_with_a_made_up_mark_leaves_no_entry(self):
        self.assertEqual(
            drive(
                NODE,
                f'plant(issuer, "{MARK_COOKIE}=made-up; Path=/; Secure")',
                logs_out("POST", "logout/logout-confirm", 200, "x"),
                "size_of_memory()",
            )[-1],
            "0",
        )

    def test_a_browser_that_lost_its_mark_gets_the_one_of_its_session_back(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                signs_in(LATER_SID, "kanban"),
                f"lose(issuer, {lua(MARK_COOKIE)})",
                signs_in(LATER_SID, "kanban"),
                logout(LATER_SID),
                NEXT,
            )[-1],
            f"{SWEPT} wiped",
        )

    def test_an_answer_without_a_sign_in_opens_no_session(self):
        smuggled = f"http://{ONION}/?session_state=smuggled&code=c"
        identity = "KEYCLOAK_IDENTITY=token; Path=/realms/x/"
        for name, location, cookie in (
            ("error for a browser that is signed in", f"{smuggled}&error=e", identity),
            ("return from a logout", smuggled, "KEYCLOAK_IDENTITY=; Max-Age=0"),
            ("redirect without a cookie", smuggled, "OTHER=o"),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(
                        NODE,
                        keycloak_answers({"Location": location, "Set-Cookie": cookie}),
                        "size_of_memory()",
                    )[-1],
                    "0",
                )

    def test_a_session_id_inside_the_redirect_address_of_the_client_is_ignored(self):
        smuggled = opens(f"smuggled&session_state={SID}")
        for sid, expected in (("smuggled", ALIVE), (SID, f"{SWEPT} wiped")):
            with self.subTest(sid=sid):
                self.assertEqual(
                    drive(NODE, SIGNED_IN, smuggled, logout(sid), NEXT)[-1], expected
                )

    def test_a_browser_that_stays_on_the_clearnet_gets_no_mark(self):
        for host in ("forum.example.test:443", "forum.onion.test", "onion.test"):
            for sign in ("?", "#"):
                with self.subTest(host=host, sign=sign):
                    location = f"https://{host}/a.onion{sign}session_state={SID}&code=c"
                    self.assertEqual(
                        drive(
                            NODE,
                            keycloak_answers(
                                {"Location": location, "Set-Cookie": IDENTITY}
                            ),
                            f"value_of(issuer, {lua(MARK_COOKIE)})",
                            "size_of_memory()",
                        )[-2:],
                        ["-", "0"],
                    )

    def test_a_browser_that_has_a_mark_keeps_it_on_the_clearnet(self):
        clearnet = keycloak_answers(
            {
                "Location": f"https://forum.example.test/?session_state={LATER_SID}&code=c",
                "Set-Cookie": IDENTITY,
            }
        )
        self.assertEqual(
            drive(NODE, SIGNED_IN, clearnet, logout(LATER_SID), NEXT)[-1],
            f"{SWEPT} wiped",
        )

    def test_an_onion_address_is_known_in_every_spelling(self):
        for host in (ONION, f"{ONION}:80", ONION.upper()):
            with self.subTest(host=host):
                location = f"http://{host}/?session_state={SID}&code=c"
                self.assertEqual(
                    drive(
                        NODE,
                        keycloak_answers(
                            {"Location": location, "Set-Cookie": IDENTITY}
                        ),
                        "size_of_memory()",
                    )[-1],
                    "2",
                )

    def test_the_cookies_of_keycloak_reach_the_browser(self):
        identity = "KEYCLOAK_IDENTITY=token; Path=/"
        location = f"http://{ONION}/#session_state={SID}&code=c"
        for sent in (identity, ["OTHER=o; Path=/", identity]):
            with self.subTest(sent=sent):
                self.assertEqual(
                    drive(
                        NODE,
                        keycloak_answers({"Location": location, "Set-Cookie": sent}),
                        'value_of(issuer, "KEYCLOAK_IDENTITY")',
                        "size_of_memory()",
                    )[-2:],
                    ["token", "2"],
                )


if __name__ == "__main__":
    unittest.main()
