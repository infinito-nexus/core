# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest

from .fixtures._browser import (
    ALIAS,
    ALIVE,
    FOREIGN_SID,
    MARK,
    NEXT,
    SID,
    SIGNED_IN,
    SIGNED_OUT,
    SWEPT,
    drive,
    logout,
    opens,
    page,
    signs_in,
)
from .fixtures._node import NODE, ONION, ONION_NODE


class TestASiblingThatWasTakenOver(unittest.TestCase):
    TOPIC = "/t/topic/5"

    def plants(self, value: str, path: str) -> str:
        """
        Args:
            value: the cookie the kanban plants for every vhost of the node.
            path: the path it plants the cookie for.
        """
        return f'plant(kanban, "{value}; Domain={ONION_NODE}; Path={path}")'

    def test_it_cannot_give_the_issuer_a_mark(self):
        self.assertEqual(
            drive(
                NODE,
                'use_browser("attacker")',
                opens(FOREIGN_SID),
                MARK,
            )[-1],
            "0" * 31 + "1",
        )
        for name in ("infinito_sso_session", "__Host-infinito_sso_session"):
            for terms in ("Path=/", "Path=/; Secure", "Path=/realms/; Secure"):
                with self.subTest(name=name, terms=terms):
                    planted = f"{name}={'0' * 31}1; Domain=example.test; {terms}"
                    self.assertEqual(
                        drive(
                            NODE,
                            'use_browser("attacker")',
                            opens(FOREIGN_SID),
                            'use_browser("first")',
                            f'plant(clearnet_forum, "{planted}")',
                            SIGNED_IN,
                            logout(FOREIGN_SID),
                            NEXT,
                        )[-1],
                        ALIVE,
                    )

    def test_a_planted_cookie_sweeps_a_page_once(self):
        for value in (
            "infinito_sso_session=dead",
            "infinito_sso_watched=1",
            "=infinito_sso_session=dead",
            "=infinito_sso_watched=1",
        ):
            for path in ("/", "/t", "/t/", "/t/topic", "/t/topic/", self.TOPIC):
                with self.subTest(value=value, path=path):
                    result = drive(
                        NODE,
                        self.plants(value, path),
                        page("forum", self.TOPIC),
                        page("forum", self.TOPIC),
                    )
                    self.assertEqual(
                        result, [f"302 http://{ONION}{self.TOPIC} - kept", SIGNED_OUT]
                    )

    def test_a_cookie_with_a_similar_name_sweeps_nothing(self):
        self.assertEqual(
            drive(
                NODE,
                self.plants("infinito_sso_other=1", "/t"),
                page("forum", self.TOPIC),
            ),
            [SIGNED_OUT],
        )

    def test_a_cookie_the_vhost_planted_itself_sweeps_a_page_once(self):
        for scope in ("", f"Domain={ONION}; "):
            with self.subTest(scope=scope):
                self.assertEqual(
                    drive(
                        NODE,
                        f'plant(forum, "infinito_sso_session=dead; {scope}Path=/t")',
                        *[page("forum", self.TOPIC)] * 2,
                    )[-1],
                    SIGNED_OUT,
                )

    def test_a_path_with_a_semicolon_is_swept_up_to_it(self):
        target = "/t/a;b/c"
        self.assertEqual(
            drive(
                NODE,
                self.plants("infinito_sso_session=dead", "/t"),
                *[page("forum", target)] * 2,
                "names_sent_to(forum, '/t')",
            ),
            [f"302 http://{ONION}{target} - kept", SIGNED_OUT, "-"],
        )

    def test_a_path_too_deep_to_sweep_leads_to_the_start_page(self):
        for name, target in (("deep", "/a" * 17), ("long", "/" + "a" * 256)):
            with self.subTest(name):
                result = drive(
                    NODE,
                    self.plants("infinito_sso_session=dead", "/"),
                    page("forum", target),
                    "size_of_answer()",
                )
                self.assertEqual(result[0], f"302 http://{ONION}/ - kept")
                self.assertLess(int(result[1]), 4096)

    def test_a_deep_page_is_swept_for_each_of_its_folders(self):
        target = "/a" * 16
        self.assertEqual(
            drive(
                NODE,
                self.plants("infinito_sso_session=dead", "/a" * 15),
                *[page("forum", target)] * 2,
            ),
            [f"302 http://{ONION}{target} - kept", SIGNED_OUT],
        )

    def test_a_living_alias_beside_the_real_one_hides_no_logout(self):
        alias = drive(
            NODE,
            'use_browser("attacker")',
            signs_in(FOREIGN_SID, "forum"),
            ALIAS,
        )[-1]
        planted = (
            'use_browser("attacker")',
            signs_in(FOREIGN_SID, "forum"),
            'use_browser("first")',
            SIGNED_IN,
            self.plants(f"infinito_sso_session={alias}", "/latest"),
        )
        self.assertEqual(drive(NODE, *planted, logout(SID), NEXT)[-1], f"{SWEPT} wiped")
        self.assertEqual(drive(NODE, *planted, NEXT)[-1], f"{SWEPT} kept")

    def test_an_unknown_alias_behind_the_real_one_hides_no_logout(self):
        planted = self.plants("infinito_sso_session=dead", "/")
        self.assertEqual(
            drive(NODE, SIGNED_IN, planted, logout(SID), NEXT)[-1], f"{SWEPT} wiped"
        )


if __name__ == "__main__":
    unittest.main()
