# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest

from .fixtures._browser import (
    ALIVE,
    LATER_SID,
    NEXT,
    SID,
    SIGNED_IN,
    SIGNED_OUT,
    SWEPT,
    drive,
    logout,
    lua,
    opens,
    signs_in,
)
from .fixtures._node import LONGEST_SESSION, NODE


class TestTheLifeOfTheWatch(unittest.TestCase):
    ALMOST = f"wait({LONGEST_SESSION - 1})"
    HALF = f"wait({LONGEST_SESSION // 2 + 1})"

    def test_a_session_nobody_used_overnight_does_not_come_back_unwatched(self):
        for seconds in (LONGEST_SESSION, 7 * 86400):
            with self.subTest(seconds=seconds):
                self.assertEqual(
                    drive(NODE, SIGNED_IN, f"wait({seconds})", NEXT)[-1],
                    f"{SWEPT} kept",
                )

    def test_a_logout_empties_the_storage_of_a_page_nobody_opened_for_hours(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, logout(SID), self.ALMOST, NEXT)[-1],
            f"{SWEPT} wiped",
        )

    def test_use_renews_the_watch_while_the_browser_still_signs_in(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                *[self.HALF, opens(LATER_SID), NEXT] * 4,
            )[-1],
            ALIVE,
        )

    def test_a_page_in_the_first_half_of_the_life_sets_no_cookie(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, NEXT, 'answers_with("Set-Cookie")')[-1], "-"
        )

    def test_a_renewed_watch_still_ends_with_the_logout(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                *[self.HALF, opens(LATER_SID), NEXT] * 4,
                logout(LATER_SID),
                NEXT,
            )[-1],
            f"{SWEPT} wiped",
        )

    def test_a_used_session_does_not_outlive_the_cookie_of_the_issuer(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                *[self.HALF, NEXT] * 2,
                signs_in(LATER_SID, "clearnet_forum"),
                logout(LATER_SID),
                NEXT,
            )[-1],
            SIGNED_OUT,
            "the next sign-in starts a new mark that knows nothing of this session",
        )

    def test_the_longest_session_of_keycloak_is_the_life_of_every_identifier(self):
        for place, name in (
            ("issuer", "__Host-infinito_sso_session"),
            ("forum", "infinito_sso_session"),
        ):
            for wait, held in (
                (self.ALMOST, True),
                (f"wait({LONGEST_SESSION})", False),
            ):
                with self.subTest(name=name, held=held):
                    value = drive(
                        NODE, SIGNED_IN, wait, f"value_of({place}, {lua(name)})"
                    )[-1]
                    self.assertEqual(value != "-", held)

    def test_the_memory_forgets_what_nobody_uses(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                "size_of_memory()",
                f"wait({LONGEST_SESSION})",
                "size_of_memory()",
            )[-2:],
            ["4", "0"],
        )


if __name__ == "__main__":
    unittest.main()
