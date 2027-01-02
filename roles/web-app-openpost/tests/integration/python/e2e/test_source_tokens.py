# covers: roles/web-app-openpost/templates/test.env.j2 roles/web-app-openpost/tests/e2e/cli/openpost/** roles/test-e2e-cli/tasks/run_one.yml
from __future__ import annotations

import base64
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jinja2 import ChainableUndefined, Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.invocations import iter_tasks
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles/web-app-openpost"
CLI = ROLE / "tests/e2e/cli"
RUN_ONE = PROJECT_ROOT / "roles/test-e2e-cli/tasks/run_one.yml"
PRINT_ENVIRONMENT = Path(__file__).parent / "fixtures/print_environment.sh"
TOKENS = {"news": "token-of-the-inventory", "videos": "minted-token"}


def _environment() -> Environment:
    environment = Environment(
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters.update(
        b64encode=lambda value: base64.b64encode(str(value).encode()).decode(),
        bool=bool,
        network_suffix=lambda network: f".{network}",
        to_json=lambda value: json.dumps(value, default=str),
    )
    return environment


def _command(stage: Path) -> str:
    (command,) = (
        task["ansible.builtin.shell"]["cmd"]
        for task in iter_tasks(load_yaml_any(str(RUN_ONE)))
        if "test.env" in str(task.get("ansible.builtin.shell"))
    )
    return (
        _environment()
        .from_string(command)
        .render(
            _cli_stage_dir=stage, _cli_timeout=30, _cli_test_script=PRINT_ENVIRONMENT
        )
    )


class TestSourceTokens(unittest.TestCase):
    def setUp(self) -> None:
        stage = tempfile.TemporaryDirectory()
        self.addCleanup(stage.cleanup)
        self.stage = Path(stage.name)
        settings = (
            _environment()
            .from_string(read_text(str(ROLE / "templates/test.env.j2")))
            .render(
                lookup=lambda *_, **__: "1",
                OPENPOST_CROSSPOSTER=load_yaml(ROLE / ROLE_FILE_META_SERVICES)[
                    "crossposter"
                ],
                OPENPOST_CROSSPOSTER_TOKENS=TOKENS,
                OPENPOST_PROVIDERS_WITHOUT_KEYS=[],
            )
        )
        (self.stage / "test.env").write_text(settings, encoding="utf-8")
        printed = subprocess.run(
            ["bash", "-c", _command(self.stage)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.environment = dict(
            line.split("=", 1) for line in printed.stdout.splitlines() if "=" in line
        )

    def test_no_child_process_finds_a_token(self) -> None:
        self.assertIn("OPENPOST_CROSSPOSTER_DB_USER", self.environment)
        found = [
            name
            for name, value in self.environment.items()
            for token in TOKENS.values()
            if token in value or token in self._decoded(name, value)
        ]
        self.assertEqual(found, [])

    def _decoded(self, name: str, value: str) -> str:
        return base64.b64decode(value).decode() if name.endswith("_B64") else ""

    def test_the_probe_knows_the_token_of_every_route(self) -> None:
        settings = self.environment | {
            name: base64.b64encode(b"[]").decode()
            for name in self.environment
            if name.endswith("_B64") and "TOKENS" not in name
        }
        with (
            patch.dict(os.environ, settings, clear=True),
            patch.object(sys, "path", [str(CLI), *sys.path]),
            patch.dict(sys.modules),
            patch("urllib.request.install_opener"),
        ):
            crossposter = importlib.import_module("openpost.crossposter")
        with patch.object(crossposter, "STAGE", self.stage):
            self.assertEqual(crossposter.source_tokens(), TOKENS)


if __name__ == "__main__":
    unittest.main()
