# covers: roles/svc-ai-ollama/templates/compose.yml.j2 roles/svc-ai-models/tests/unit/python/test_engine_gates.py roles/sys-svc-compose/templates/**
from __future__ import annotations

import importlib
import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

gates = importlib.import_module(
    "roles.svc-ai-models.tests.unit.python.test_engine_gates"
)

COMPOSE = PROJECT_ROOT / "roles" / "svc-ai-ollama" / ROLE_FILE_TEMPL_COMPOSE
BASE = "roles/sys-svc-compose/templates/base.yml.j2"
CORES_ALLOWED = ["sh", "-c", 'ulimit -Sc "$(ulimit -Hc)" && exec "$@"', "sh"]
FAKE_OLLAMA = '#!/bin/sh\necho "$$ $(ulimit -Sc) $(ulimit -Hc) $*"\n'
TIMEOUT_SECONDS = 30


def _started(compose: str) -> tuple[bool, str]:
    """
    Args:
        compose: the text of the role's compose template.

    Returns:
        Whether Ollama replaced the process the container starts, and the
        soft core limit, the hard core limit and the arguments it got, when
        the container's own limits allow core files.
    """
    rendered = gates.render(compose, {}, gates.no_lookup, includes={BASE: "services:"})
    argv = load_yaml_str(rendered)["services"]["ollama"]["entrypoint"]
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "ollama"
        fake.write_text(FAKE_OLLAMA, encoding="utf-8")
        fake.chmod(0o755)
        process = subprocess.Popen(
            [*CORES_ALLOWED, *argv],
            env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"},
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            answer, _ = process.communicate(timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
    pid, _, seen = answer.strip().partition(" ")
    return pid == str(process.pid), seen


class TestOllamaStartCommand(unittest.TestCase):
    def test_ollama_serves_without_core_dumps_as_the_first_process(self) -> None:
        self.assertEqual(_started(read_text(str(COMPOSE))), (True, "0 0 serve"))

    def test_negative_control_without_the_limit_or_exec_ollama_starts_otherwise(
        self,
    ) -> None:
        compose = read_text(str(COMPOSE))
        unlimited = compose.replace("ulimit -c 0 && ", "")
        forked = compose.replace("exec ollama serve", "ollama serve; exit")
        self.assertNotEqual(unlimited, compose)
        self.assertNotEqual(forked, compose)
        inherited = subprocess.check_output(
            ["sh", "-c", "ulimit -Hc"], text=True
        ).strip()
        self.assertEqual(_started(unlimited), (True, f"{inherited} {inherited} serve"))
        self.assertEqual(_started(forked), (False, "0 0 serve"))
