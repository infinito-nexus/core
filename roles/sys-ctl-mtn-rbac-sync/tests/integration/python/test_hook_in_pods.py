# covers: roles/sys-ctl-mtn-rbac-sync/files/python/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/svc-db-openldap/files/python/ldap/client.py roles/svc-db-openldap/files/python/ldap/mailbox.py roles/svc-bkp-volume-2-local/files/python/baudolo/maintenance.py roles/sys-svc-container/tests/integration/python/files/** roles/sys-ctl-mtn-rbac-sync/tests/unit/python/files/test_script.py roles/sys-ctl-mtn-rbac-sync/tests/integration/python/fixtures/refusing_kubectl.sh
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest.mock
from pathlib import Path

_pods = importlib.import_module(
    "roles.sys-svc-container.tests.integration.python.files._pods"
)
_installed = importlib.import_module(
    "roles.sys-svc-container.tests.integration.python.files._installed"
)
_runner = importlib.import_module(
    "roles.sys-ctl-mtn-rbac-sync.tests.unit.python.files.test_script"
)

REFUSING_KUBECTL = Path(__file__).parent / "fixtures" / "refusing_kubectl.sh"
PODS = "web-app-x/app"
ADMINISTRATORS = "cn=web-app-weblate-administrator,ou=roles,dc=example,dc=org"
MISSING = ""
DOWN = _pods.deployment(replicas=0, updatedReplicas=0, availableReplicas=0)


class TestHookInPods(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        _installed.install(self.folder)
        self.kubectl = self.folder / "kubectl"
        self.kubectl.write_text(_pods.KUBECTL)
        self.kubectl.chmod(0o755)

    def _timer(self, workload: dict | str) -> tuple[int, str, str]:
        """
        Args:
            workload: what the cluster holds of the hook's service.

        Returns:
            The exit status of one run of the timer, its output and its errors.
        """
        answers = {
            "KUBECTL_ANSWER": json.dumps(workload) if workload else "",
            "KUBECTL_PODS": json.dumps({"items": [_pods.pod("app-a")]}),
            "KUBECTL_JOBS": "",
        }
        for name, answer in answers.items():
            (self.folder / name).write_text(answer)
        env = {
            **{name: str(self.folder / name) for name in answers},
            "KUBECTL_LOG": str(self.folder / "calls"),
            "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}",
        }
        workspace = _runner.Workspace(
            [
                _runner.hook(
                    container={"pods": PODS},
                    argv=["sh", "-s"],
                    script="hook.sh",
                )
            ],
            _runner.LDAP,
            files={("web-app-weblate", "hook.sh"): b'echo "CHANGED $RBAC_MEMBERS"\n'},
            config_extra={"container_bin": str(self.folder / "container")},
        )
        self.addCleanup(workspace.close)
        directory = _runner.StubDirectory(
            {ADMINISTRATORS: [("uid=alice", {"uid": ["alice"]})]}
        )
        out, err = io.StringIO(), io.StringIO()
        with (
            unittest.mock.patch.dict(os.environ, env),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = _runner.load_module().main(
                ["--directory", str(workspace.path)],
                run=subprocess.run,
                connect=lambda _uri: directory,
                clock=lambda: 1000.0,
            )
        return code, out.getvalue(), err.getvalue()

    def test_the_hook_runs_in_the_pod_with_its_members(self) -> None:
        code, out, err = self._timer(_pods.deployment())
        self.assertEqual(code, 0, err)
        self.assertIn("[web-app-weblate] CHANGED", out)
        self.assertIn('"username": "alice"', out)

    def test_a_service_without_a_ready_pod_is_skipped(self) -> None:
        for state, workload in (("missing", MISSING), ("down", DOWN)):
            with self.subTest(state):
                code, out, err = self._timer(workload)
                self.assertEqual(code, 0, err)
                self.assertIn("SKIPPED no running container", out)

    def test_a_cluster_without_an_answer_fails_the_hook(self) -> None:
        shutil.copy(REFUSING_KUBECTL, self.kubectl)
        code, out, err = self._timer(_pods.deployment())
        self.assertEqual(code, 1, out)
        self.assertIn("[web-app-weblate] FAILED SubprocessError: refused", err)


if __name__ == "__main__":
    unittest.main()
