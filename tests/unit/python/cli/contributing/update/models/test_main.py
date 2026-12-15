from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import unittest.mock
from datetime import date, timedelta
from pathlib import Path

from cli.contributing.update.models.__main__ import main
from tests.unit.python.utils.update.models._fake import (
    HUB_NETWORKS_HEAD,
    HUB_REPO,
    NEW,
    OLD,
    FakeRoles,
    FakeUpstream,
    as_json,
    hub_url,
    sha,
)
from utils.cache.reset import _reset_cache_for_tests
from utils.models.checks import MAX_AGE_DAYS
from utils.roles.mapping import (
    ROLE_FILE_META_MODELS,
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
)
from utils.storage.constrained import STORE_ROLE
from utils.update.models.files import HUB_API
from utils.update.models.registry import LITELLM_REGISTRY

DAY = date(2026, 12, 14)
CHAT = "svc-ai-chat"
CHAT_MODELS = (
    "---\n"
    "mini:\n"
    "  kind: remote\n"
    "  purpose: chat\n"
    "  version: 5.4.0\n"
    "  requires: {}\n"
    "  rank: {chat: 1}\n"
    "  provider: openai\n"
    "  family: gpt-mini\n"
    "  model: openai/gpt-5.4-mini\n"
    "  alias: openai/gpt-5.4-mini\n"
    "router: # nocheck: unwatched-model the router picks its model itself\n"
    "  kind: remote\n"
    "  purpose: chat\n"
    "  version: 1.0.0\n"
    "  requires: {}\n"
    "  rank: {chat: 2}\n"
    "  provider: openrouter\n"
    "  family: openrouter-auto\n"
    "  model: openai/openrouter/auto\n"
)
STORE_MODELS = (
    "---\n"
    "tiny:\n"
    "  kind: huggingface\n"
    "  purpose: chat\n"
    "  version: 1.0.0\n"
    "  requires: {}\n"
    "  rank: {chat: 1}\n"
    f"  repo: {HUB_REPO}\n"
)
CONFIG = b'{"layers": 2}'
STORE_NETWORKS = (
    HUB_NETWORKS_HEAD + "    tiny.gguf:\n"
    f"      url: {hub_url(OLD, 'tiny.gguf')}\n"
    f'      revision: "{OLD}"\n'
    f'      sha256: "{"a" * 64}"\n'
    '      bytes: "100"\n'
    "    tiny.json:\n"
    f"      url: {hub_url(OLD, 'tiny.json')}\n"
    f'      revision: "{OLD}"\n'
    f'      sha256: "{sha(CONFIG)}"\n'
    f'      bytes: "{len(CONFIG)}"\n'
)


def _registry(*names: str) -> bytes:
    return as_json(
        {name: {"litellm_provider": "openai", "mode": "chat"} for name in names}
    )


class UpdaterCase(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakeRoles().__enter__()
        self.addCleanup(self.fake.__exit__, None, None, None)
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.cache = Path(cache.name)
        offline = unittest.mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("network")
        )
        offline.start()
        self.addCleanup(offline.stop)

    def run_main(
        self, upstream: FakeUpstream, *argv: str, today: date = DAY
    ) -> tuple[int, str]:
        _reset_cache_for_tests()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--cache-dir", str(self.cache), *argv], upstream.get, today)
        return code, output.getvalue()


class TestRemoteRun(UpdaterCase):
    def setUp(self) -> None:
        super().setUp()
        self.fake.write(CHAT, ROLE_FILE_META_MODELS, CHAT_MODELS)

    def test_a_point_release_moves_now_and_a_generation_waits_for_its_own_pr(
        self,
    ) -> None:
        upstream = FakeUpstream(
            {
                LITELLM_REGISTRY: _registry(
                    "gpt-5.4-mini", "gpt-5.5-mini", "gpt-6.0-mini"
                )
            }
        )
        code, output = self.run_main(upstream)
        self.assertEqual(code, 0)
        manifest = self.fake.text(CHAT, ROLE_FILE_META_MODELS)
        self.assertIn(
            "  model: openai/gpt-5.5-mini\n  alias: openai/gpt-5.5-mini\n", manifest
        )
        self.assertNotIn("router", output)
        self.assertEqual(self.run_main(FakeUpstream({}), "--breaking")[0], 0)
        manifest = self.fake.text(CHAT, ROLE_FILE_META_MODELS)
        self.assertIn("  model: openai/gpt-6.0-mini\n", manifest)
        self.assertIn("  model: openai/openrouter/auto\n", manifest)

    def test_the_gate_fails_on_a_pin_left_behind_past_the_window(self) -> None:
        upstream = FakeUpstream(
            {LITELLM_REGISTRY: _registry("gpt-5.4-mini", "gpt-6.0-mini")}
        )
        self.run_main(upstream)
        self.assertIn(
            "openai/gpt-5.4-mini", self.fake.text(CHAT, ROLE_FILE_META_MODELS)
        )
        within = DAY + timedelta(days=MAX_AGE_DAYS)
        self.assertEqual(self.run_main(upstream, "--gate", today=within)[0], 0)
        late = DAY + timedelta(days=MAX_AGE_DAYS + 1)
        code, output = self.run_main(upstream, "--gate", today=late)
        self.assertEqual(code, 1)
        self.assertIn(f"{CHAT}/mini", output)
        self.run_main(upstream, "--breaking")
        self.assertEqual(self.run_main(upstream, "--gate", today=late)[0], 0)

    def test_negative_control_nothing_newer_upstream_stays_green(self) -> None:
        upstream = FakeUpstream({LITELLM_REGISTRY: _registry("gpt-5.4-mini")})
        self.assertEqual(
            self.run_main(upstream), (0, "AI model pins are already up to date.\n")
        )
        late = DAY + timedelta(days=MAX_AGE_DAYS + 1)
        self.assertEqual(self.run_main(upstream, "--gate", today=late)[0], 0)

    def test_a_dry_run_writes_neither_files_nor_cache(self) -> None:
        upstream = FakeUpstream(
            {LITELLM_REGISTRY: _registry("gpt-5.4-mini", "gpt-5.5-mini")}
        )
        self.assertEqual(self.run_main(upstream, "--dry-run")[0], 0)
        self.assertEqual(self.fake.text(CHAT, ROLE_FILE_META_MODELS), CHAT_MODELS)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_a_failed_query_is_reported_and_keeps_the_pin(self) -> None:
        code, output = self.run_main(FakeUpstream({}))
        self.assertEqual(code, 0)
        self.assertIn(f"warning: {CHAT}/mini: upstream query failed", output)
        self.assertEqual(self.fake.text(CHAT, ROLE_FILE_META_MODELS), CHAT_MODELS)


class TestStoreRun(UpdaterCase):
    def test_a_hugging_face_bump_moves_the_files_and_the_store_floor_follows(
        self,
    ) -> None:
        self.fake.write(STORE_ROLE, ROLE_FILE_META_MODELS, STORE_MODELS)
        self.fake.write(STORE_ROLE, ROLE_FILE_META_NETWORKS, STORE_NETWORKS)
        floor = 100 + len(CONFIG)
        self.fake.write(
            STORE_ROLE, ROLE_FILE_META_SERVICES, f"models:\n  min_storage: {floor}\n"
        )
        siblings = [
            {
                "rfilename": "tiny.gguf",
                "size": 1,
                "lfs": {"sha256": "b" * 64, "size": 300},
            },
            {"rfilename": "tiny.json", "size": len(CONFIG)},
        ]
        info = {
            "sha": NEW,
            "lastModified": "2026-12-01T00:00:00Z",
            "siblings": siblings,
        }
        upstream = FakeUpstream(
            {
                HUB_API.format(repo=HUB_REPO): as_json(info),
                hub_url(NEW, "tiny.json"): CONFIG,
            }
        )
        self.assertEqual(self.run_main(upstream)[0], 0)
        networks = self.fake.text(STORE_ROLE, ROLE_FILE_META_NETWORKS)
        self.assertEqual(networks.count(NEW), 4)
        self.assertNotIn(OLD, networks)
        self.assertIn(
            "  version: 1.0.1\n", self.fake.text(STORE_ROLE, ROLE_FILE_META_MODELS)
        )
        self.assertEqual(
            self.run_main(upstream, "--floor"),
            (0, f"roles/{STORE_ROLE}/{ROLE_FILE_META_SERVICES}\n"),
        )
        services = self.fake.text(STORE_ROLE, ROLE_FILE_META_SERVICES)
        self.assertIn(f"min_storage: {300 + len(CONFIG)}\n", services)
        self.assertEqual(self.run_main(upstream, "--floor"), (0, ""))


if __name__ == "__main__":
    unittest.main()
