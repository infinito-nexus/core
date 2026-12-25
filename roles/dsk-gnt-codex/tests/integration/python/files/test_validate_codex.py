import importlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from . import PROJECT_ROOT

unit = importlib.import_module(
    "roles.dsk-gnt-codex.tests.unit.python.files.test_validate_codex"
)
needs_codex = unit.needs_codex
validator = unit.validator

SOURCE = PROJECT_ROOT / "roles/dsk-gnt-codex/files/python"


class ValidationTests(unittest.TestCase):
    @needs_codex
    def test_native_rejects_legacy_chat_protocol(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            home = Path(directory)
            config = home / ".codex/config.toml"
            config.parent.mkdir()
            config.write_text(
                'model_provider="infinito"\n[model_providers.infinito]\nname="fixture"\nbase_url="http://localhost/v1"\nwire_api="chat"\n'
            )
            environment = dict(
                os.environ, HOME=directory, CODEX_HOME=str(config.parent)
            )
            result = subprocess.run(
                [
                    shutil.which("codex"),
                    "--strict-config",
                    "app-server",
                    "--print-startup-config",
                ],
                cwd=home,
                env=environment,
                capture_output=True,
                check=False,
                timeout=20,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"startup configuration unavailable", result.stderr)

    @needs_codex
    def test_real_cli_accepts_both_modes_and_uses_helper(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            home = Path(directory)
            program = home / "bin/codex-mode"
            program.parent.mkdir()
            shutil.copyfile(SOURCE / "codex_mode.py", program)
            program.chmod(0o755)
            for extension in Path.home().glob(".vscode*/extensions/openai.chatgpt-*"):
                for binary in extension.glob("bin/linux-*/codex"):
                    link = (
                        home
                        / ".vscode-oss/extensions"
                        / extension.name
                        / "bin"
                        / binary.parent.name
                        / "codex"
                    )
                    link.parent.mkdir(parents=True, exist_ok=True)
                    link.symlink_to(binary)
            payload = {
                "gateway_url": "http://127.0.0.1:18081/v1",
                "gateway_key": "fixture-only-key",
                "model": "lmstudio/qwen3-coder",
                "initial_mode": "gateway",
                "reasoning_effort": "medium",
                "subscription_model": "",
                "context_tokens": 32768,
                "auto_compact_tokens": 24576,
                "editor_data_dir": "",
                "helper_path": str(program),
                "credential_timeout_ms": 5000,
                "validation_output_tokens": 512,
            }
            state = home / ".config/infinito/codex.json"
            state.parent.mkdir(parents=True)
            state.write_text(json.dumps({"mode": "abo", "payload": payload}))
            response = MagicMock()
            response.__enter__.return_value.read.return_value = b'{"object":"response","output":[{"type":"message","content":[{"type":"output_text","text":"OK"}]}]}'
            with patch.object(
                validator.urllib.request, "urlopen", return_value=response
            ) as request:
                validator.validate(program, home, 20)
            body = json.loads(request.call_args.args[0].data)
            self.assertEqual(body["model"], payload["model"])
            self.assertEqual(body["reasoning"], {"effort": "medium"})
            self.assertEqual(
                request.call_args.args[0].full_url,
                payload["gateway_url"] + "/responses",
            )
            self.assertEqual(
                json.loads(state.read_text())["mode"],  # nocheck: cache-read
                "abo",
            )
            response.__enter__.return_value.read.return_value = (
                b'{"object":"response","output":[]}'
            )
            with (
                patch.object(
                    validator.urllib.request, "urlopen", return_value=response
                ),
                self.assertRaises(ValueError),
            ):
                validator.validate(program, home, 20)


if __name__ == "__main__":
    unittest.main()
