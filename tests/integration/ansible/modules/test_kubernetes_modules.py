# covers: ansible.cfg library/kubernetes_cluster.py library/kubernetes_engine.py library/kubernetes_probe.py library/kubernetes_stack.py utils/kubernetes/cluster.py utils/kubernetes/probe/objects.py utils/kubernetes/probe/pods.py utils/kubernetes/ranges.py utils/kubernetes/stack.py utils/kubernetes/status.py
"""The modules that talk to a cluster, as Ansible ships them to a host.

Ansible sends the shared code below ``utils/kubernetes`` along with a module. A
shared file that imports more than its neighbours breaks only there.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
ANSWER = "the stand-in answers for no cluster"
KUBECTL = Path(__file__).with_name("fixtures") / "kubectl.sh"
ACCESS_FILE = "/no/access.yaml"
MODULES: dict[str, dict[str, Any]] = {
    "kubernetes_cluster": {
        "kubeconfig": ACCESS_FILE,
        "namespaces": {},
        "check_namespace": "check",
        "minimum_version": "1.35",
        "storage_classes": {},
        "runtimes": {},
        "push_error": "",
        "pids_limit": 4096,
    },
    "kubernetes_engine": {
        "kubeconfig": ACCESS_FILE,
        "namespace": "check",
        "labels": {"infinito.nexus/role": "check"},
        "part": "",
        "manifests": '{"base": [], "waves": []}',
        "kinds": [],
        "kept": [],
        "lost": [],
        "timeout": 1,
        "grace": 1,
    },
    "kubernetes_probe": {
        "kubeconfig": ACCESS_FILE,
        "namespace": "check",
        "image": "image:1",
        "program": "",
        "pushed_image": "",
        "pull_config": "",
        "resolver": "192.0.2.53",
        "domain": "cluster.example",
        "dns_rule": {},
        "closed_ranges": [],
        "timeout": 1,
    },
    "kubernetes_stack": {
        "role": "svc-ai-tika",
        "access": {"kubeconfig": ACCESS_FILE},
        "files": ["{{ playbook_dir }}/compose.yml"],
        "written_below": [],
        "registry": "",
        "services": {},
        "primary": "app",
        "storage_classes": {},
        "pids_limit": 4096,
        "node_loss_seconds": 60,
        "closed_ranges": [],
        "dns_rule": {},
        "runtimes": [],
        "timeout": 1,
        "grace": 1,
        "recreate": False,
    },
}
COMPOSE = {
    "services": {
        "app": {
            "image": "app:1",
            "user": "1000:1000",
            "cpus": 1,
            "mem_limit": "1g",
            "mem_reservation": "512m",
        }
    }
}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestKubernetesModules(unittest.TestCase):
    answers: ClassVar[dict[str, dict[str, Any]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            program = root / "bin" / "kubectl"
            program.parent.mkdir()
            program.write_text(read_text(str(KUBECTL)))
            program.chmod(0o755)
            tasks: list[dict[str, Any]] = [
                {name: arguments, "register": name, "ignore_errors": True}
                for name, arguments in MODULES.items()
            ]
            names = ", ".join(f"'{name}': {name}" for name in MODULES)
            tasks.append(
                {
                    "ansible.builtin.copy": {
                        "dest": str(root / "answers.json"),
                        "content": f"{{{{ {{{names}}} | to_json }}}}",
                        "mode": "0600",
                    }
                }
            )
            play = {
                "hosts": "localhost",
                "connection": "local",
                "gather_facts": False,
                "environment": {
                    "PATH": f"{program.parent}{os.pathsep}{os.environ['PATH']}"
                },
                "vars": {
                    "ansible_python_interpreter": sys.executable,
                    "ansible_become": False,
                    "DIR_COMPOSITIONS": f"{root}/",
                    "DEPLOYMENT_MODE": "kubernetes",
                    "IS_COMPOSE_MODE": False,
                    "IS_SWARM_MODE": False,
                    "IS_KUBERNETES_MODE": True,
                    "IS_CLUSTER_MODE": True,
                },
                "tasks": tasks,
            }
            dump_yaml(root / "compose.yml", COMPOSE)
            dump_yaml(root / "play.yml", [play])
            done = subprocess.run(
                [str(PLAYBOOK), "-i", "localhost,", str(root / "play.yml")],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_HOME": str(root / "ansible-home"),
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                check=False,
            )
            if done.returncode:
                raise RuntimeError(done.stdout + done.stderr)
            cls.answers = json.loads(read_text(str(root / "answers.json")))

    def test_each_module_reaches_kubectl_on_the_host(self) -> None:
        for name in MODULES:
            with self.subTest(name):
                self.assertIn(ANSWER, json.dumps(self.answers[name]))

    def test_the_probe_names_every_test_the_cluster_breaks_off(self) -> None:
        missing = self.answers["kubernetes_probe"]["missing"]
        topics = [line.partition(":")[0] for line in missing]
        self.assertIn("names", topics)
        self.assertIn("network policies", topics)
        self.assertFalse(self.answers["kubernetes_probe"]["changed"])


if __name__ == "__main__":
    unittest.main()
