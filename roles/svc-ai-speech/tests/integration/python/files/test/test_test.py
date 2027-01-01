from __future__ import annotations

import email
import importlib
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import repeat
from pathlib import Path
from unittest.mock import patch

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.dotenv import FilterModule
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.modes import COMPOSE
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tls.common import get_path

ROLE = "svc-ai-speech"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
SCRIPT = ROLE_DIR / "tests" / "e2e" / "cli" / "test.sh"
TEST_ENV = ROLE_DIR / "templates" / "test.env.j2"
FIXTURES = Path(__file__).parent / "fixtures"
HARNESS = 'set -ea; . "$1"; set +ea; bash "$2"'

_unit = f"roles.{ROLE}.tests.unit.python"
ROLE_VARS = importlib.import_module(f"{_unit}.test_server").ServiceCase.role_vars
PIPER = importlib.import_module(f"{_unit}.files.test_server").SERVER
_probe = importlib.import_module(f"{_unit}.files.test_probe")
SENTENCE = _probe.PROBE.SENTENCE
RECORDINGS = _probe.PROBE.RECORDINGS
VERDICT_RESERVE_SECONDS = _probe.PROBE.VERDICT_RESERVE_SECONDS
NOTHING_UNDERSTOOD = f"[FAIL] whisper understood none of {RECORDINGS} recordings"


class TestSpokenRoundtrip(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "container").symlink_to(FIXTURES / "container.sh")
        self.speech = _probe.tone(4, 10000, 1)
        self.recording = self.root / "recording.wav"
        self.recording.write_bytes(self.speech)
        self.enterContext(
            patch.dict(os.environ, {"STUB_RECORDING": str(self.recording)})
        )
        voice = self.root / "voice.onnx"
        config = self.root / "voice.onnx.json"
        voice.touch()
        config.touch()
        settings = PIPER.Settings(
            piper=str(FIXTURES / "piper.sh"),
            model=str(voice),
            config=str(config),
            speaker=ROLE_VARS["PIPER_SPEAKER"],
            inference_path=ROLE_VARS["PIPER_INFERENCE_PATH"],
            max_input_chars=ROLE_VARS["PIPER_MAX_INPUT_CHARS"],
            timeout=ROLE_VARS["PIPER_TIMEOUT"],
            tmp_dir=str(self.root),
        )
        self.container = "piper"
        self.granted_seconds = 60
        self.piper_port = self._serve(PIPER.handler(settings, threading.Lock()))
        self.whisper_health = HTTPStatus.OK
        self.whisper_answers = repeat(
            {
                "text": " There are yellow bananas and green apples\n"
                " on the kitchen table.\n"
            }
        )
        self.whisper_port = self._serve(self._whisper())

    def _serve(self, handler: type[BaseHTTPRequestHandler]) -> int:
        handler.log_message = lambda *_args: None
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def _whisper(self) -> type[BaseHTTPRequestHandler]:
        """
        Returns:
            A handler that answers like whisper.cpp's server: a transcript for
            the recording in the field ``file``, an error with status 200 for
            anything else.
        """
        case = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._send(case.whisper_health, {"status": case.whisper_health.phrase})

            def do_POST(self) -> None:
                head = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
                body = self.rfile.read(int(self.headers["Content-Length"]))
                form = email.message_from_bytes(head + body)
                fields = {
                    part.get_param("name", header="content-disposition"): part
                    for part in form.get_payload()
                }
                upload = fields["file"].get_payload(decode=True)
                served = (
                    self.path == ROLE_VARS["SPEECH_INFERENCE_PATH"]
                    and upload == case.speech
                )
                self._send(
                    HTTPStatus.OK,
                    next(case.whisper_answers)
                    if served
                    else {"error": "failed to read"},
                )

            def _send(self, status: HTTPStatus, answer: dict) -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(answer).encode())

        return Handler

    def _test_env(self) -> str:
        services = {"services": load_yaml(str(ROLE_DIR / ROLE_FILE_META_SERVICES))}
        lookups = {
            "config": lambda _role, path: get_path(services, path, None),
            "container_url": lambda _role, _service: (
                f"http://127.0.0.1:{self.whisper_port}"
            ),
            "timeout": lambda seconds: seconds,
        }
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters.update(FilterModule().filters())
        env.globals["lookup"] = lambda name, *terms: lookups[name](*terms)
        return env.from_string(read_text(str(TEST_ENV))).render(
            {
                **ROLE_VARS,
                "CLI_LOCAL_CID": self.container,
                "DEPLOYMENT_MODE": COMPOSE,
                "PIPER_PORT": self.piper_port,
            }
        )

    def _run(self) -> subprocess.CompletedProcess[str]:
        """
        Returns:
            The finished test.sh, started the way test-e2e-cli starts it.
        """
        test_env = self.root / "test.env"
        test_env.write_text(self._test_env(), encoding="utf-8")
        return subprocess.run(
            ["bash", "-c", HARNESS, "harness", str(test_env), str(SCRIPT)],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "CLI_DEADLINE": str(int(time.time()) + self.granted_seconds),
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def _assert_passes(self) -> subprocess.CompletedProcess[str]:
        run = self._run()

        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(
            run.stdout.splitlines()[-1], f"[OK]   whisper heard: {SENTENCE}"
        )
        return run

    def _assert_fails(self, reason: str) -> subprocess.CompletedProcess[str]:
        run = self._run()

        self.assertNotEqual(run.returncode, 0, run.stdout)
        self.assertIn(reason, run.stderr)
        self.assertNotIn("whisper heard", run.stdout)
        return run

    def test_a_sentence_whisper_writes_down_passes(self) -> None:
        self._assert_passes()

    def test_a_misheard_recording_is_spoken_again(self) -> None:
        misheard = SENTENCE.replace("green apples", "three hat bowls")
        self.whisper_answers = iter([{"text": misheard}, {"text": SENTENCE}])

        run = self._assert_passes()

        self.assertIn("[INFO] whisper did not hear green, apples: HTTP 200", run.stdout)

    def test_a_voice_whisper_never_understands_fails(self) -> None:
        self.whisper_answers = repeat({"text": SENTENCE.replace("yellow", "gallow")})

        run = self._assert_fails(NOTHING_UNDERSTOOD)

        self.assertEqual(
            run.stdout.count("[INFO] whisper did not hear yellow: "), RECORDINGS
        )

    def test_a_piper_that_cannot_speak_fails_with_its_reason(self) -> None:
        self.recording.unlink()

        self._assert_fails(
            "[FAIL] piper answered no audio/wav: HTTP 502 application/json: "
            '{"error": {"message": "piper failed with exit code 1: cp: '
        )

    def test_a_silent_recording_fails(self) -> None:
        self.recording.write_bytes(_probe.tone(4, 0, 1))

        self._assert_fails("[FAIL] piper's recording is silent")

    def test_a_piper_that_speaks_an_empty_input_fails(self) -> None:
        with patch.object(PIPER, "parse_request", return_value=("", "wav")):
            self._assert_fails("[FAIL] piper did not refuse an empty input: HTTP 200")

    def test_an_error_whisper_answers_with_status_200_fails(self) -> None:
        self.whisper_answers = repeat({"error": "failed to process audio"})

        run = self._assert_fails(NOTHING_UNDERSTOOD)

        self.assertIn('HTTP 200 application/json: {"error": "failed to', run.stdout)

    def test_a_whisper_that_never_gets_ready_fails_before_the_harness_kills(
        self,
    ) -> None:
        self.whisper_health = HTTPStatus.SERVICE_UNAVAILABLE
        self.granted_seconds = VERDICT_RESERVE_SECONDS
        killed_at = time.time() + self.granted_seconds

        self._assert_fails("[FAIL] whisper never became healthy: HTTP 503")
        self.assertLess(time.time(), killed_at)

    def test_an_unresolved_container_fails(self) -> None:
        self.container = ""

        self._assert_fails("the container of the piper server was not resolved")


if __name__ == "__main__":
    unittest.main()
