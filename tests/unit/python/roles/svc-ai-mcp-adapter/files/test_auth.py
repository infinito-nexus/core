"""Unit tests for the bearer authentication of the reusable MCP adapter."""

from __future__ import annotations

import importlib.util
import unittest
import unittest.mock as mock

from . import PROJECT_ROOT

MODULE_PATH = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python/auth.py"

spec = importlib.util.spec_from_file_location("adapter_auth", MODULE_PATH)
auth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth)


class TestAuthorizeClient(unittest.TestCase):
    def test_the_issued_bearer_is_accepted(self):
        self.assertIsNone(auth.authorize_client("s3cret", "Bearer s3cret"))

    def test_a_wrong_bearer_is_refused(self):
        with self.assertRaises(PermissionError):
            auth.authorize_client("s3cret", "Bearer other")

    def test_a_missing_header_is_refused(self):
        with self.assertRaises(PermissionError):
            auth.authorize_client("s3cret", "")

    def test_an_unset_bearer_refuses_everyone(self):
        with self.assertRaises(PermissionError):
            auth.authorize_client("", "Bearer anything")

    def test_the_bearer_is_compared_in_constant_time(self):
        with mock.patch.object(
            auth.hmac, "compare_digest", wraps=auth.hmac.compare_digest
        ) as compare:
            auth.authorize_client("s3cret", "Bearer s3cret")
            with self.assertRaises(PermissionError):
                auth.authorize_client("s3cret", "Bearer s3creT")
        self.assertEqual(
            compare.call_args_list,
            [mock.call(b"s3cret", b"s3cret"), mock.call(b"s3creT", b"s3cret")],
        )

    def test_a_non_ascii_bearer_is_refused_not_raised(self):
        with self.assertRaises(PermissionError):
            auth.authorize_client("s3cret", "Bearer s3crét")


CONSUMERS = ["web-app-flowise", "web-app-openwebui", "test-e2e-cli"]


def presented(consumer, base="s3cret"):
    return f"Bearer {auth.consumer_bearer(base, consumer)}"


class TestAuthorizeConsumer(unittest.TestCase):
    def test_each_consumer_is_named_by_its_own_bearer(self):
        for consumer in CONSUMERS:
            with self.subTest(consumer=consumer):
                self.assertEqual(
                    consumer,
                    auth.authorize_consumer("s3cret", CONSUMERS, presented(consumer)),
                )

    def test_consumers_never_share_a_bearer(self):
        self.assertEqual(
            len(CONSUMERS), len({auth.consumer_bearer("s3cret", c) for c in CONSUMERS})
        )

    def test_the_base_an_unadmitted_consumer_and_another_base_are_refused(self):
        for name, header in (
            ("base", "Bearer s3cret"),
            ("unadmitted", presented("web-app-hermes")),
            ("other base", presented("web-app-openwebui", base="other")),
            ("missing", ""),
        ):
            with self.subTest(case=name), self.assertRaises(PermissionError):
                auth.authorize_consumer("s3cret", CONSUMERS, header)

    def test_an_empty_base_or_list_refuses_everyone(self):
        for base, consumers in (("", CONSUMERS), ("s3cret", [])):
            with self.subTest(base=base), self.assertRaises(PermissionError):
                auth.authorize_consumer(
                    base, consumers, presented("web-app-openwebui", base=base)
                )

    def test_every_consumer_is_compared_without_an_early_exit(self):
        with mock.patch.object(
            auth.hmac, "compare_digest", wraps=auth.hmac.compare_digest
        ) as compare:
            auth.authorize_consumer("s3cret", CONSUMERS, presented(CONSUMERS[0]))
        self.assertEqual(len(CONSUMERS), compare.call_count)

    def test_negative_control_an_early_exit_is_caught(self):
        def early_exit(base, consumers, header):
            for consumer in consumers:
                if auth.hmac.compare_digest(
                    header.encode(), presented(consumer, base).encode()
                ):
                    return consumer
            raise PermissionError(auth.DENY_UNAUTHENTICATED)

        with mock.patch.object(
            auth.hmac, "compare_digest", wraps=auth.hmac.compare_digest
        ) as compare:
            early_exit("s3cret", CONSUMERS, presented(CONSUMERS[0]))
        self.assertNotEqual(len(CONSUMERS), compare.call_count)


AGENT_TOKENS = {"mant0a": "token-of-mant", "impl0a": "token-of-impl"}


class TestAuthorizeAgent(unittest.TestCase):
    def test_an_agent_presenting_its_own_token_is_accepted(self):
        for agent, token in AGENT_TOKENS.items():
            with self.subTest(agent=agent):
                self.assertIsNone(
                    auth.authorize_agent(AGENT_TOKENS, agent, f"Bearer {token}")
                )

    def test_a_token_of_one_agent_is_refused_for_another(self):
        with self.assertRaises(PermissionError) as error:
            auth.authorize_agent(AGENT_TOKENS, "impl0a", "Bearer token-of-mant")
        self.assertEqual(str(error.exception), auth.DENY_UNAUTHENTICATED)

    def test_an_agent_without_a_token_is_refused(self):
        with self.assertRaises(PermissionError):
            auth.authorize_agent(AGENT_TOKENS, "ghost0a", "Bearer token-of-mant")

    def test_the_agent_token_is_compared_in_constant_time(self):
        with (
            mock.patch.object(
                auth.hmac, "compare_digest", wraps=auth.hmac.compare_digest
            ) as compare,
            self.assertRaises(PermissionError),
        ):
            auth.authorize_agent(AGENT_TOKENS, "impl0a", "Bearer token-of-mant")
        self.assertEqual(
            compare.call_args_list,
            [mock.call(b"token-of-mant", b"token-of-impl")],
        )


if __name__ == "__main__":
    unittest.main()
