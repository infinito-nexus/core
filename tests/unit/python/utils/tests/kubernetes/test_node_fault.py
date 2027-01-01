# covers: utils/tests/kubernetes/node_fault.py default.env
from __future__ import annotations

import contextlib
import io
import unittest
import unittest.mock as mock

from utils import PROJECT_ROOT
from utils.env.parser import parse_static_env
from utils.tests.kubernetes import node_fault

SERVER = "t-swarm-mgr-02"
ENV = {
    **parse_static_env(PROJECT_ROOT / "default.env"),
    "SWARM_NAME": "t",
    "INFINITO_SWARM_DB_TOPOLOGY": "ha",
    "SWARM_LAB_NETWORK": "t-net",
    "SWARM_LAB_NODES": f"t-swarm-mgr-01 {SERVER}",
}


def _words(action: str, *, runs: bool) -> list[str]:
    calls = node_fault.commands(action, SERVER, ENV, runs=runs)
    return [" ".join(call) for call in calls]


class TestNodeFault(unittest.TestCase):
    def test_a_server_joins_with_the_address_it_had(self) -> None:
        address = ENV["INFINITO_SWARM_MGR2_IP"]
        self.assertIn(f"--ip {address} t-net {SERVER}", _words("join", runs=False)[0])

    def test_the_name_files_are_kept_before_and_return_afterwards(self) -> None:
        cut = _words("cut", runs=True)
        self.assertIn("network disconnect", cut[-1])
        kept = {call.split()[-1]: call.split()[-2] for call in cut[:-1]}
        for action, runs in (("join", True), ("start", False)):
            with self.subTest(action):
                healed = _words(action, runs=runs)
                back = {call.split()[-2]: call.split()[-1] for call in healed[1:]}
                self.assertEqual(kept, back)

    def test_nothing_is_asked_of_a_server_that_is_off(self) -> None:
        self.assertEqual(1, len(_words("join", runs=False)))

    def test_only_a_server_of_the_lab_is_hit(self) -> None:
        with (
            mock.patch.dict(node_fault.os.environ, ENV),
            mock.patch.object(node_fault.subprocess, "run") as run,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            node_fault.main(["kill", "something-else"])
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
