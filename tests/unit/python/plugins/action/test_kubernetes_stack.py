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
ACCESS = {
    "kubeconfig": "/etc/access/cluster",
    "docker_config": "/etc/access/push",
    "pull_config": "/etc/access/pull",
}
PASSWORD = json.dumps({"auths": {"images.example": {"auth": "eDp5"}}})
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
        self,
        files: dict[str, str],
        /,
        answers: dict[tuple[str, ...], Any] | None = None,
        **changes: Any,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """
        Args:
            files: content by path on the host.
            answers: what a lookup returns, by its name and terms.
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
                self.image_call = module_args
                names = module_args["images"]
                return {"images": {name: f"images.example/{name}" for name in names}}
            sent.update(module_args)
            return {"changed": True}

        action = object.__new__(ActionModule)
        action._task = mock.Mock(
            args={
                "role": "web-app-x",
                "access": {},
                "files": [COMPOSE, OVERRIDE],
                "written_below": ["/opt/compose/"],
                "registry": "images.example",
                "services": {"app": {"min_storage": "2GB", "rights": {"user": "7:8"}}},
                "primary": "app",
                "storage_classes": {"replicated": "fast"},
                "pids_limit": 4096,
                "node_loss_seconds": 60,
                "closed_ranges": ["192.0.2.10"],
                "dns_rule": {"to": [{"ipBlock": {"cidr": "192.0.2.53/32"}}]},
                "waiter_image": "shell:1",
                "runtimes": ["sandbox"],
                "timeout": 600,
                "grace": 60,
                "recreate": False,
                **changes,
            }
        )
        action._execute_module = execute
        action._templar = mock.Mock(template=lambda value: value)
        action._loader = mock.Mock()
        action._display = self.display = mock.Mock()

        def lookup(name: str, **_plugin: Any) -> mock.Mock:
            return mock.Mock(
                run=lambda terms, variables: [
                    (answers or {}).get((name, *map(str, terms[:3])), False)
                ]
            )

        with (
            mock.patch(
                "plugins.action.kubernetes_stack.ActionBase.run", return_value={}
            ),
            mock.patch("plugins.action.kubernetes_stack.lookup_loader.get", lookup),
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

    def test_a_shared_service_runs_as_the_user_its_role_names(self) -> None:
        redis = {
            "image": "redis:8",
            "cpus": 1,
            "mem_limit": "1g",
            "mem_reservation": "512m",
        }
        _result, sent = self.run_action(
            {**FILES, OVERRIDE: json.dumps({"services": {"redis": redis}})},
            answers={
                ("engine", "redis", "web-app-x", "local"): True,
                ("config", "svc-db-redis", "services.redis.rights", "{}"): {
                    "user": "999:1000"
                },
            },
        )
        users = {
            item["metadata"]["name"]: item["spec"]["template"]["spec"]["containers"][0][
                "securityContext"
            ]["runAsUser"]
            for wave in json.loads(sent["manifests"])["waves"]
            for item in wave
        }
        self.assertEqual({"app": 7, "redis": 999}, users)

    def test_a_port_with_a_caller_is_open_to_that_role_alone(self) -> None:
        override = """
services:
  app:
    image: app:2
    expose: ["80", "81"]
    x-caller: {"81": web-app-b}
    networks: {default: {}, web-app-x: {}}
networks:
  default: {}
  web-app-x: {x-consumers: [web-app-a, web-app-b]}
"""
        _result, sent = self.run_action({**FILES, OVERRIDE: override})
        (opened,) = [
            item["spec"]["ingress"]
            for item in json.loads(sent["manifests"])["base"]
            if item["metadata"]["name"] == "opens-app"
        ]
        reached = {
            role: [port["port"] for port in rule["ports"]]
            for rule in opened
            for source in rule["from"]
            for expression in source["namespaceSelector"]["matchExpressions"]
            for role in expression["values"]
        }
        self.assertEqual({"web-app-a": [80], "web-app-b": [80, 81]}, reached)

    def test_the_last_file_wins(self) -> None:
        _sent, _base, pod = self.translated()
        self.assertEqual("app:2", pod["containers"][0]["image"])

    def test_a_file_the_deploy_did_not_write_is_refused(self) -> None:
        result, sent = self.run_action(FILES, written_below=["/etc/infinito"])
        self.assertTrue(result["failed"])
        self.assertIn("is a path of the host file system", result["msg"])
        self.assertIsNone(sent)

    def test_a_path_that_climbs_out_of_a_written_folder_is_refused(self) -> None:
        outside = "/opt/compose/x/../../../etc/app.conf"
        files = {
            **FILES,
            COMPOSE: FILES[COMPOSE].replace(CONFIG, outside),
            outside: "root only",
        }
        result, sent = self.run_action(files)
        self.assertIn("is a path of the host file system", result["msg"])
        self.assertIsNone(sent)

    def test_a_key_without_effect_is_a_warning_and_no_other_key_is(self) -> None:
        self.run_action(FILES)
        self.display.warning.assert_not_called()
        self.run_action({**FILES, OVERRIDE: "services: {app: {pull_policy: never}}"})
        (message,) = self.display.warning.call_args.args
        self.assertIn("web-app-x", message)
        self.assertIn("pull_policy: the image tag decides", message)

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

    def built(
        self, access: dict[str, str], config: str, service: str = ""
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        Args:
            access: the files with the access to a customer's cluster.
            config: the access of its servers to the registry.
            service: further keys of the service.

        Returns:
            What reached the module for a role that builds its image, and its
            manifests.
        """
        app = f"image: app:2, build: {{context: .}}{service}"
        _result, sent = self.run_action(
            {
                **FILES,
                OVERRIDE: f"services: {{app: {{{app}}}}}",
                ACCESS["pull_config"]: config,
            },
            access=access,
        )
        return sent, json.loads(sent["manifests"])

    def test_the_own_cluster_gets_an_import_and_no_access_file(self) -> None:
        sent, manifests = self.built({}, "")
        self.assertEqual("imported", self.image_call["state"])
        self.assertNotIn("kubeconfig", sent)
        pod = manifests["waves"][0][0]["spec"]["template"]["spec"]
        self.assertNotIn("imagePullSecrets", pod)

    def test_a_customer_gets_a_push_and_its_pods_the_access(self) -> None:
        foreign = {"auths": {"other.example": {"auth": "eTp6"}}}
        config = json.dumps(
            {"auths": {**json.loads(PASSWORD)["auths"], **foreign["auths"]}}
        )
        sent, manifests = self.built(ACCESS, config)
        self.assertEqual("pushed", self.image_call["state"])
        self.assertEqual(ACCESS["docker_config"], self.image_call["docker_config"])
        self.assertEqual(ACCESS["kubeconfig"], sent["kubeconfig"])
        (secret,) = [
            item
            for item in manifests["base"]
            if item.get("type") == "kubernetes.io/dockerconfigjson"
        ]
        self.assertEqual(
            json.loads(PASSWORD),
            json.loads(base64.b64decode(secret["data"][".dockerconfigjson"])),
        )
        self.assertLessEqual(
            sent["labels"].items(), secret["metadata"]["labels"].items()
        )
        pod = manifests["waves"][0][0]["spec"]["template"]["spec"]
        self.assertEqual(
            [{"name": secret["metadata"]["name"]}], pod["imagePullSecrets"]
        )

    def test_only_a_pod_of_the_own_cluster_waits_for_its_rules(self) -> None:
        for access, waits in (({}, True), (ACCESS, False)):
            with self.subTest(access=access):
                _sent, manifests = self.built(access, "{}")
                pod = manifests["waves"][0][0]["spec"]["template"]["spec"]
                images = [step["image"] for step in pod["initContainers"]]
                self.assertEqual(waits, "shell:1" in images)

    def test_a_pod_gets_only_a_runtime_the_deploy_names(self) -> None:
        for runtime, started in (("sandbox", True), ("other", False)):
            with self.subTest(runtime):
                override = f"services: {{app: {{runtime: {runtime}}}}}"
                result, sent = self.run_action({**FILES, OVERRIDE: override})
                if started:
                    (wave,) = json.loads(sent["manifests"])["waves"]
                    pod = wave[0]["spec"]["template"]["spec"]
                    self.assertEqual(runtime, pod["runtimeClassName"])
                else:
                    self.assertIsNone(sent)
                    self.assertIn(f"no runtime {runtime!r}", result["msg"])

    def test_a_registry_without_a_password_needs_no_secret(self) -> None:
        _sent, manifests = self.built(ACCESS, "{}")
        pod = manifests["waves"][0][0]["spec"]["template"]["spec"]
        self.assertNotIn("imagePullSecrets", pod)

    def test_a_finished_job_never_gets_another_template_under_its_name(self) -> None:
        jobs = []
        for config in ("{}", PASSWORD):
            _sent, manifests = self.built(ACCESS, config, ', restart: "no"')
            (job,) = manifests["waves"][0]
            self.assertEqual("Job", job["kind"])
            jobs.append(job)
        self.assertNotEqual(*(job["spec"]["template"] for job in jobs))
        self.assertNotEqual(*(job["metadata"]["name"] for job in jobs))

    def test_a_missing_file_is_named(self) -> None:
        result, _sent = self.run_action({COMPOSE: FILES[COMPOSE]})
        self.assertEqual(f"{OVERRIDE}: file not found", result["msg"])


if __name__ == "__main__":
    unittest.main()
