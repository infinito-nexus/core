# covers: utils/env/builder.py utils/env/handlers/infinito/worker/cpu.py
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.env.builder import BuildContext, EnvBuilder
from utils.env.handlers.infinito.worker import cpu as handler

CTX = BuildContext(
    static={},
    static_comments={},
    repo_root=Path("/repo"),
    on_gha=False,
    on_act=False,
)


def _apply(enabled: str, cpus: int) -> str:
    eb = EnvBuilder()
    eb.set("INFINITO_WORKER_ENABLED", enabled)
    with patch.object(
        handler.os, "sched_getaffinity", return_value=set(range(cpus)), create=True
    ):
        handler.apply(eb, CTX)
    return eb.values[handler.KEY]


@patch.dict(os.environ, {handler.KEY: ""})
class TestWorkerCpu(unittest.TestCase):
    def test_a_twenty_thread_host_keeps_two_threads_free(self) -> None:
        self.assertEqual(_apply("true", 20), "18")

    def test_a_queue_job_pinned_to_seventeen_cores_sizes_to_its_pin(self) -> None:
        self.assertEqual(_apply("true", 17), "16")

    def test_a_four_cpu_ci_runner_keeps_every_cpu(self) -> None:
        self.assertEqual(_apply("true", 4), "4")

    def test_a_single_cpu_host_keeps_its_cpu(self) -> None:
        self.assertEqual(_apply("true", 1), "1")

    def test_disabled_workers_run_sequentially(self) -> None:
        self.assertEqual(_apply("false", 20), "1")

    def test_a_host_without_affinity_sizes_to_its_cpu_count(self) -> None:
        eb = EnvBuilder()
        eb.set("INFINITO_WORKER_ENABLED", "true")
        with patch.object(handler, "os", spec=["cpu_count"]) as macos:
            macos.cpu_count.return_value = 10
            handler.apply(eb, CTX)
        self.assertEqual(eb.values[handler.KEY], "9")

    def test_an_explicit_value_wins(self) -> None:
        with patch.dict(os.environ, {handler.KEY: "7"}):
            self.assertEqual(_apply("true", 20), "7")
