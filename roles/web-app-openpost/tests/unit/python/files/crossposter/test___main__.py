from __future__ import annotations

import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from crossposter import __main__ as cli
from crossposter import service, store, web


class CliFixture:
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        folder = Path(self.directory.name)
        secrets = {
            "openpost_token": "op-token",
            "database_dsn": "postgresql://crossposter@db/openpost",
            "routes": {"press": "source-token"},
        }
        (folder / "crossposter-secrets.json").write_text(json.dumps(secrets))
        self.heartbeat = folder / "heartbeat"
        self.raw = {
            "openpost": {
                "base_url": "http://openpost:8080",
                "host": "publish.example",
                "workspace": "workspace-1",
            },
            "secrets_file": str(folder / "crossposter-secrets.json"),
            "mail": None,
            "heartbeat_file": str(self.heartbeat),
            "poll_interval_seconds": 60,
            "opt_out_tag": "nocrosspost",
            "retry": {"max_attempts": 8, "base_seconds": 30, "cap_seconds": 3600},
            "notify": {"recipients": []},
            "tor_suffix": ".onion",
            "routes": [],
        }
        self.config = folder / "crossposter.json"
        self.write()

    def tearDown(self) -> None:
        self.directory.cleanup()

    def write(self) -> None:
        self.config.write_text(json.dumps(self.raw))


class TestHealth(CliFixture, unittest.TestCase):
    def test_a_fresh_active_heartbeat_is_healthy(self) -> None:
        self.heartbeat.write_text(f"{time.time():.0f} active\n")
        self.assertEqual(cli.command_health(str(self.config)), 0)

    def test_a_standby_instance_is_healthy(self) -> None:
        self.heartbeat.write_text(f"{time.time():.0f} standby\n")
        self.assertEqual(cli.command_health(str(self.config)), 0)

    def test_a_stale_heartbeat_is_unhealthy(self) -> None:
        self.heartbeat.write_text(f"{time.time() - 600:.0f} active\n")
        self.assertEqual(cli.command_health(str(self.config)), 1)

    def test_a_missing_heartbeat_is_unhealthy(self) -> None:
        self.assertEqual(cli.command_health(str(self.config)), 1)

    def test_a_waiting_instance_stays_healthy_while_its_configuration_is_incomplete(
        self,
    ) -> None:
        self.raw["routes"] = [{"name": "press", "source": {"platform": "mastodon"}}]
        self.write()
        self.heartbeat.write_text(f"{time.time():.0f} waiting\n")
        self.assertEqual(cli.command_health(str(self.config)), 0)

    def test_waiting_for_provisioning_stays_healthy(self) -> None:
        pause = cli.wait_for_configuration(str(self.config), ValueError("no token yet"))
        self.assertEqual(pause, 60)
        written = self.heartbeat.read_text()  # nocheck: cache-read
        self.assertTrue(written.strip().endswith("waiting"))
        self.assertEqual(cli.command_health(str(self.config)), 0)


def route(platform: str, targets: dict) -> dict:
    return {
        "name": "press",
        "source": {
            "platform": platform,
            "base_url": "https://microblog.example",
            "account": "press",
        },
        "filters": {"visibility": ["public"], "media": "any"},
        "targets": targets,
        "mode": "review",
        "attribution": {"default": "{text}"},
    }


def nothing_connected(*_request: object) -> web.Response:
    return web.Response(200, {}, b"[]")


class SocialSets:
    def __init__(self, platforms: list[str]) -> None:
        self.accounts = [
            {
                "id": f"acc-{platform}",
                "slug": f"{platform}-press",
                "social_account_id": f"acc-{platform}",
                "platform": platform,
            }
            for platform in platforms
        ]

    def __call__(self, _method: str, url: str, *_request: object) -> web.Response:
        sets = [{"name": "Commercial", "accounts": self.accounts}]
        body = sets if "/social-sets" in url else self.accounts
        return web.Response(200, {}, json.dumps(body).encode())


class TestRun(CliFixture, unittest.TestCase):
    def test_a_route_without_its_target_does_not_stop_the_service(self) -> None:
        self.raw["routes"] = [route("mastodon", {"social_set": "Commercial"})]
        self.write()
        started: list[list[str]] = []
        with (
            patch.object(store, "Store", lambda _dsn: None),
            patch.object(
                service.Service,
                "run_forever",
                lambda running: started.append(list(running.routes)),
            ),
            patch.object(web, "request", nothing_connected),
            patch.object(
                cli.time, "sleep", side_effect=AssertionError("the service waits")
            ),
        ):
            self.assertEqual(cli.command_run(str(self.config)), 0)
        self.assertEqual(started, [["press"]])


class TestValidate(CliFixture, unittest.TestCase):
    def test_a_missing_target_fails_the_deploy_and_names_the_route(self) -> None:
        self.raw["routes"] = [route("mastodon", {"social_set": "Commercial"})]
        self.write()
        errors = io.StringIO()
        with (
            patch.object(web, "request", nothing_connected),
            contextlib.redirect_stderr(errors),
        ):
            self.assertEqual(cli.command_validate(str(self.config)), 2)
        self.assertIn("route 'press': targets", errors.getvalue())

    def test_a_social_set_editors_changed_does_not_stop_the_deploy(self) -> None:
        self.raw["routes"] = [route("mastodon", {"social_set": "Commercial"})]
        self.write()
        for platforms, named in (([], "Commercial"), (["x", "discord"], "discord")):
            answer = SocialSets(platforms)
            with (
                self.subTest(platforms=platforms),
                patch.object(web, "request", answer),
                contextlib.redirect_stdout(io.StringIO()),
                self.assertLogs("crossposter", "WARNING") as logged,
            ):
                self.assertEqual(cli.command_validate(str(self.config)), 0)
                self.assertIn("route press", logged.output[0])
                self.assertIn(named, logged.output[0])

    def test_an_account_without_text_rules_fails_the_deploy(self) -> None:
        self.raw["routes"] = [route("mastodon", {"accounts": ["discord-press"]})]
        self.write()
        errors = io.StringIO()
        with (
            patch.object(web, "request", SocialSets(["discord"])),
            contextlib.redirect_stderr(errors),
        ):
            self.assertEqual(cli.command_validate(str(self.config)), 2)
        self.assertIn("discord", errors.getvalue())

    def test_an_invalid_route_names_route_and_field(self) -> None:
        self.raw["routes"] = [route("myspace", {"accounts": ["x-press"]})]
        self.write()
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(cli.command_validate(str(self.config)), 2)
        self.assertIn("route 'press': source.platform", errors.getvalue())

    def test_no_routes_validate_without_asking_openpost(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.command_validate(str(self.config)), 0)
        self.assertIn("0 route(s) valid", output.getvalue())
