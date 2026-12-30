# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import unittest
from dataclasses import replace

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_LEGAL

from .fixtures._browser import (
    LATER_SID,
    NEXT,
    SID,
    SIGNED_IN,
    SWEPT,
    drive,
    logout,
    logs_out,
    lua,
    opens,
    page,
    returns,
)
from .fixtures._node import CONSENT, LONGEST_SESSION, NODE, ONION, ONION_NODE


class TestTheCookiesOfTheWatch(unittest.TestCase):
    def test_the_issuer_receives_its_mark_in_a_frame_when_it_can(self):
        for tls, name, site in (
            (True, "__Host-infinito_sso_session", "SameSite=None; Secure"),
            (False, "infinito_sso_session", "SameSite=Lax"),
        ):
            with self.subTest(tls=tls):
                self.assertEqual(
                    drive(
                        replace(NODE, tls=tls),
                        opens(SID),
                        f"terms_of(issuer, {lua(name)})",
                    )[-1],
                    f"Path=/; Max-Age={LONGEST_SESSION}; HttpOnly; {site}",
                )

    def test_a_clearnet_without_tls_ends_the_onion_session_too(self):
        plain = replace(NODE, tls=False)
        for ends in (
            logout(LATER_SID),
            logs_out("POST", "logout/logout-confirm", 200, "x"),
        ):
            with self.subTest(ends=ends):
                self.assertEqual(
                    drive(plain, SIGNED_IN, opens(LATER_SID), ends, NEXT)[-1],
                    f"{SWEPT} wiped",
                )

    def test_the_onion_app_stores_its_alias_without_tls(self):
        self.assertEqual(
            drive(NODE, SIGNED_IN, 'terms_of(forum, "infinito_sso_session")')[-1],
            f"Path=/; Max-Age={LONGEST_SESSION}; HttpOnly; SameSite=Lax",
        )

    def test_the_cookie_that_outlives_the_alias_names_nobody(self):
        first = drive(NODE, SIGNED_IN, 'value_of(forum, "infinito_sso_watched")')[-1]
        self.assertEqual(first, "1")

    def test_the_sweep_takes_every_cookie_of_the_app(self):
        for name, cookie in (
            ("a second one", "remember=me; Path=/"),
            ("one for every vhost of the node", f"zone=u; Domain={ONION_NODE}; Path=/"),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        f'plant(forum, "{cookie}")',
                        logout(SID),
                        NEXT,
                        'names_sent_to(forum, "/")',
                    )[-2:],
                    [f"{SWEPT} wiped", "-"],
                )

    def test_the_answer_to_the_consent_question_survives_the_sweep(self):
        self.assertEqual(
            drive(
                NODE,
                SIGNED_IN,
                f'plant(forum, "{CONSENT}=no; Domain={ONION_NODE}; Path=/")',
                logout(SID),
                NEXT,
                'names_sent_to(forum, "/")',
            )[-2:],
            [f"{SWEPT} wiped", CONSENT],
        )

    def test_the_legal_facts_name_every_cookie_of_the_watch(self):
        role = PROJECT_ROOT / "roles" / "web-svc-logout"
        facts = load_yaml_str(read_text(str(role / ROLE_FILE_META_LEGAL)))
        stored = set()
        for tls in (True, False):
            sent = drive(
                replace(NODE, tls=tls),
                SIGNED_IN,
                'names_sent_to(issuer, "/")',
                'names_sent_to(forum, "/")',
            )[-2:]
            stored |= {name for name in " ".join(sent).split() if "sso" in name}
        self.assertGreater(len(stored), 2)
        self.assertEqual(stored, {entry["name"] for entry in facts["storage"]})

    def test_the_sweep_takes_the_cookies_of_the_folders_it_answers(self):
        for folder in ("/app", "/app/", "/app/page"):
            with self.subTest(folder):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        f'plant(forum, "admin=u; Path={folder}")',
                        logout(SID),
                        page("forum", "/app/page"),
                        'names_sent_to(forum, "/app/page")',
                    )[-2:],
                    [f"302 http://{ONION}/app/page - wiped", "-"],
                )

    def test_the_largest_sweep_fits_into_the_header_of_an_answer(self):
        folders = "/a" * 15
        target = "/" + "a" * (255 - len(folders)) + folders
        jar = [
            f'plant(forum, "{number:03d}{"n" * 40}=v; Path=/")' for number in range(177)
        ]
        swept, size = drive(
            NODE,
            SIGNED_IN,
            *jar,
            logout(SID),
            page("forum", target),
            "size_of_answer()",
        )[-2:]
        self.assertEqual(swept, f"302 http://{ONION}{target} - wiped")
        self.assertLess(int(size), 256 * 1024, "a browser refuses a larger header")

    def test_the_app_never_receives_them(self):
        for name, planted, received in (
            ("last", [], "app=alive"),
            ("in the middle", ["zone=utc"], "app=alive; zone=utc"),
            (
                "beside a similar name",
                ["my_infinito_sso_session=v"],
                "app=alive; my_infinito_sso_session=v",
            ),
        ):
            with self.subTest(name):
                self.assertEqual(
                    drive(
                        NODE,
                        SIGNED_IN,
                        *(f'plant(forum, "{line}; Path=/")' for line in planted),
                        NEXT,
                        "the_app_receives()",
                    )[-1],
                    received,
                )

    def test_a_request_with_nothing_else_reaches_the_app_without_a_cookie(self):
        self.assertEqual(
            drive(
                NODE,
                opens(SID),
                returns("forum", SID),
                NEXT,
                "the_app_receives()",
            )[-1],
            "-",
        )


if __name__ == "__main__":
    unittest.main()
