from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import unittest
import unittest.mock

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/svc-ai-litellm/files/python/probe.py"
PROBES = load_yaml(PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_SERVICES)[
    "litellm"
]["key_watch"]["probes"]
SECRET = "sk-ant-probe-fixture-value"


def load_script() -> object:
    spec = importlib.util.spec_from_file_location("key_probe", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = load_script()


class Provider:
    """
    Args:
        statuses: key value -> HTTP status, or None for an unreachable host.
    """

    def __init__(self, statuses: dict[str, int | None]) -> None:
        self.statuses = statuses
        self.requests: list[tuple[str, dict]] = []

    def fetch(self, url: str, headers: dict, timeout: int) -> int | None:
        self.requests.append((url, headers))
        presented = headers.get("x-api-key") or headers["Authorization"].split()[-1]
        return self.statuses[presented]


def request(*keys: tuple[str, str]) -> dict:
    return {
        "timeout": 5,
        "probes": PROBES,
        "keys": [{"env": env, "provider": provider} for env, provider in keys],
    }


class TestKeyProbe(unittest.TestCase):
    def test_authentication_decides_alive_and_dead_and_nothing_else_flips(
        self,
    ) -> None:
        provider = Provider(
            {"a": 200, "b": 401, "c": 403, "d": 429, "e": 500, "f": None}
        )
        environ = {f"ANTHROPIC_API_KEY_{n}": v for n, v in enumerate("abcdef")}
        verdicts = MODULE.probe(
            request(*((env, "anthropic") for env in environ)), environ, provider.fetch
        )
        self.assertEqual(
            [verdicts[env] for env in environ],
            ["alive", "dead", "dead", "unknown", "unknown", "unknown"],
        )

    def test_each_provider_is_asked_its_own_way(self) -> None:
        provider = Provider({"ant": 200, "oa": 200, "or": 200})
        MODULE.probe(
            request(
                ("ANTHROPIC_API_KEY", "anthropic"),
                ("OPENAI_API_KEY", "openai"),
                ("OPENROUTER_API_KEY", "openrouter"),
            ),
            {
                "ANTHROPIC_API_KEY": "ant",
                "OPENAI_API_KEY": "oa",
                "OPENROUTER_API_KEY": "or",
            },
            provider.fetch,
        )
        by_url = dict(provider.requests)
        anthropic = by_url[PROBES["anthropic"]["url"]]
        self.assertEqual(anthropic["x-api-key"], "ant")
        self.assertIn("anthropic-version", anthropic)
        self.assertEqual(by_url[PROBES["openai"]["url"]]["Authorization"], "Bearer oa")
        self.assertEqual(
            by_url[PROBES["openrouter"]["url"]]["Authorization"], "Bearer or"
        )

    def test_an_empty_variable_is_not_probed(self) -> None:
        provider = Provider({})
        verdicts = MODULE.probe(
            request(("ANTHROPIC_API_KEY_2", "anthropic")), {}, provider.fetch
        )
        self.assertEqual(verdicts, {"ANTHROPIC_API_KEY_2": "unknown"})
        self.assertEqual(provider.requests, [])

    def test_the_output_names_variables_never_keys(self) -> None:
        stdin = io.StringIO(json.dumps(request(("ANTHROPIC_API_KEY", "anthropic"))))
        stdout = io.StringIO()
        with (
            unittest.mock.patch.object(MODULE.sys, "stdin", stdin),
            unittest.mock.patch.dict(MODULE.os.environ, {"ANTHROPIC_API_KEY": SECRET}),
            unittest.mock.patch.object(MODULE, "fetch_status", return_value=401),
            contextlib.redirect_stdout(stdout),
        ):
            self.assertEqual(MODULE.main(), 0)
        self.assertNotIn(SECRET, stdout.getvalue())
        self.assertEqual(json.loads(stdout.getvalue()), {"ANTHROPIC_API_KEY": "dead"})


if __name__ == "__main__":
    unittest.main()
