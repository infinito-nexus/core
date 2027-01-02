# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest

from .fixtures._browser import (
    ALIVE,
    FOREIGN_SID,
    LATER_SID,
    NEXT,
    SID,
    SIGNED_IN,
    SIGNED_OUT,
    SWEPT,
    drive,
    logout,
    logs_out,
    opens,
    page,
    request,
    signs_in,
)
from .fixtures._node import DOMAINS, NODE, ONION, OTHER_APP


class TestOnionSessionEndsWithTheKeycloakSession(unittest.TestCase):
    def test_a_logout_on_the_clearnet_ends_the_onion_session_at_its_next_request(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, logout(SID), NEXT)[-1], f"{SWEPT} wiped"
        )

    def test_the_request_after_the_sweep_reaches_the_app_signed_out(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, logout(SID), NEXT, NEXT)[-1], SIGNED_OUT
        )

    def test_a_logout_ends_the_onion_session_an_earlier_keycloak_session_opened(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, opens(LATER_SID), logout(LATER_SID), NEXT)[-1],
            f"{SWEPT} wiped",
            "Keycloak drops an idle session, the app session lives on",
        )

    def test_a_logout_of_the_earlier_keycloak_session_ends_the_onion_session(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, opens(LATER_SID), logout(SID), NEXT)[-1],
            f"{SWEPT} wiped",
        )

    def test_a_logout_that_frames_no_conductor_ends_the_onion_session(self):
        for name, answer in (
            ("the person confirms", ("POST", "logout/logout-confirm", 200, "x")),
            ("and returns to the app", ("POST", "logout/logout-confirm", 302, "x")),
            ("the app asks for no question", ("GET", "logout?client_id=c", 302, "x")),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(NODE, SIGNED_IN, logs_out(*answer), NEXT)[-1],
                    f"{SWEPT} wiped",
                    "Keycloak frames nothing once its own session has expired",
                )

    def test_a_logout_nobody_confirmed_leaves_the_session_alone(self):
        for name, answer in (
            ("the question is shown", ("GET", "logout", 200, "x")),
            ("a form asks for the question", ("POST", "logout", 200, "x")),
            ("another realm", ("POST", "logout/logout-confirm", 200, "master")),
            ("another realm redirects", ("GET", "logout", 302, "master")),
            ("the language changes", ("GET", "logout/logout-confirm", 200, "x")),
            ("Keycloak refuses", ("POST", "logout/logout-confirm", 400, "x")),
            ("a sign-in is asked for", ("GET", "auth", 302, "x")),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(NODE, SIGNED_IN, logs_out(*answer), NEXT)[-1], ALIVE
                )

    def test_the_sweep_of_one_app_keeps_the_watch_over_the_next(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                signs_in(SID, "kanban"),
                logout(SID),
                NEXT,
                page("kanban", "/board"),
            )[-2:],
            [f"{SWEPT} wiped", f"302 http://{DOMAINS[OTHER_APP][1]}/board - wiped"],
        )

    def test_a_new_sign_in_after_the_logout_stays_signed_in(self):
        self.assertEqual(
            drive(
                NODE, SIGNED_IN, logout(SID), NEXT, signs_in(LATER_SID, "forum"), NEXT
            )[-1],
            ALIVE,
        )

    def test_an_open_page_is_locked_out_until_the_next_page_load(self):
        for name, sent in (
            ("a write", ("POST", "/posts", {"accept": "*/*"})),
            (
                "a write of a script that asks for a page",
                (
                    "POST",
                    "/posts",
                    {"sec_fetch_mode": "same-origin", "accept": "text/html"},
                ),
            ),
            (
                "a script with a token in memory",
                ("GET", "/api", {"authorization": "Bearer t"}),
            ),
            (
                "a script with a token in lower case",
                ("GET", "/api", {"authorization": "bearer t"}),
            ),
            ("a script with the cookie", ("GET", "/api", {"sec_fetch_mode": "cors"})),
            (
                "a script that stays on its origin",
                ("GET", "/api", {"sec_fetch_mode": "same-origin"}),
            ),
            ("an image", ("GET", "/logo.png", {"sec_fetch_mode": "no-cors"})),
            (
                "a websocket that reconnects",
                ("GET", "/live", {"sec_fetch_mode": "websocket"}),
            ),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        logout(SID),
                        *[request("forum", *sent)] * 2,
                        NEXT,
                    )[-3:],
                    ["401 - alive wiped"] * 2 + [f"{SWEPT} wiped"],
                )

    def test_a_page_load_is_swept_when_the_browser_names_it(self):
        for headers in ({"sec_fetch_mode": "navigate"}, {"authorization": "Basic dTp"}):
            with self.subTest(headers=headers):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        logout(SID),
                        request("forum", "GET", "/latest?page=2", headers),
                    )[-1],
                    f"{SWEPT} wiped",
                )

    def test_a_form_sent_after_the_logout_leads_to_the_start_page(self):
        for name, headers in (
            ("the browser names a page load", {"sec_fetch_mode": "navigate"}),
            (
                "the browser takes http for no secure context",
                {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
            ),
        ):
            with self.subTest(name):
                form = request("forum", "POST", "/posts", headers)
                self.assertEqual(
                    drive(NODE, SIGNED_IN, logout(SID), form, form)[-2:],
                    [f"303 http://{ONION}/ - wiped", SIGNED_OUT],
                    "a reload of the answer must not send the form into the same refusal",
                )

    def test_the_sweep_of_the_onion_conductor_reaches_the_vhost(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                logout(SID),
                request("forum", "GET", "/logout", {"sec_fetch_mode": "cors"}),
            )[-1],
            ALIVE,
            "the hook must leave the answer to the location of the sweep",
        )

    def test_no_cache_keeps_the_sweep(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                logout(SID),
                NEXT,
                'answers_with("Cache-Control")',
                'answers_with("Clear-Site-Data")',
            )[-2:],
            ["no-store", '"cache", "storage"'],
        )

    def test_a_head_request_after_the_logout_is_swept_like_a_page(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                logout(SID),
                request("forum", "HEAD", "/latest?page=2", {}),
            )[-1],
            f"{SWEPT} wiped",
        )

    def test_a_new_session_of_keycloak_does_not_revive_an_ended_one(self):
        for ends in (
            logout(LATER_SID),
            logs_out("POST", "logout/logout-confirm", 200, "x"),
        ):
            with self.subTest(ends=ends):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        opens(LATER_SID),
                        ends,
                        opens(FOREIGN_SID),
                        NEXT,
                    )[-1],
                    f"{SWEPT} wiped",
                )

    def test_a_session_keycloak_opens_again_revives_no_old_application_session(self):
        for sid in (SID, LATER_SID):
            with self.subTest(sid=sid):
                self.assertEqual(
                    drive(
                        NODE, SIGNED_IN, opens(LATER_SID), logout(sid), opens(sid), NEXT
                    )[-1],
                    f"{SWEPT} kept",
                )

    def test_a_live_session_is_left_alone(self):
        self.assertEqual(drive(NODE, SIGNED_IN, NEXT)[-1], ALIVE)

    def test_the_logout_of_another_browser_is_left_alone(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                'use_browser("second")',
                signs_in(FOREIGN_SID, "forum"),
                logout(FOREIGN_SID),
                'use_browser("first")',
                NEXT,
            )[-1],
            ALIVE,
        )

    def test_a_browser_without_single_sign_on_is_left_alone(self):
        self.assertEqual(
            drive(NODE, "open_app(forum)", logout(SID), NEXT)[-1],
            ALIVE,
        )


if __name__ == "__main__":
    unittest.main()
