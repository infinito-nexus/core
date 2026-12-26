# covers: library/vhost_probe_batch.py
from __future__ import annotations

import http.client
import importlib.util
import sys
import time
import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from types import ModuleType

sys.path.insert(0, str(PROJECT_ROOT))

MODULE_PATH = PROJECT_ROOT / "library" / "vhost_probe_batch.py"

PARAMS = {
    "address": "2001:db8::10",
    "port": 80,
    "path": "/",
    "attempts": 3,
    "delay": 0,
    "timeout": 1,
    "workers": 4,
}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "library_vhost_probe_batch", str(MODULE_PATH)
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load: {MODULE_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[attr-defined]
    return mod


_MOD = _load()


def _requests(*outcomes):
    queue = list(outcomes)

    def request(name, params):
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return mock.Mock(side_effect=request)


class RequestTests(unittest.TestCase):
    def test_connects_to_the_address_and_sends_the_name_as_host(self):
        connection = mock.Mock()
        connection.getresponse.return_value.status = 404
        with mock.patch.object(
            _MOD.http.client, "HTTPConnection", return_value=connection
        ) as factory:
            self.assertEqual(_MOD.request("wiki.example.org", PARAMS), 404)
        factory.assert_called_once_with("2001:db8::10", 80, timeout=1)
        connection.request.assert_called_once_with(
            "GET", "/", headers={"Host": "wiki.example.org"}
        )
        connection.close.assert_called_once_with()

    def test_closes_the_connection_when_the_request_fails(self):
        connection = mock.Mock()
        connection.request.side_effect = ConnectionRefusedError(111, "refused")
        with (
            mock.patch.object(
                _MOD.http.client, "HTTPConnection", return_value=connection
            ),
            self.assertRaises(ConnectionRefusedError),
        ):
            _MOD.request("wiki.example.org", PARAMS)
        connection.close.assert_called_once_with()


class ProbeTests(unittest.TestCase):
    def test_any_status_is_an_answer_without_retry(self):
        request = _requests(404)
        with mock.patch.object(_MOD, "request", request):
            self.assertEqual(_MOD.probe("wiki.example.org", PARAMS), (404, ""))
        self.assertEqual(request.call_count, 1)

    def test_a_failed_attempt_is_retried(self):
        request = _requests(ConnectionRefusedError(111, "refused"), 301)
        with mock.patch.object(_MOD, "request", request):
            self.assertEqual(_MOD.probe("wiki.example.org", PARAMS), (301, ""))
        self.assertEqual(request.call_count, 2)

    def test_no_response_names_the_error_of_the_last_attempt(self):
        request = _requests(
            ConnectionRefusedError(111, "refused"),
            ConnectionRefusedError(111, "refused"),
            http.client.RemoteDisconnected("closed without response"),
        )
        with mock.patch.object(_MOD, "request", request):
            status, error = _MOD.probe("wiki.example.org", PARAMS)
        self.assertIsNone(status)
        self.assertEqual(error, "RemoteDisconnected: closed without response")
        self.assertEqual(request.call_count, 3)


class ProbeAllTests(unittest.TestCase):
    def test_maps_every_name_to_its_own_result(self):
        def fake_probe(name, params):
            return (404, "") if name.startswith("ok") else (None, "TimeoutError: x")

        names = [f"{'ok' if i % 2 else 'no'}{i}.example.org" for i in range(6)]
        with mock.patch.object(_MOD, "probe", fake_probe):
            results = _MOD.probe_all(names, PARAMS)
        self.assertEqual(list(results), names)
        self.assertEqual(
            results,
            {
                name: (404, "") if i % 2 else (None, "TimeoutError: x")
                for i, name in enumerate(names)
            },
        )

    def test_requests_run_concurrently(self):
        def slow_probe(name, params):
            time.sleep(0.2)
            return 404, ""

        names = [f"n{i}.example.org" for i in range(4)]
        with mock.patch.object(_MOD, "probe", slow_probe):
            start = time.monotonic()
            _MOD.probe_all(names, PARAMS)
        self.assertLess(time.monotonic() - start, 0.6)


class MainTests(unittest.TestCase):
    def _run_main(self, address, names, results):
        module = mock.Mock()
        module.params = {**PARAMS, "address": address, "names": names}
        module.fail_json.side_effect = SystemExit(1)
        module.exit_json.side_effect = SystemExit(0)
        with (
            mock.patch.object(_MOD, "AnsibleModule", return_value=module),
            mock.patch.object(_MOD, "probe", lambda name, params: results[name]),
            self.assertRaises(SystemExit),
        ):
            _MOD.main()
        return module

    def test_splits_answered_from_unanswered_names(self):
        module = self._run_main(
            "2001:db8::10",
            ["wiki.example.org", "mail.example.org", "wiki.example.org"],
            {
                "wiki.example.org": (301, ""),
                "mail.example.org": (None, "TimeoutError: timed out"),
            },
        )
        module.fail_json.assert_not_called()
        kwargs = module.exit_json.call_args.kwargs
        self.assertFalse(kwargs["changed"])
        self.assertEqual(kwargs["status"], {"wiki.example.org": 301})
        self.assertEqual(
            kwargs["unanswered"], {"mail.example.org": "TimeoutError: timed out"}
        )

    def test_a_name_instead_of_an_address_is_refused(self):
        module = self._run_main("example.org", ["wiki.example.org"], {})
        self.assertIn("is not an IP address", module.fail_json.call_args.kwargs["msg"])
        module.exit_json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
