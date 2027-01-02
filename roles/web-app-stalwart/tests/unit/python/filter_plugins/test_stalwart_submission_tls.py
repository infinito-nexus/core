from __future__ import annotations

import importlib.util
import json
import unittest

from ansible.errors import AnsibleFilterError
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
LISTENER_UPDATE = ROLE / "templates" / "jmap" / "listener" / "update.json.j2"
PORT = 587


def _load():
    path = ROLE / "filter_plugins" / "stalwart_submission_tls.py"
    spec = importlib.util.spec_from_file_location("stalwart_submission_tls", str(path))
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _listener(listener_id: str, port: int, **fields) -> dict:
    return {"id": listener_id, "bind": {f"[::]:{port}": True}, **fields}


class TestStalwartSubmissionTls(unittest.TestCase):
    def setUp(self):
        self.tls = _load().stalwart_submission_tls

    def test_tls_on_keeps_a_tls_listener_untouched(self):
        for live in ([_listener("sub", PORT, useTls=True)], [_listener("sub", PORT)]):
            with self.subTest(live=live):
                self.assertEqual(self.tls(live, PORT, True), {})

    def test_tls_on_restores_tls_on_a_plain_listener(self):
        live = [_listener("sub", PORT, useTls=False)]
        self.assertEqual(self.tls(live, PORT, True), {"sub": {"useTls": True}})

    def test_tls_off_switches_a_tls_listener_to_plain(self):
        for live in ([_listener("sub", PORT, useTls=True)], [_listener("sub", PORT)]):
            with self.subTest(live=live):
                self.assertEqual(
                    self.tls(live, str(PORT), False), {"sub": {"useTls": False}}
                )

    def test_tls_off_keeps_a_plain_listener_untouched(self):
        live = [_listener("sub", PORT, useTls=False)]
        self.assertEqual(self.tls(live, PORT, False), {})

    def test_listeners_on_other_ports_are_left_alone(self):
        live = [
            _listener("smtp", 25, useTls=True),
            _listener("other", 5870, useTls=True),
        ]
        self.assertEqual(self.tls(live, PORT, False), {})

    def test_malformed_input_is_refused(self):
        for listeners, port, wanted in (
            ({}, PORT, False),
            ([{"bind": {f"[::]:{PORT}": True}}], PORT, False),
            (["sub"], PORT, False),
            ([], "submission", False),
            ([], PORT, "False"),
        ):
            with (
                self.subTest(listeners=listeners, port=port, wanted=wanted),
                self.assertRaises(AnsibleFilterError),
            ):
                self.tls(listeners, port, wanted)

    def test_the_update_payload_carries_the_filter_result(self):
        update = self.tls([_listener("sub", PORT)], PORT, False)
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters["to_json"] = json.dumps
        body = json.loads(
            env.from_string(read_text(LISTENER_UPDATE)).render(
                stalwart_submission_tls=update
            )
        )
        method, arguments, _ = body["methodCalls"][0]
        self.assertEqual(method, "x:NetworkListener/set")
        self.assertEqual(arguments["update"], update)


if __name__ == "__main__":
    unittest.main()
