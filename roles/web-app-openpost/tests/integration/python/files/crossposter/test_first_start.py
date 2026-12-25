from __future__ import annotations

import importlib
import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-openpost/files/python"))

from crossposter import config, openpost, service, web

FakeStore = importlib.import_module(
    "roles.web-app-openpost.tests.unit.python.files.crossposter.test_service"
).FakeStore
ACCOUNTS = [
    {"id": "acc-x", "slug": "x-press", "platform": "x"},
    {"id": "acc-li", "slug": "linkedin-press", "platform": "linkedin"},
]


def status(number: int) -> dict:
    return {
        "id": str(number),
        "uri": f"https://microblog.example/users/press/statuses/{number}",
        "url": f"https://microblog.example/@press/{number}",
        "content": f"<p>Post {number}</p>",
        "visibility": "public",
        "tags": [],
        "media_attachments": [],
    }


class Network(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Answer)
        self.statuses: list[dict] = []
        self.accounts = list(ACCOUNTS)
        self.members = list(ACCOUNTS)
        self.publications: dict[str, dict] = {}
        self.writes: list[tuple[str, dict]] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def read(self, path: str, query: dict[str, str]) -> object:
        if path == "/api/v1/accounts/lookup":
            return {"id": "1"}
        if path == "/api/v1/accounts/1/statuses":
            after = int(query.get("min_id", "0"))
            newest = sorted(self.statuses, key=lambda item: -int(item["id"]))
            return [item for item in newest if int(item["id"]) > after][
                : int(query["limit"])
            ]
        if path == "/api/v1/accounts":
            return self.accounts
        if path == "/api/v1/social-sets":
            return [
                {
                    "name": "Press",
                    "accounts": [
                        {"social_account_id": item["id"], "platform": item["platform"]}
                        for item in self.members
                    ],
                }
            ]
        return self.publications[path.rsplit("/", 1)[-1]]

    def write(self, path: str, body: dict) -> dict:
        self.writes.append((path, body))
        if path == "/api/v1/publications":
            identifier = f"pub-{len(self.publications) + 1}"
            self.publications[identifier] = {
                "id": identifier,
                "revision": 1,
                "status": "draft",
                "renditions": [{"status": "draft"}],
            }
            return self.publications[identifier]
        return {}


class Answer(BaseHTTPRequestHandler):
    def log_message(self, *_arguments: object) -> None:
        return

    def answer(self, body: object) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parts = urllib.parse.urlsplit(self.path)
        self.answer(
            self.server.read(parts.path, dict(urllib.parse.parse_qsl(parts.query)))
        )

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.answer(self.server.write(self.path, json.loads(raw or b"{}")))


class TestFirstStart(unittest.TestCase):
    def setUp(self) -> None:
        self.network = Network()
        threading.Thread(target=self.network.serve_forever, daemon=True).start()
        self.addCleanup(self.network.server_close)
        self.addCleanup(self.network.shutdown)
        self.enterContext(
            patch.object(
                web, "_OPENER", web._opener(lambda _address: False, cross_host=False)
            )
        )
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = FakeStore()

    def crossposter(self, route: dict) -> service.Service:
        secrets = self.folder / "secrets.json"
        secrets.write_text(
            json.dumps(
                {
                    "openpost_token": "op-token",
                    "database_dsn": "postgresql://unused",
                    "routes": {"press": "source-token"},
                }
            )
        )
        loaded = config.parse(
            {
                "openpost": {
                    "base_url": self.network.url,
                    "host": "publish.example",
                    "workspace": "workspace-1",
                },
                "secrets_file": str(secrets),
                "mail": None,
                "heartbeat_file": str(self.folder / "heartbeat"),
                "poll_interval_seconds": 60,
                "opt_out_tag": "nocrosspost",
                "retry": {"max_attempts": 8, "base_seconds": 30, "cap_seconds": 60},
                "tor_suffix": "127.0.0.1",
                "routes": [
                    {
                        "name": "press",
                        "source": {
                            "platform": "mastodon",
                            "base_url": self.network.url,
                            "account": "press",
                        },
                        "filters": {"visibility": ["public"], "media": "any"},
                        "targets": {"accounts": ["x-press", "linkedin-press"]},
                        "attribution": {"default": "{text}"},
                        **route,
                    }
                ],
            }
        )
        client = openpost.OpenPost(
            loaded.openpost.base_url,
            loaded.openpost.host,
            loaded.openpost.token,
            loaded.openpost.workspace,
        )
        return service.Service(loaded, self.database, client)

    def test_the_first_start_writes_nothing_into_openpost(self) -> None:
        self.network.statuses = [status(number) for number in range(1, 60)]
        runner = self.crossposter({"mode": "auto"})
        runner.tick()
        runner.tick()
        self.assertEqual(self.network.writes, [])
        self.assertEqual(self.database.items, [])

    def test_a_route_without_a_mode_leaves_a_new_post_as_unscheduled_draft(
        self,
    ) -> None:
        self.network.statuses = [status(1)]
        runner = self.crossposter({})
        runner.tick()
        self.network.statuses.append(status(2))
        runner.tick()
        runner.tick()
        self.assertEqual(
            [path for path, _ in self.network.writes], ["/api/v1/publications"] * 2
        )
        for _, publication in self.network.writes:
            self.assertEqual(publication["source_text"], "Post 2")
            self.assertNotIn("scheduled_at", publication)
        self.assertEqual({row["state"] for row in self.database.items}, {"drafted"})

    def test_a_social_set_that_lost_its_accounts_loses_no_post(self) -> None:
        self.network.statuses = [status(1)]
        runner = self.crossposter({"targets": {"social_set": "Press"}, "mode": "auto"})
        runner.tick()
        self.network.members = []
        self.network.statuses.append(status(2))
        with self.assertLogs("crossposter", "WARNING") as logged:
            runner.tick()
        self.assertEqual(self.network.writes, [])
        self.assertIn("route press: paused", logged.output[0])
        self.network.members = ACCOUNTS[:1]
        runner.tick()
        self.assertEqual(
            [
                body["source_text"]
                for path, body in self.network.writes
                if path == "/api/v1/publications"
            ],
            ["Post 2"],
        )

    def test_a_route_with_an_account_that_was_never_connected_publishes_nothing(
        self,
    ) -> None:
        self.network.accounts = ACCOUNTS[1:]
        self.network.statuses = [status(1)]
        runner = self.crossposter({"mode": "auto"})
        with self.assertLogs("crossposter", "WARNING") as logged:
            runner.tick()
            self.network.statuses.append(status(2))
            runner.tick()
        self.assertEqual(self.network.writes, [])
        self.assertIn("route press: paused", logged.output[0])
        self.assertIn("x-press", logged.output[0])
        self.network.accounts = list(ACCOUNTS)
        runner.tick()
        self.network.statuses.append(status(3))
        runner.tick()
        self.assertEqual(
            [
                (body["source_text"], body["social_account_ids"])
                for path, body in self.network.writes
                if path == "/api/v1/publications"
            ],
            [("Post 3", ["acc-x"]), ("Post 3", ["acc-li"])],
        )

    def test_an_account_that_leaves_later_does_not_stop_the_other_network(
        self,
    ) -> None:
        self.network.statuses = [status(1)]
        runner = self.crossposter({"mode": "auto"})
        runner.tick()
        self.network.accounts = ACCOUNTS[1:]
        self.network.statuses.append(status(2))
        with self.assertLogs("crossposter", "WARNING") as logged:
            runner.tick()
        self.assertEqual(
            [
                body["social_account_ids"]
                for path, body in self.network.writes
                if path == "/api/v1/publications"
            ],
            [["acc-li"]],
        )
        self.assertIn("the other targets go on", logged.output[0])
