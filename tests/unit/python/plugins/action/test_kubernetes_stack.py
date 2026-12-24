# covers: ansible.cfg library/kubernetes_stack.py roles/sys-svc-compose-ca/files/python/compose_ca.py
from __future__ import annotations

import base64
import json
import runpy
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any

from plugins.action.kubernetes_stack import ActionModule
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

COMPOSE = "/opt/compose/x/compose.yml"
OVERRIDE = "/opt/compose/x/compose.override.yml"
CA_OVERRIDE = "/opt/compose/x/compose.ca.override.yml"
CA_SCRIPT = PROJECT_ROOT / "roles/sys-svc-compose-ca/files/python/compose_ca.py"
CONFIG = "/opt/compose/x/config/app.conf"
FILES = {
    COMPOSE: f"""
services:
  app:
    image: app:1
    cpus: 1
    mem_limit: 1g
    mem_reservation: 512m
    volumes:
      - data:/data
      - {CONFIG}:/etc/app.conf:ro
volumes:
  data: {{}}
""",
    OVERRIDE: "services: {app: {image: app:2}}",
    CONFIG: "listen 8080",
}


class TestKubernetesStack(unittest.TestCase):
    def run_action(
        self, files: dict[str, str], /, **changes: Any
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """
        Args:
            files: content by path on the host.
            changes: arguments of the task that differ from the usual ones.

        Returns:
            The result of the task and what reached the module, if anything.
        """
        sent: dict[str, Any] = {}

        def execute(module_name: str, module_args: dict, task_vars: dict) -> dict:
            if module_name == "ansible.legacy.slurp":
                content = files.get(module_args["src"])
                if content is None:
                    return {"failed": True, "msg": "file not found"}
                return {"content": base64.b64encode(content.encode()).decode()}
            if module_name == "written_files":
                content = files.get(module_args["path"])
                if content is None:
                    return {"exists": False, "files": {}}
                encoded = base64.b64encode(content.encode()).decode()
                return {
                    "exists": True,
                    "files": {
                        "": {
                            "content": encoded,
                            "executable": False,
                            "private": True,
                        }
                    },
                }
            if module_name == "kubernetes_image":
                names = module_args["images"]
                return {"images": {name: f"{name}-in-cluster" for name in names}}
            sent.update(module_args)
            return {"changed": True}

        action = object.__new__(ActionModule)
        action._task = mock.Mock(
            args={
                "role": "web-app-x",
                "files": [COMPOSE, OVERRIDE],
                "written_below": ["/opt/compose/"],
                "registry": "images.example",
                "services": {"app": {"min_storage": "2GB"}},
                "primary": "app",
                "storage_classes": {"replicated": "fast"},
                "pids_limit": 4096,
                "node_loss_seconds": 60,
                "closed_ranges": ["192.0.2.10"],
                "timeout": 600,
                "grace": 60,
                "recreate": False,
                **changes,
            }
        )
        action._execute_module = execute
        with mock.patch(
            "plugins.action.kubernetes_stack.ActionBase.run", return_value={}
        ):
            result = action.run(task_vars={})
        return result, sent or None

    def translated(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """
        Returns:
            What reached the module for the usual files, the objects of the base
            by kind, and the pod of the app.
        """
        _result, sent = self.run_action(FILES)
        manifests = json.loads(sent["manifests"])
        base = {item["kind"]: item for item in manifests["base"]}
        return sent, base, manifests["waves"][0][0]["spec"]["template"]["spec"]

    def test_the_result_of_the_module_is_the_result_of_the_task(self) -> None:
        result, _sent = self.run_action(FILES)
        self.assertEqual({"changed": True, "images": []}, result)

    def test_the_namespace_carries_what_the_module_looks_for(self) -> None:
        sent, base, _pod = self.translated()
        namespace = base["Namespace"]["metadata"]
        self.assertEqual(sent["namespace"], namespace["name"])
        self.assertLessEqual(sent["labels"].items(), namespace["labels"].items())

    def test_a_volume_gets_the_class_and_the_declared_size(self) -> None:
        _sent, base, _pod = self.translated()
        claim = base["PersistentVolumeClaim"]["spec"]
        self.assertEqual(
            ("fast", "2000000000"),
            (claim["storageClassName"], claim["resources"]["requests"]["storage"]),
        )

    def test_a_written_file_becomes_a_secret(self) -> None:
        _sent, base, _pod = self.translated()
        self.assertEqual(
            b"listen 8080", base64.b64decode(base["Secret"]["data"]["content"])
        )

    def test_a_private_file_stays_private_in_the_pod(self) -> None:
        _sent, _base, pod = self.translated()
        (written,) = [item["secret"] for item in pod["volumes"] if "secret" in item]
        self.assertEqual(0o400, written["defaultMode"])

    def test_the_last_file_wins(self) -> None:
        _sent, _base, pod = self.translated()
        self.assertEqual("app:2", pod["containers"][0]["image"])

    def test_a_file_the_deploy_did_not_write_is_refused(self) -> None:
        result, sent = self.run_action(FILES, written_below=["/etc/infinito"])
        self.assertTrue(result["failed"])
        self.assertIn("is a path of the host file system", result["msg"])
        self.assertIsNone(sent)

    def test_a_volume_without_a_size_is_refused(self) -> None:
        result, sent = self.run_action(FILES, services={"app": {}})
        self.assertIn("min_storage", result["msg"])
        self.assertIsNone(sent)

    def test_a_pod_trusts_the_ca_of_the_deployment(self) -> None:
        root, wrapper = "/etc/infinito/ca/root-ca.crt", "/opt/bin/ca-trust-wrapper"
        inside = "/run/infinito/ca/root-ca.crt"
        override = runpy.run_path(str(CA_SCRIPT))["render_override"](
            load_yaml_str(FILES[COMPOSE])["services"],
            {},
            cwd=Path("/"),
            env={},
            ca_host=root,
            wrapper_host=wrapper,
            trust_name="infinito.example",
            ca_container=inside,
            wrapper_container="/run/infinito/bin/with-ca-trust.sh",
            wrap=False,
        )
        _result, sent = self.run_action(
            {
                **FILES,
                CA_OVERRIDE: json.dumps(override),
                root: "the root certificate",
                wrapper: "#!/bin/sh",
            },
            files=[COMPOSE, OVERRIDE, CA_OVERRIDE],
            written_below=["/opt/compose/", root, wrapper],
        )
        manifests = json.loads(sent["manifests"])
        secrets = {
            item["metadata"]["name"]: item["data"]
            for item in manifests["base"]
            if item["kind"] == "Secret"
        }
        pod = manifests["waves"][0][0]["spec"]["template"]["spec"]
        environment = pod["containers"][0]["envFrom"][0]["secretRef"]["name"]
        self.assertEqual(
            inside, base64.b64decode(secrets[environment]["SSL_CERT_FILE"]).decode()
        )
        (mount,) = [
            item
            for item in pod["containers"][0]["volumeMounts"]
            if item["mountPath"] == inside
        ]
        (volume,) = [item for item in pod["volumes"] if item["name"] == mount["name"]]
        self.assertEqual(
            b"the root certificate",
            base64.b64decode(secrets[volume["secret"]["secretName"]]["content"]),
        )

    def test_a_missing_file_is_named(self) -> None:
        result, _sent = self.run_action({COMPOSE: FILES[COMPOSE]})
        self.assertEqual(f"{OVERRIDE}: file not found", result["msg"])


if __name__ == "__main__":
    unittest.main()
