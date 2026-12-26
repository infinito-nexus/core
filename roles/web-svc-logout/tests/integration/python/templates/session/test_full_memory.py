# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest
from dataclasses import replace

from .fixtures._browser import (
    ALIVE,
    NEXT,
    SID,
    SIGNED_IN,
    SWEPT,
    drive,
    logout,
    logs_out,
    lua,
    opens,
    returns,
    signs_in,
)
from .fixtures._node import NODE


class TestAFullOrRefusedMemory(unittest.TestCase):
    CROWD = 12

    def browsers(self) -> list[tuple[str, str]]:
        return [
            (f'use_browser("visitor {number}")', f"{number:08d}-sid")
            for number in range(self.CROWD)
        ]

    def test_every_session_that_fell_out_is_closed_and_every_other_one_still_ends(self):
        steps = []
        for browser, sid in self.browsers():
            steps += [browser, signs_in(sid, "forum")]
        steps.append("size_of_memory()")
        for browser, sid in self.browsers():
            steps += [browser, logout(sid), NEXT]
        result = drive(replace(NODE, entries=20), *steps)
        answers = result[-2 * self.CROWD + 1 :: 2]
        self.assertEqual(result[-2 * self.CROWD - 1], "20", "the memory must be full")
        self.assertEqual(len(answers), self.CROWD)
        self.assertEqual(set(answers), {f"{SWEPT} kept", f"{SWEPT} wiped"})

    def test_a_full_memory_leaves_a_trace(self):
        steps = [
            step
            for browser, sid in self.browsers()
            for step in (browser, signs_in(sid, "forum"))
        ]
        self.assertRegex(
            drive(replace(NODE, entries=20), *steps, "log_lines()")[-1],
            r"^warn [^|]*full",
        )
        self.assertEqual(drive(NODE, *steps, "log_lines()")[-1], "-")

    def test_a_refused_entry_leaves_a_trace(self):
        for prefix in ("m:", "s:", "h:", "a:"):
            with self.subTest(prefix=prefix):
                self.assertRegex(
                    drive(NODE, f"refuse({lua(prefix)})", SIGNED_IN, "log_lines()")[-1],
                    r"^error .*no memory",
                )

    def test_a_sign_in_the_memory_never_took_is_named_when_it_returns(self):
        for prefix in ("m:", "s:"):
            with self.subTest(prefix=prefix):
                self.assertRegex(
                    drive(NODE, f"refuse({lua(prefix)})", SIGNED_IN, "log_lines()")[-1],
                    r"warn .*without a watch",
                )

    def test_a_refused_alias_asks_for_a_new_sign_in(self):
        self.assertEqual(
            drive(NODE, 'refuse("a:")', SIGNED_IN, NEXT)[-1], f"{SWEPT} kept"
        )

    def test_a_refused_counter_still_leaves_the_sign_in_watched(self):
        self.assertEqual(
            drive(NODE, 'refuse("h:")', SIGNED_IN, logout(SID), NEXT)[-1],
            f"{SWEPT} wiped",
        )

    def test_a_memory_that_refuses_new_entries_still_takes_the_logout(self):
        for ends in (logout(SID), logs_out("POST", "logout/logout-confirm", 200, "x")):
            with self.subTest(ends=ends):
                self.assertEqual(
                    drive(NODE, SIGNED_IN, 'refuse("m:")', ends, NEXT)[-1],
                    f"{SWEPT} wiped",
                )

    def test_a_proxy_that_does_not_declare_the_memory_serves_without_a_watch(self):
        for name, steps in (
            ("before the sign-in", ("undeclare_memory()", SIGNED_IN)),
            ("after the sign-in", (SIGNED_IN, "undeclare_memory()", SIGNED_IN)),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(NODE, *steps, logout(SID), NEXT)[-1],
                    ALIVE,
                    "an older proxy configuration must not break the sign-in",
                )

    def test_a_session_in_use_still_ends_after_its_sign_in_became_the_oldest(self):
        crowd = [
            step
            for browser, sid in self.browsers()
            for step in (browser, signs_in(sid, "forum"), 'use_browser("first")', NEXT)
        ]
        self.assertEqual(
            drive(replace(NODE, entries=20), SIGNED_IN, *crowd, logout(SID), NEXT)[-1],
            f"{SWEPT} wiped",
        )

    def test_nobody_fills_the_memory_with_one_session(self):
        self.assertEqual(
            drive(
                replace(NODE, entries=20),
                SIGNED_IN,
                *[
                    step
                    for number in range(50)
                    for step in (
                        f'use_browser("copy {number}")',
                        returns("forum", SID),
                    )
                ],
                "size_of_memory()",
                "log_lines()",
            )[-2:],
            ["11", "-"],
        )

    def test_nobody_fills_the_memory_with_returns_at_the_same_moment(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                *[
                    step
                    for number in range(20)
                    for step in (
                        'two_workers_read("h:")',
                        f'use_browser("one {number}")',
                        returns("forum", SID),
                        f'use_browser("two {number}")',
                        returns("forum", SID),
                        "both_have_answered()",
                    )
                ],
                "size_of_memory()",
            )[-1],
            "11",
        )

    def test_nobody_fills_the_memory_by_ending_and_opening_one_session(self):
        self.assertEqual(
            drive(
                replace(NODE, entries=20),
                SIGNED_IN,
                *[
                    step
                    for number in range(50)
                    for step in (
                        logout(SID),
                        f'use_browser("copy {number}")',
                        opens(SID),
                    )
                ],
                "size_of_memory()",
                "log_lines()",
            )[-2:],
            ["4", "-"],
        )


if __name__ == "__main__":
    unittest.main()
