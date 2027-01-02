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
    opens,
    page,
    request,
    returns,
    signs_in,
)
from .fixtures._node import NODE, ONION


class TestTheWatchFailsClosed(unittest.TestCase):
    def test_a_restarted_proxy_takes_the_cookies_and_keeps_the_storage(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                "restart_proxy()",
                NEXT,
                'answers_with("Clear-Site-Data")',
                NEXT,
            )[-3:],
            [f"{SWEPT} kept", "-", SIGNED_OUT],
            "nobody logged out, so nothing but the unwatched session may go",
        )

    def test_an_open_page_after_a_restart_keeps_its_storage(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                "restart_proxy()",
                request("forum", "POST", "/posts", {}),
            )[-1],
            "401 - alive kept",
        )

    def test_a_sign_in_after_a_restart_starts_over_and_then_holds(self):
        steps = (SIGNED_IN, "restart_proxy()", opens(LATER_SID))
        self.assertEqual(
            drive(NODE, *steps, returns("forum", LATER_SID))[-1],
            f"302 http://{ONION}/ - kept",
            "the state cookie of the sign-in is gone, so its return can only fail",
        )
        self.assertEqual(
            drive(
                NODE,
                *steps,
                returns("forum", LATER_SID),
                signs_in(LATER_SID, "forum"),
                NEXT,
            )[-1],
            ALIVE,
        )

    def test_a_restart_between_the_answer_and_the_return_leaves_a_trace(self):
        self.assertRegex(
            drive(
                NODE,
                opens(SID),
                "restart_proxy()",
                returns("forum", SID),
                "log_lines()",
            )[-1],
            r"^warn .*without a watch",
        )

    def test_a_foreign_session_id_keeps_the_watch(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                'use_browser("second")',
                opens(FOREIGN_SID),
                'use_browser("first")',
                page("forum", f"/?code=x&session_state={FOREIGN_SID}"),
            )[-1],
            f"302 http://{ONION}/ - kept",
        )

    def test_a_second_session_id_in_the_return_does_not_hide_the_real_one(self):
        self.assertEqual(
            drive(
                NODE,
                'use_browser("second")',
                opens(FOREIGN_SID),
                'use_browser("first")',
                opens(SID),
                page("forum", f"/?code=x&session_state={FOREIGN_SID}&session_state={SID}"),
                logout(SID),
                NEXT,
            )[-1],
            f"{SWEPT} wiped",
        )

    def test_only_a_page_load_returns_from_a_sign_in(self):
        image = request(
            "forum",
            "GET",
            f"/x.png?code=x&session_state={FOREIGN_SID}",
            {"sec_fetch_mode": "no-cors"},
        )
        for name, before, answer, afterwards in (
            ("a signed-in browser", SIGNED_IN, ALIVE, ALIVE),
            ("a new browser", 'use_browser("third")', SIGNED_OUT, SIGNED_OUT),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(
                        NODE,
                        'use_browser("second")',
                        opens(FOREIGN_SID),
                        'use_browser("first")',
                        before,
                        image,
                        logout(FOREIGN_SID),
                        NEXT,
                    )[-3::2],
                    [answer, afterwards],
                )

    def test_the_sweep_stays_on_the_vhost_for_a_double_slash_path(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, logout(SID), page("forum", "//evil.example/"))[-1],
            f"302 http://{ONION}//evil.example/ - wiped",
        )


if __name__ == "__main__":
    unittest.main()
