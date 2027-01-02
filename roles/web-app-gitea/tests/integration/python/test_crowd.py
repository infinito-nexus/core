# covers: roles/web-app-gitea/tests/e2e/cli/crawlers.py
from __future__ import annotations

import contextlib
import importlib.util
import io
import threading
import time
import unittest
import unittest.mock as mock
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

SCRIPT = PROJECT_ROOT / "roles/web-app-gitea/tests/e2e/cli/crawlers.py"
ENV = {"GITEA_TEST_CA_FILE": "", "ONION_SUFFIX": ".onion"}
PERSON = "Basic YWxpY2U6YWxpY2U="
SHARE = 5
LIMIT = 20
UNLIMITED = float("inf")
UNTOLD = "SKIP: this run does not tell whether a common limit holds"

spec = importlib.util.spec_from_file_location("gitea_crawlers", SCRIPT)
crawlers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crawlers)


class Front(ThreadingHTTPServer):
    """A front proxy whose limits never fill up again.

    Args:
        each: visits one address may make.
        common: visits all addresses may make together.
        sees_addresses: False when every visitor reaches it under one address.
        seconds: how long the application works on a page, one at a time.
    """

    daemon_threads = True
    request_queue_size = 64

    def __init__(
        self,
        each: float,
        common: float,
        sees_addresses: bool = True,
        seconds: float = 0,
    ) -> None:
        super().__init__(("127.0.0.1", 0), Visit)
        self.each = each
        self.common = common
        self.sees_addresses = sees_addresses
        self.seconds = seconds
        self.passed: Counter[str] = Counter()
        self.lock = threading.Lock()
        self.application = threading.Lock()

    def lets_in(self, sender: str) -> bool:
        address = sender if self.sees_addresses else ""
        with self.lock:
            if (
                self.passed[address] >= self.each
                or sum(self.passed.values()) >= self.common
            ):
                return False
            self.passed[address] += 1
            return True


class Visit(BaseHTTPRequestHandler):
    server: Front

    def do_GET(self) -> None:
        signed_in = self.headers.get("Authorization") == PERSON
        let_in = signed_in or self.server.lets_in(self.client_address[0])
        if let_in:
            with self.server.application:
                time.sleep(self.server.seconds)
        self.send_response(200 if let_in else 429)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_: object) -> None:
        return


@contextlib.contextmanager
def site_behind(front: Front) -> Iterator[crawlers.Site]:
    with front, mock.patch.dict("os.environ", ENV):
        threading.Thread(target=front.serve_forever, daemon=True).start()
        try:
            yield crawlers.Site(f"http://127.0.0.1:{front.server_port}")
        finally:
            front.shutdown()


class TestCrowd(unittest.TestCase):
    def _crowd(
        self, front: Front, rate: int = 0, burst: int = LIMIT, share: int = SHARE
    ) -> str:
        rules = {
            "check": {"enabled": False},
            "limit": {
                "pages": {
                    "rate": rate,
                    "burst": burst,
                    "each": {"rate": 0, "burst": share},
                }
            },
            "session": {"cookies": ["i_like_gitea"]},
        }
        said = io.StringIO()
        with site_behind(front) as site, contextlib.redirect_stdout(said):
            crawlers.crowd(site, "/alice/project", (f"Authorization: {PERSON}",), rules)
        return said.getvalue()

    def test_a_common_limit_with_a_share_for_each_address_is_enough(self) -> None:
        self.assertNotIn("SKIP", self._crowd(Front(each=SHARE, common=LIMIT)))

    def test_a_limit_for_each_address_alone_is_not_enough(self) -> None:
        with self.assertRaisesRegex(SystemExit, r"visitors from \d\d addresses pass"):
            self._crowd(Front(each=SHARE, common=UNLIMITED))

    def test_a_common_limit_one_address_can_use_up_is_not_enough(self) -> None:
        with self.assertRaisesRegex(SystemExit, "no address passes more than"):
            self._crowd(Front(each=LIMIT, common=LIMIT))

    def test_a_proxy_that_sees_one_address_tells_nothing_about_the_common_limit(
        self,
    ) -> None:
        front = Front(each=SHARE, common=UNLIMITED, sees_addresses=False)
        self.assertIn(UNTOLD, self._crowd(front))

    def test_a_crowd_the_limit_would_let_in_tells_nothing_about_it(self) -> None:
        front = Front(each=SHARE, common=UNLIMITED)
        self.assertIn(UNTOLD, self._crowd(front, rate=10000))

    def test_pages_that_fill_the_reserve_do_not_count_as_slow_for_the_person(
        self,
    ) -> None:
        front = Front(each=25, common=100, seconds=0.06)
        self.assertNotIn("SKIP", self._crowd(front, burst=100, share=25))

    def test_one_address_goes_over_its_share_of_any_limit(self) -> None:
        with site_behind(Front(each=SHARE, common=LIMIT)) as site:
            for burst, share in ((100, 25), (400, 100), (4000, 1000)):
                with self.subTest(burst=burst):
                    senders = Counter(
                        crawlers.crowd_of(
                            site, {"burst": burst, "each": {"burst": share}}
                        )
                    )
                    self.assertGreater(senders[""], share)
                    self.assertGreater(sum(senders.values()) - senders[""], burst)

    def test_a_name_without_an_ipv4_address_is_not_on_this_host(self) -> None:
        with mock.patch.dict("os.environ", ENV):
            self.assertFalse(crawlers.Site("http://[::1]:9").is_on_this_host())


if __name__ == "__main__":
    unittest.main()
