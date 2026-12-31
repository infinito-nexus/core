# covers: utils/kubernetes/** roles/sys-svc-compose/files/shell/kubernetes/** tests/unit/python/utils/kubernetes/fixtures/say.sh
from __future__ import annotations

import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import read_text
from utils.kubernetes import steps
from utils.kubernetes.probe import pods as probe_pods

FIXTURES = Path(__file__).with_name("fixtures")


class TestOwnProgram(unittest.TestCase):
    def setUp(self) -> None:
        patched = mock.patch.object(steps, "PROGRAMS", FIXTURES)
        patched.start()
        self.addCleanup(patched.stop)

    def test_only_the_header_of_the_file_is_left_out(self) -> None:
        self.assertEqual(
            read_text(str(FIXTURES / "say.sh")).splitlines()[3:],
            steps.step_program("say.sh").splitlines(),
        )

    def test_the_cluster_finds_no_variable_to_fill_in(self) -> None:
        program = steps.step_command("say.sh")[2]
        self.assertNotIn("$(", program.replace("$$", ""))


class TestAwaitRules(unittest.TestCase):
    def test_the_step_has_no_more_rights_than_a_pod_of_the_check(self) -> None:
        step = steps.await_rules("shell:1", calls_api=False)
        tried = probe_pods.container("shell:1")["securityContext"]
        tried |= probe_pods.pod()["securityContext"]
        rights = step["securityContext"]
        self.assertEqual("shell:1", step["image"])
        self.assertEqual({key: tried[key] for key in rights}, rights)


if __name__ == "__main__":
    unittest.main()
