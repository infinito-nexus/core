# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest

from .fixtures._browser import (
    ALIAS,
    ALIVE,
    LATER_SID,
    MARK,
    NEXT,
    SID,
    SIGNED_IN,
    SWEPT,
    drive,
    logout,
    returns,
    signs_in,
)
from .fixtures._node import NODE


class TestNobodyLearnsTheMarkOfABrowser(unittest.TestCase):
    def test_the_onion_vhost_holds_neither_the_mark_nor_the_session_id(self):
        mark, alias = drive(NODE, SIGNED_IN, MARK, ALIAS)[-2:]
        self.assertRegex(mark, r"^[0-9a-f]{32}$")
        self.assertRegex(alias, r"^[0-9a-f]{65}$")
        self.assertNotIn(mark, alias)

    def test_whoever_knows_the_session_id_gets_another_alias(self):
        first, stranger = drive(
            NODE,
            SIGNED_IN,
            ALIAS,
            'use_browser("stranger")',
            returns("forum", SID),
            ALIAS,
        )[-3::2]
        self.assertRegex(stranger, r"^[0-9a-f]{65}$")
        self.assertNotEqual(stranger[33:], first[33:])

    def test_the_known_half_of_an_alias_opens_nothing(self):
        alias = drive(NODE, SIGNED_IN, ALIAS)[-1]
        for guess in (alias[:33], alias[:33] + "0" * 32, alias[:-1]):
            for state, before in (("alive", ()), ("ended", (logout(SID),))):
                with self.subTest(guess=guess, state=state):
                    self.assertEqual(
                        drive(
                            NODE,
                            SIGNED_IN,
                            *before,
                            'use_browser("stranger")',
                            f'plant(forum, "infinito_sso_session={guess}; Path=/")',
                            "open_app(forum)",
                            NEXT,
                        )[-1],
                        f"{SWEPT} kept",
                    )

    def test_a_second_return_into_the_same_session_keeps_the_alias(self):
        first, second = drive(NODE, SIGNED_IN, ALIAS, returns("forum", SID), ALIAS)[
            -3::2
        ]
        self.assertEqual(first, second)

    def test_the_next_account_of_the_browser_gets_another_alias(self):
        first, second = drive(
            NODE, SIGNED_IN, ALIAS, signs_in(LATER_SID, "forum"), ALIAS
        )[-4::3]
        self.assertRegex(second, r"^[0-9a-f]{65}$")
        self.assertNotEqual(second[:32], first[:32])
        self.assertNotEqual(second[33:], first[33:])

    def test_two_apps_of_one_browser_get_two_lasting_aliases(self):
        first, second, answer = drive(
            NODE,
            SIGNED_IN,
            signs_in(SID, "kanban"),
            ALIAS,
            'value_of(kanban, "infinito_sso_session")',
            "wait(60)",
            NEXT,
        )[-3:]
        self.assertNotEqual(first, second)
        self.assertEqual(answer, ALIVE)

    def test_sign_ins_at_another_address_push_no_alias_out(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                *[
                    step
                    for number in range(8)
                    for step in (
                        f'use_browser("tab {number}")',
                        returns("kanban", SID),
                    )
                ],
                'use_browser("first")',
                NEXT,
            )[-1],
            ALIVE,
        )

    def test_tabs_that_sign_in_together_may_end_with_any_of_their_aliases(self):
        alias = drive(NODE, SIGNED_IN, ALIAS)[-1]
        for tabs in (1, 7):
            with self.subTest(tabs=tabs):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        *[
                            step
                            for number in range(tabs)
                            for step in (
                                "wait(60)",
                                f'use_browser("tab {number}")',
                                returns("forum", SID),
                            )
                        ],
                        'use_browser("the browser of the tabs")',
                        f'plant(forum, "infinito_sso_session={alias}; Path=/")',
                        "open_app(forum)",
                        "wait(3600)",
                        NEXT,
                    )[-1],
                    ALIVE,
                )

    def test_two_returns_at_the_same_moment_both_stay_signed_in(self):
        browsers = ('use_browser("one")', 'use_browser("two")')
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                'two_workers_read("h:")',
                *[
                    step
                    for browser in browsers
                    for step in (browser, returns("forum", SID), "open_app(forum)")
                ],
                "both_have_answered()",
                *[step for browser in browsers for step in (browser, NEXT)],
            )[-2:],
            [ALIVE, ALIVE],
        )

    def test_a_mark_or_an_alias_is_no_session_id(self):
        mark, alias = drive(NODE, SIGNED_IN, MARK, ALIAS)[-2:]
        for guess in (mark, alias, f"m:{mark}", f"a:{alias}", f"s:{SID}", ""):
            with self.subTest(guess=guess):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        'use_browser("stranger")',
                        returns("forum", guess),
                        ALIAS,
                    )[-1],
                    "-",
                )

    def test_a_session_id_or_a_mark_is_no_alias(self):
        mark = drive(NODE, SIGNED_IN, MARK)[-1]
        for guess in (SID, mark, f"s:{SID}", ""):
            with self.subTest(guess=guess):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        'use_browser("stranger")',
                        f'plant(forum, "infinito_sso_session={guess}; Path=/")',
                        "open_app(forum)",
                        NEXT,
                    )[-1],
                    f"{SWEPT} kept",
                )

    def test_only_a_session_id_ends_a_session(self):
        mark, alias = drive(NODE, SIGNED_IN, MARK, ALIAS)[-2:]
        for guess in (mark, alias, ""):
            with self.subTest(guess=guess):
                self.assertEqual(drive(NODE, SIGNED_IN, logout(guess), NEXT)[-1], ALIVE)


if __name__ == "__main__":
    unittest.main()
