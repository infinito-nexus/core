from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
import types
import unittest
from unittest.mock import patch

from utils.domains.default_primary import default_domain_primary

from . import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/svc-ai-litellm/files/python/sitecustomize.py"
ADDRESS = f"platformadmin@{default_domain_primary()}"
KEPT = 40
LIMIT = {"LITELLM_LOG_REQUEST_LENGTH": str(KEPT)}
DOCKER_LINE_BYTES = 16 * 1024
LITELLM_TEXT_LENGTH = 4096
VISITOR = "203.0.113.9"


def fake_email_validator() -> types.ModuleType:
    """Build the slice of email-validator 2.3 the gateway's SSO path runs.

    Returns:
        a module whose ``validate`` rejects a special-use domain the way
        ``email_validator.syntax.validate_email_domain_name`` does.
    """
    module = types.ModuleType("email_validator")
    module.SPECIAL_USE_DOMAIN_NAMES = [
        "arpa",
        "invalid",
        "local",
        "localhost",
        "onion",
        "test",
    ]

    def validate(address: str) -> str:
        domain = address.rsplit("@", 1)[1]
        for name in module.SPECIAL_USE_DOMAIN_NAMES:
            if domain == name or domain.endswith("." + name):
                raise ValueError(
                    "The part after the @-sign is a special-use or reserved name"
                )
        return address

    module.validate = validate
    return module


def start_interpreter(environment: dict[str, str]) -> types.ModuleType:
    """Run the hook as the interpreter does at start, against a fake validator.

    Args:
        environment: the gateway container's environment.

    Returns:
        the email-validator module the hook mutated.
    """
    validator = fake_email_validator()
    with (
        patch.dict(sys.modules, {"email_validator": validator}),
        patch.dict(os.environ, {**LIMIT, **environment}, clear=True),
    ):
        spec = importlib.util.spec_from_file_location("sitecustomize", SCRIPT_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return validator


class HookTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(logging.setLogRecordFactory, logging.getLogRecordFactory())
        for name in ("uvicorn.access", "uvicorn.error"):
            filters = patch.object(logging.getLogger(name), "filters", [])
            filters.start()
            self.addCleanup(filters.stop)


class TestSitecustomize(HookTestCase):
    def test_negative_control_the_validator_refuses_the_ci_admin_address(self) -> None:
        with self.assertRaises(ValueError):
            fake_email_validator().validate(ADDRESS)

    def test_the_platform_tld_lets_the_sso_email_validate(self) -> None:
        validator = start_interpreter({"LITELLM_EMAIL_TLD": "test"})
        self.assertEqual(validator.validate(ADDRESS), ADDRESS)

    def test_only_the_platform_tld_is_admitted(self) -> None:
        validator = start_interpreter({"LITELLM_EMAIL_TLD": "test"})
        self.assertEqual(
            validator.SPECIAL_USE_DOMAIN_NAMES,
            ["arpa", "invalid", "local", "localhost", "onion"],
        )

    def test_a_public_tld_changes_nothing(self) -> None:
        validator = start_interpreter({"LITELLM_EMAIL_TLD": "com"})
        self.assertIn("test", validator.SPECIAL_USE_DOMAIN_NAMES)
        with self.assertRaises(ValueError):
            validator.validate(ADDRESS)

    def test_without_the_variable_the_validator_is_untouched(self) -> None:
        validator = start_interpreter({})
        self.assertIn("test", validator.SPECIAL_USE_DOMAIN_NAMES)


class TestTheRequestLine(HookTestCase):
    def logged(self, name: str, message: str, *arguments: object) -> str:
        """
        Args:
            name: the logger.
            message: the format string of the caller.
            arguments: the values the caller passes along.

        Returns:
            the message as a gateway that has run the hook writes it.
        """
        start_interpreter({})
        with self.assertLogs(name, "INFO") as logs:
            logging.getLogger(name).info(message, *arguments)
        return logs.records[0].getMessage()

    def test_a_request_is_logged_without_its_query(self) -> None:
        self.assertEqual(
            self.logged(
                "uvicorn.access",
                '%s - "%s %s HTTP/%s" %d',
                "203.0.113.9:0",
                "GET",
                "/sso/callback?code=planted&state=planted",
                "1.1",
                401,
            ),
            '203.0.113.9:0 - "GET /sso/callback HTTP/1.1" 401',
        )

    def test_a_web_socket_is_logged_without_its_query(self) -> None:
        self.assertEqual(
            self.logged(
                "uvicorn.error",
                '%s - "WebSocket %s" 403',
                "203.0.113.9:0",
                "/v1/realtime?model=planted",
            ),
            '203.0.113.9:0 - "WebSocket /v1/realtime" 403',
        )

    def test_a_long_path_is_cut(self) -> None:
        self.assertEqual(
            self.logged(
                "uvicorn.error",
                '%s - "WebSocket %s" 403',
                "203.0.113.9:0",
                "/" + "%7C" * 8000,
            ),
            '203.0.113.9:0 - "WebSocket /' + ("%7C" * KEPT)[: KEPT - 1] + '" 403',
        )

    def test_a_dictionary_of_a_visitor_adds_no_field(self) -> None:
        for name in ("{'requester_ip': '198.51.100.66'}", '{"component": "eve"}'):
            with self.subTest(name=name):
                self.assertNotIn(
                    "{",
                    self.logged("LiteLLM Proxy", "sign-in refused: username=%r", name),
                )

    def test_a_request_header_is_never_logged(self) -> None:
        start_interpreter({})
        with self.assertNoLogs("uvicorn.error", "DEBUG"):
            logging.getLogger("uvicorn.error").debug(
                "< %s: %s", "cookie", "token=planted"
            )

    def test_a_container_without_the_limit_still_writes_its_requests(self) -> None:
        with patch.dict(LIMIT, clear=True), self.assertRaises(KeyError):
            start_interpreter({})
        with self.assertLogs("uvicorn.access", "INFO") as logs:
            logging.getLogger("uvicorn.access").info('"GET %s" %d', "/login", 200)
        self.assertEqual(logs.records[0].getMessage(), '"GET /login" 200')

    def test_a_message_without_arguments_stays_whole(self) -> None:
        self.assertEqual(
            self.logged("uvicorn.error", "Ready? Startup complete."),
            "Ready? Startup complete.",
        )


class TestTheLineFitsIntoDocker(HookTestCase):
    def record(self, message: str, *arguments: object) -> logging.LogRecord:
        start_interpreter({})
        return logging.getLogger("LiteLLM Proxy").makeRecord(
            "LiteLLM Proxy", logging.ERROR, "x.py", 1, message, arguments, None
        )

    def written(self, message: str, *arguments: object, trace: str = "") -> dict:
        """
        Args:
            message: the format string of the caller.
            arguments: the values the caller passes along.
            trace: the stack trace, empty without one.

        Returns:
            the fields of the line for a record LiteLLM has redacted: the
            message is rendered, the arguments are cleared, the trace is set.
        """
        record = self.record(message, *arguments)
        record.msg, record.args = record.getMessage(), None
        record.exc_text = trace
        return {
            "message": record.getMessage(),
            "level": record.levelname,
            "timestamp": "2026-12-25T13:32:45.506940",
            "component": record.name,
            "logger": "auth_exception_handler.py:2040",
            "requester_ip": VISITOR,
            "stacktrace": record.exc_text,
        }

    def test_wide_characters_push_out_neither_the_address_nor_the_cause(self) -> None:
        name = "\U0001f600" * LITELLM_TEXT_LENGTH
        cause = "\nValueError: the quota is used up"
        line = self.written(
            "sign-in refused; username=%r source=%s", name, VISITOR, trace=name + cause
        )
        self.assertLess(len(json.dumps(line).encode()), DOCKER_LINE_BYTES)
        self.assertTrue(line["message"].startswith("sign-in refused; username="))
        self.assertTrue(line["message"].endswith(f" source={VISITOR}"))
        self.assertTrue(line["stacktrace"].endswith(cause))

    def test_the_longest_text_litellm_writes_in_plain_letters_stays_whole(self) -> None:
        text = ('File "x.py", line 1\n' * LITELLM_TEXT_LENGTH)[:LITELLM_TEXT_LENGTH]
        line = self.written(text, trace=text)
        self.assertEqual((line["message"], line["stacktrace"]), (text, text))

    def test_litellm_gets_the_whole_text_to_find_the_secrets_in_it(self) -> None:
        text = "x" * DOCKER_LINE_BYTES + "planted"
        self.assertEqual(self.record(text).getMessage(), text)


if __name__ == "__main__":
    unittest.main()
