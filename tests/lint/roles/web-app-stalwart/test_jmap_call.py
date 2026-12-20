from __future__ import annotations

import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASK = PROJECT_ROOT / "roles" / "web-app-stalwart" / "tasks" / "jmap_call.yml"
CLIENT_FACT = "stalwart_jmap_url"

OIDC_DISCOVERY_RETRY_FOR = 30
OIDC_HTTP_TIMEOUT = 30
OIDC_REQUESTS_PER_DISCOVERY = 2
OIDC_RELOAD_WORST_CASE = (
    OIDC_DISCOVERY_RETRY_FOR + OIDC_REQUESTS_PER_DISCOVERY * OIDC_HTTP_TIMEOUT
)


def _tasks() -> list[dict]:
    return load_yaml_any(str(TASK), default_if_missing=[])


def _module(task: dict, name: str) -> dict:
    return task.get(f"ansible.builtin.{name}") or task.get(name) or {}


class TestJmapClientResolvedOncePerRun(unittest.TestCase):
    def test_the_call_reads_only_facts_the_client_sets(self):
        call = next(_module(t, "shell") for t in _tasks() if _module(t, "shell"))
        client = next(t for t in _tasks() if CLIENT_FACT in _module(t, "set_fact"))
        used = set(
            re.findall(r"\b(stalwart_jmap_\w+)", call["cmd"] + call["stdin"])
        ) - {"stalwart_jmap_body"}
        self.assertTrue(used)
        self.assertLessEqual(used, set(_module(client, "set_fact")))


class TestJmapCallOutlastsAReloadWhileTheIssuerIsDown(unittest.TestCase):
    def setUp(self):
        self.task = next(t for t in _tasks() if _module(t, "shell"))

    def _max_time(self) -> int:
        cmd = _module(self.task, "shell")["cmd"]
        return int(re.search(r"\{\{\s*(\d+)\s*\|\s*curl\s*\}\}", cmd).group(1))

    def _task_timeout(self) -> int:
        return int(
            re.search(r"lookup\('timeout',\s*(\d+)\)", self.task["timeout"]).group(1)
        )

    def test_one_attempt_outlasts_the_oidc_discovery_of_a_reload(self):
        self.assertGreater(self._max_time(), OIDC_RELOAD_WORST_CASE)

    def test_one_attempt_fits_inside_the_task_timeout(self):
        self.assertLess(self._max_time(), self._task_timeout())


if __name__ == "__main__":
    unittest.main()
