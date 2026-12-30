from __future__ import annotations

import importlib
import shutil
import time
import unittest

helper = importlib.import_module(
    "roles.sys-front-crawlers.tests.integration.python.files._proxy"
)

ALICE = "session=alice"
TOKEN = "token alice"
PASSWORD = "Basic alice"
PAGE = "/alice/project/history"
CLONE = "/alice/project/info/refs?service=git-upload-pack"
BLOCK = {
    "limit": {
        "enabled": True,
        "pages": {"rate": 1, "burst": 4},
        "machines": {"rate": 1, "burst": 4},
        "sign_in": {"rate": 1, "burst": 4},
    },
    "check": {"enabled": False},
    "session": {
        "cookies": ["session"],
        "remember": ["remember"],
        "sign_in": {"path": "/login", "argument": "back"},
        "questions": {
            "cookie": {"path": "/me", "signed_in": [200]},
            "authorization": {"path": "/api/me", "signed_in": [200, 404]},
        },
        "challenge": {"realm": "App", "paths": ["^/[^/]+/[^/]+/info/refs$"]},
    },
    "ways": {
        "open": ["^/assets/"],
        "sign_in": ["^/login$"],
        "machines": ["^/[^/]+/[^/]+/info/refs$"],
        "queries": [{"query": "go-get=1", "path": "^/[^/]+/[^/]+"}],
    },
}


def proxy(check: bool = False, **arguments: object) -> helper.Proxy:
    """
    Args:
        check: whether the application puts the check page before its pages.
        arguments: what else :class:`Proxy` takes.

    Returns:
        A front proxy before an application with the rules of ``BLOCK``.
    """
    rules = helper.rules_of("web-app-x", BLOCK | {"check": {"enabled": check}})
    return helper.Proxy(rules, **{"sessions": (ALICE,), **arguments})


def outcomes(answers: list[helper.Answer]) -> list[str]:
    return [answer.outcome for answer in answers]


def crowd(
    front: helper.Proxy, uri: str, size: int = 20, at: float = 0, **request: str
) -> list[helper.Answer]:
    """
    Args:
        front: the proxy to visit.
        uri: what every visitor asks for.
        size: how many visitors come, each from an address of its own.
        at: seconds on the clock of the proxy.
        request: what else :meth:`Proxy.visit` takes; ``{n}`` in a value
            becomes the number of the visitor.

    Returns:
        One answer per visitor.
    """
    return [
        front.visit(
            uri,
            at,
            address=f"198.51.{number // 250}.{number % 250}",
            **{
                name: text.replace("{n}", str(number)) for name, text in request.items()
            },
        )
        for number in range(size)
    ]


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the code of the proxy")
class TestSignedIn(unittest.TestCase):
    def test_the_common_limit_never_touches_a_signed_in_person(self) -> None:
        with proxy() as front:
            visitors = crowd(front, PAGE, 688)
            alice = [front.visit(PAGE, cookie=ALICE) for _ in range(100)]
        self.assertEqual(outcomes(visitors), ["app"] * 5 + ["busy"] * 683)
        self.assertEqual(set(outcomes(alice)), {"app"})

    def test_an_invented_credential_does_not_count_as_a_sign_in(self) -> None:
        invented = {
            "cookie": {"cookie": "session=forged{n}"},
            "good cookie under a wrong name": {"cookie": "other=alice"},
            "token": {"authorization": "token forged{n}"},
            "wrong token beside a good cookie": {
                "authorization": "token forged{n}",
                "cookie": ALICE,
            },
            "identity header": {"identity": "alice"},
        }
        for name, credential in invented.items():
            with self.subTest(name), proxy() as front:
                answers = crowd(front, PAGE, **credential)
                self.assertEqual(outcomes(answers), ["app"] * 5 + ["busy"] * 15)

    def test_a_token_the_application_accepts_counts_as_a_sign_in(self) -> None:
        for status in (200, 404):
            with self.subTest(status=status), proxy(tokens={TOKEN: status}) as front:
                answers = [front.visit(PAGE, authorization=TOKEN) for _ in range(20)]
                self.assertEqual(set(outcomes(answers)), {"app"})

    def test_a_sign_in_ends_within_a_minute_after_the_application_ended_it(
        self,
    ) -> None:
        with proxy() as front:
            front.visit(PAGE, cookie=ALICE)
            front.sessions.clear()
            answers = crowd(front, PAGE, at=61, cookie=ALICE)
        self.assertEqual(outcomes(answers), ["app"] * 5 + ["busy"] * 15)

    def test_a_fault_of_the_application_signs_nobody_in_and_nobody_out(self) -> None:
        with proxy() as front:
            front.visit(PAGE, cookie=ALICE)
            front.broken = True
            alice = [front.visit(PAGE, at=61, cookie=ALICE) for _ in range(20)]
            others = crowd(front, PAGE, at=61, cookie="session=new{n}")
        self.assertEqual(set(outcomes(alice)), {"app"})
        self.assertEqual(outcomes(others), ["app"] * 5 + ["busy"] * 15)

    def test_the_application_is_asked_once_and_sees_only_the_credential(self) -> None:
        with proxy() as front:
            for _ in range(20):
                front.visit(PAGE, cookie=f"other=1; {ALICE}; more=2")
        self.assertEqual(front.questions, [("/me", ALICE, "")])

    def test_invented_credentials_do_not_flood_the_application(self) -> None:
        for kind, credential in (
            ("cookie", {"cookie": "session=forged{n}"}),
            ("authorization", {"authorization": "Basic forged{n}"}),
        ):
            with self.subTest(kind), proxy() as front:
                crowd(front, PAGE, 1000, **credential)
                self.assertEqual(
                    len(front.questions), 1 + front.rules["questions"][kind]["burst"]
                )

    def test_a_flood_of_invented_credentials_does_not_sign_a_known_person_out(
        self,
    ) -> None:
        with proxy() as front:
            front.visit(PAGE, cookie=ALICE)
            crowd(front, PAGE, 1000, at=61, cookie="session=forged{n}")
            alice = [front.visit(PAGE, at=61, cookie=ALICE) for _ in range(20)]
        self.assertEqual(set(outcomes(alice)), {"app"})

    def test_one_address_cannot_use_up_the_questions_a_new_session_needs(self) -> None:
        with proxy() as front:
            crowd(front, PAGE)
            for number in range(1000):
                front.visit(PAGE, cookie=f"session=forged{number}")
            alice = front.visit(PAGE, address="192.0.2.9", cookie=ALICE)
        self.assertEqual(alice.outcome, "app")

    def test_a_long_cookie_header_is_read_at_once(self) -> None:
        for shape in ("a=1;{}b", "a=1; {}=", "session=x{}", "techaro.lol-anubis-x{}y"):
            with self.subTest(shape), proxy(check=True) as front:
                start = time.monotonic()
                front.visit(PAGE, cookie=shape.format(" " * 30_000))
                self.assertLess(time.monotonic() - start, 1)


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the code of the proxy")
class TestWays(unittest.TestCase):
    def test_each_way_has_a_limit_of_its_own(self) -> None:
        with proxy() as front:
            pages, git, sign_in, assets = (
                crowd(front, uri) for uri in (PAGE, CLONE, "/login", "/assets/app.css")
            )
        limited = ["app"] * 5 + ["busy"] * 15
        self.assertEqual(
            [outcomes(answers) for answers in (pages, git, sign_in)], [limited] * 3
        )
        self.assertEqual(set(outcomes(assets)), {"app"})

    def test_an_address_the_proxy_reads_in_two_ways_is_a_page(self) -> None:
        odd = {
            "/a/b/history%2F..%2Finfo/refs": "/a/b/info/refs",
            "/assets/%2e%2e/a/b/history": "/a/b/history",
            "/a/b/info/refs/../../history": "/a/b/history",
            "/a/b/info/refs%0A": "/a/b/info/refs\n",
        }
        with proxy() as front:
            for uri, path in odd.items():
                with self.subTest(uri):
                    self.assertEqual(front.visit(uri, path=path).way, "pages")

    def test_a_declared_query_counts_only_when_it_stands_alone(self) -> None:
        with proxy() as front:
            ways = [
                front.visit(f"{PAGE}?{query}").way
                for query in (
                    "go-get=1",
                    "go-get=1&page=2",
                    "page=2&go-get=1",
                    "go-get=11",
                )
            ]
            elsewhere = front.visit("/alice?go-get=1").way
            head = front.visit(f"{PAGE}?go-get=1", method="HEAD").way
        self.assertEqual(ways, ["machines", "pages", "pages", "pages"])
        self.assertEqual((elsewhere, head), ("pages", "pages"))

    def test_one_address_leaves_most_of_a_limit_to_the_others(self) -> None:
        neighbours = "2001:0db8:0000:0001:0000:0000:0000:{:04x}"
        for name, address in (
            ("one visitor", lambda _: "203.0.113.7"),
            ("one network of IPv6", neighbours.format),
        ):
            for uri in (PAGE, "/login"):
                with self.subTest(name, uri=uri), proxy() as front:
                    greedy = [
                        front.visit(uri, address=address(number))
                        for number in range(99)
                    ]
                    others = crowd(front, uri, 3)
                    self.assertEqual(outcomes(greedy), ["app"] * 2 + ["busy"] * 97)
                    self.assertEqual(set(outcomes(others)), {"app"})

    def test_the_proxy_forgets_an_address_within_a_minute(self) -> None:
        with proxy(check=True) as front:
            for uri in (PAGE, CLONE, "/login", "/.within.website/"):
                crowd(front, uri, check="200", cookie="session=forged{n}")
            held, later = (
                [name for name in front.kept(at) if bytes((198, 51, 0)) in name]
                for at in (0, 60)
            )
        ways = {name.partition(b":")[0] for name in held}
        self.assertEqual(
            ways, {b"pages", b"machines", b"sign_in", b"check", b"questions"}
        )
        self.assertEqual(later, [])

    def test_a_password_is_never_free_to_guess(self) -> None:
        with proxy(tokens={PASSWORD: 404}) as front:
            guesses = crowd(front, "/assets/x", authorization="Basic forged{n}")
            tokens = crowd(front, "/assets/x", authorization="Bearer forged{n}")
            alice = [
                front.visit("/assets/x", authorization=PASSWORD) for _ in range(20)
            ]
        self.assertEqual(outcomes(guesses), ["app"] * 5 + ["busy"] * 15)
        self.assertEqual(set(outcomes(tokens) + outcomes(alice)), {"app"})

    def test_git_reads_that_it_may_sign_in_when_the_limit_is_full(self) -> None:
        with proxy(tokens={PASSWORD: 404}) as front:
            crowd(front, CLONE)
            first = front.visit(CLONE)
            second = front.visit(CLONE, authorization=PASSWORD)
            wrong = front.visit(CLONE, authorization="Basic forged")
        self.assertEqual((first.status, first.detail), ("401", 'Basic realm="App"'))
        self.assertEqual((second.outcome, wrong.status), ("app", "429"))

    def test_the_limit_opens_again_with_time(self) -> None:
        with proxy() as front:
            before = crowd(front, PAGE, 6)[-1]
            after = front.visit(PAGE, at=int(before.retry_after))
        self.assertEqual(
            (before.outcome, before.status, after.outcome), ("busy", "429", "app")
        )

    def test_a_remembered_person_goes_to_the_sign_in_and_back(self) -> None:
        with proxy() as front:
            answers = [
                front.visit(uri, cookie="remember=alice")
                for uri in (f"{PAGE}?a=1&b=2", "//evil.example/x", "/\\evil.example/x")
            ]
            posted = front.visit(PAGE, cookie="remember=alice", method="POST")
        self.assertEqual(
            [answer.detail for answer in answers],
            [
                "/login?back=%2Falice%2Fproject%2Fhistory%3Fa%3D1%26b%3D2",
                "/login",
                "/login",
            ],
        )
        self.assertEqual(posted.outcome, "app")

    def test_a_remembered_person_with_an_unclear_session_is_not_sent_in_circles(
        self,
    ) -> None:
        with proxy() as front:
            front.broken = True
            unclear = front.visit(PAGE, cookie=f"{ALICE}; remember=alice")
            front.broken = False
            front.sessions.clear()
            refused = front.visit(PAGE, cookie=f"{ALICE}; remember=alice")
        self.assertEqual((unclear.outcome, refused.outcome), ("app", "redirect"))


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the code of the proxy")
class TestBusyPage(unittest.TestCase):
    def _busy(self, uri: str, language: str = "") -> str:
        with proxy() as front:
            crowd(front, PAGE)
            return front.visit(uri, language=language).detail

    def test_the_page_offers_the_sign_in_and_carries_no_foreign_markup(self) -> None:
        page = self._busy('/a/b?x="><script>alert(1)</script>')
        self.assertIn(
            'href="/login?back=%2Fa%2Fb%3Fx%3D%22%3E%3Cscript%3Ealert%281%29%3C%2Fscript%3E"',
            page,
        )
        self.assertNotIn("<script>", page)

    def test_the_page_speaks_the_language_of_the_browser(self) -> None:
        for language, expected in (
            ("ar-EG,en;q=0.5", 'lang="ar" dir="rtl"'),
            ("xx,ar;q=0.5", 'lang="ar" dir="rtl"'),
            ("xx", 'lang="en" dir="ltr"'),
            ("", 'lang="en" dir="ltr"'),
        ):
            with self.subTest(language):
                self.assertIn(expected, self._busy(PAGE, language))


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the code of the proxy")
class TestCheckPage(unittest.TestCase):
    def test_a_visitor_without_a_pass_goes_to_the_check_and_back(self) -> None:
        with proxy(check=True) as front:
            for client, host in (("browser", "app.example"), ("old program", None)):
                with self.subTest(client):
                    answer = front.visit(f"{PAGE}?a=1", host=host)
                    self.assertEqual(
                        (answer.outcome, answer.detail),
                        (
                            "redirect",
                            (
                                "/.within.website/?redir=https%3A%2F%2Fapp.example"
                                "%2Falice%2Fproject%2Fhistory%3Fa%3D1"
                            ),
                        ),
                    )

    def test_the_check_page_sees_its_own_cookies_and_no_credential(self) -> None:
        with proxy(check=True) as front:
            answer = front.visit(
                PAGE,
                cookie="session=forged; techaro.lol-anubis-auth-x=pass; other=1",
                authorization="token forged",
            )
        self.assertIn("Cookie: techaro.lol-anubis-auth-x=pass\r\n", answer.asked)
        self.assertIn("X-Real-IP: 203.0.113.7\r\n", answer.asked)
        self.assertNotIn("forged", answer.asked)

    def test_only_pages_and_only_visitors_meet_the_check(self) -> None:
        with proxy(check=True, tokens={TOKEN: 200}) as front:
            answers = [
                front.visit(PAGE, cookie=ALICE),
                front.visit(PAGE, authorization=TOKEN),
                front.visit("/login"),
                front.visit("/a/b/info/refs?service=git-upload-pack"),
                front.visit("/assets/app.css"),
            ]
        self.assertEqual(outcomes(answers), ["app"] * 5)

    def test_an_invented_sign_in_does_not_get_past_the_check(self) -> None:
        with proxy(check=True) as front:
            answers = [
                front.visit(PAGE, cookie="session=forged"),
                front.visit(PAGE, authorization="token forged"),
                front.visit(PAGE, identity="alice"),
            ]
        self.assertEqual(outcomes(answers), ["redirect"] * 3)

    def test_a_visitor_with_a_pass_still_shares_the_common_limit(self) -> None:
        with proxy(check=True) as front:
            answers = crowd(front, PAGE, check="200")
        self.assertEqual(outcomes(answers), ["app"] * 5 + ["busy"] * 15)

    def test_without_the_check_page_the_common_limit_still_holds(self) -> None:
        for state in ("down", "500"):
            with self.subTest(state), proxy(check=True) as front:
                answers = crowd(front, PAGE, check=state)
                self.assertEqual(outcomes(answers), ["app"] * 5 + ["busy"] * 15)
                self.assertEqual(len(front.logged), 20)

    def test_a_request_the_check_cannot_read_does_not_pass(self) -> None:
        with proxy(check=True) as front:
            answers = [front.visit(PAGE, check=state) for state in ("400", "403")]
        self.assertEqual(outcomes(answers), ["redirect"] * 2)

    def test_the_check_page_has_a_limit_and_its_pictures_have_none(self) -> None:
        page = "/.within.website/?redir=https%3A%2F%2Fapp.example%2Falice%3Fa%3D1"
        with proxy(check=True) as front:
            most = 1 + front.rules["limit"]["check"]["burst"]
            checks = crowd(front, page, most + 20)
            pictures = crowd(front, "/.within.website/x/xess/xess.min.css", most + 20)
        self.assertEqual(outcomes(checks), ["app"] * most + ["busy"] * 20)
        self.assertEqual(set(outcomes(pictures)), {"app"})
        self.assertIn('href="/login?back=%2Falice%3Fa%3D1"', checks[0].detail)
        self.assertIn('href="/login?back=%2Falice%3Fa%3D1"', checks[-1].detail)

    def test_a_detour_over_the_check_page_is_a_page(self) -> None:
        with proxy(check=True) as front:
            answer = front.visit("/.within.website/..%2Falice/a/b", path="/alice/a/b")
        self.assertEqual((answer.outcome, answer.way), ("redirect", "pages"))

    def test_the_check_page_gets_only_the_start_of_a_long_browser_name(self) -> None:
        with proxy(check=True) as front:
            asked = front.visit(PAGE, agent="x" * 31_000).asked
            shown = front.visit("/.within.website/", agent="x" * 31_000).asked
        self.assertIn(f"User-Agent: {'x' * 512}\r\n", asked)
        self.assertEqual(shown, "x" * 512)


if __name__ == "__main__":
    unittest.main()
