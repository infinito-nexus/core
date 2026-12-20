from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path, PurePosixPath

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

from . import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/svc-ai-litellm/files/python/key_state_filter.py"
NOW = 1_800_000_000.0


def load_script() -> object:
    custom_logger = types.ModuleType("litellm.integrations.custom_logger")
    custom_logger.CustomLogger = type("CustomLogger", (), {})
    stubs = {
        "litellm": types.ModuleType("litellm"),
        "litellm.integrations": types.ModuleType("litellm.integrations"),
        "litellm.integrations.custom_logger": custom_logger,
    }
    with unittest.mock.patch.dict(sys.modules, stubs):
        spec = importlib.util.spec_from_file_location("key_state_filter", SCRIPT_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


MODULE = load_script()


def deployment(env: str | None, order: int | None = None) -> dict:
    params = {"model": "anthropic/claude", "api_key": "resolved"}
    if order is not None:
        params["order"] = order
    info = {"id": f"id-{env}"}
    if env:
        info["key_env"] = env
    return {"model_name": "claude", "litellm_params": params, "model_info": info}


class StateDir:
    def __init__(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "key_state.json"

    def write(
        self,
        keys: dict,
        generated: float = NOW,  # nocheck: clean.default-value -- test fixture, cases override only what they test
        stale_after: int = 3600,  # nocheck: clean.default-value -- test fixture, cases override only what they test
    ) -> None:
        self.path.write_text(
            json.dumps(
                {"generated": generated, "stale_after": stale_after, "keys": keys}
            ),
            encoding="utf-8",
        )

    def close(self) -> None:
        self._dir.cleanup()


def run_filter(state, deployments, now=NOW):  # nocheck: clean.default-value -- fixture
    hook = MODULE.KeyStateFilter(path=str(state.path), clock=lambda: now)
    return asyncio.run(
        hook.async_filter_deployments("claude", deployments, None, request_kwargs={})
    )


class TestKeyStateFilter(unittest.TestCase):
    def setUp(self) -> None:
        self.state = StateDir()
        self.addCleanup(self.state.close)

    def test_a_dead_key_leaves_routing_and_a_live_one_stays(self) -> None:
        self.state.write(
            {
                "K1": {"routable": False, "order": 1},
                "K2": {"routable": True, "order": 2},
            }
        )
        kept = run_filter(self.state, [deployment("K1", 1), deployment("K2", 2)])
        self.assertEqual([d["model_info"]["key_env"] for d in kept], ["K2"])

    def test_todays_rank_replaces_the_deployed_order_without_touching_it(
        self,
    ) -> None:
        self.state.write(
            {"K1": {"routable": True, "order": 2}, "K2": {"routable": True, "order": 1}}
        )
        original = [deployment("K1", 1), deployment("K2", 2)]
        kept = run_filter(self.state, original)
        self.assertEqual(
            {d["model_info"]["key_env"]: d["litellm_params"]["order"] for d in kept},
            {"K1": 2, "K2": 1},
        )
        self.assertEqual(original[0]["litellm_params"]["order"], 1)

    def test_deployments_of_unwatched_keys_pass(self) -> None:
        self.state.write({"K1": {"routable": False, "order": None}})
        local = deployment(None)
        self.assertEqual(run_filter(self.state, [local, deployment("K1")]), [local])

    def test_every_key_dead_leaves_nothing_for_the_fallback_chain(self) -> None:
        self.state.write({"K1": {"routable": False, "order": None}})
        self.assertEqual(run_filter(self.state, [deployment("K1")]), [])

    def test_a_stale_state_changes_nothing(self) -> None:
        self.state.write(
            {"K1": {"routable": False, "order": None}}, generated=NOW - 7200
        )
        deployments = [deployment("K1")]
        self.assertEqual(run_filter(self.state, deployments), deployments)

    def test_a_missing_or_broken_state_changes_nothing(self) -> None:
        deployments = [deployment("K1")]
        self.assertEqual(run_filter(self.state, deployments), deployments)
        self.state.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(run_filter(self.state, deployments), deployments)

    def test_a_rewritten_state_is_picked_up_by_a_running_filter(self) -> None:
        hook = MODULE.KeyStateFilter(path=str(self.state.path), clock=lambda: NOW)
        self.state.write({"K1": {"routable": False, "order": None}})
        first = asyncio.run(
            hook.async_filter_deployments("claude", [deployment("K1")], None)
        )
        self.state.write({"K1": {"routable": True, "order": None}}, generated=NOW + 1)
        stat = self.state.path.stat()
        os.utime(self.state.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        second = asyncio.run(
            hook.async_filter_deployments("claude", [deployment("K1")], None)
        )
        self.assertEqual((len(first), len(second)), (0, 1))

    def test_the_filter_reads_where_the_role_mounts_the_state(self) -> None:
        volumes = load_yaml(
            PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_VOLUMES
        )
        target = volumes["litellm_key_state"]["mounts"][0]["target"]
        self.assertEqual(str(PurePosixPath(MODULE.STATE_PATH).parent), target)


if __name__ == "__main__":
    unittest.main()
