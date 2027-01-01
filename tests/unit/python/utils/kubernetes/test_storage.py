# covers: utils/kubernetes/** roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh utils/sizes.py
import unittest
from typing import ClassVar

from utils.kubernetes.errors import RenderError
from utils.kubernetes.steps import step_program
from utils.kubernetes.storage import (
    SEED,
    declared_volumes,
    fill_volumes,
    volume_groups,
)
from utils.sizes import to_bytes

RESOURCES = {"requests": {"memory": "1"}, "limits": {"memory": "2"}}
CLAIM = {"name": "data", "persistentVolumeClaim": {"claimName": "data"}}


def step(mounts, volumes=(CLAIM,), security=None):
    container = {
        "image": "app:1",
        "resources": RESOURCES,
        "securityContext": security or {"runAsUser": 10},
        "volumeMounts": mounts,
    }
    return fill_volumes(container, volumes)


class TestStep(unittest.TestCase):
    def test_only_a_claim_the_container_writes_to_is_filled(self):
        mounts = [
            {"name": "data", "mountPath": "/data", "readOnly": False},
            {"name": "data", "mountPath": "/shown", "readOnly": True},
            {"name": "scratch", "mountPath": "/tmp"},
        ]
        (found,) = step(mounts, (CLAIM, {"name": "scratch", "emptyDir": {}}))
        ((path, target),) = [found["command"][4:]]
        self.assertEqual(path, "/data")
        self.assertEqual(found["volumeMounts"], [{"name": "data", "mountPath": target}])
        self.assertEqual(step(mounts[1:]), [])

    def test_the_folders_of_a_volume_that_hold_another_mount_are_made(self):
        mounts = [
            {"name": "data", "mountPath": "/data/", "readOnly": False},
            {"name": "direct", "mountPath": "/data/app.ini", "readOnly": True},
            {"name": "deep", "mountPath": "/data/conf/deep/b.ini", "readOnly": True},
            {"name": "twin", "mountPath": "/data/conf/deep/a.ini", "readOnly": True},
            {"name": "scratch", "mountPath": "/data/run/tmp"},
            {"name": "inner", "mountPath": "/data/run/tmp/own/c.ini", "readOnly": True},
            {"name": "beside", "mountPath": "/database/own/d.ini", "readOnly": True},
        ]
        (found,) = step(mounts)
        path, target, mark, *folders = found["command"][4:]
        self.assertEqual((path, mark), ("/data/", "--"))
        self.assertEqual(folders, [f"{target}/conf/deep", f"{target}/run"])

    def test_a_folder_below_a_filled_folder_is_made_in_its_copy(self):
        mounts = [
            {"name": "own", "mountPath": "/etc/app", "readOnly": False},
            {"name": "settings", "mountPath": "/etc/app/conf/a.ini", "readOnly": True},
        ]
        container = {
            "image": "app:1",
            "resources": RESOURCES,
            "securityContext": {},
            "volumeMounts": mounts,
        }
        (found,) = fill_volumes(container, (), filled=("/etc/app",))
        path, target, mark, folder = found["command"][4:]
        self.assertEqual((path, mark), ("/etc/app", "--"))
        self.assertEqual(folder, f"{target}/conf")
        (mount,) = found["volumeMounts"]
        self.assertNotEqual(target, mount["mountPath"])

    def test_kubernetes_leaves_the_script_as_it_is(self):
        mounts = [{"name": "data", "mountPath": "/data", "readOnly": False}]
        script = step(mounts)[0]["command"][2]
        self.assertEqual(script.replace("$$(", "$("), step_program("fill_volumes.sh"))
        self.assertNotIn("$(", script.replace("$$(", ""))

    def test_the_copy_runs_as_the_app_and_gets_no_capability(self):
        mounts = [{"name": "data", "mountPath": "/data", "readOnly": False}]
        added = {"drop": ["ALL"], "add": ["CHOWN"]}
        for user in (0, 10):
            with self.subTest(user):
                security = {"runAsUser": user, "capabilities": added}
                (found,) = step(mounts, security=security)
                self.assertEqual(
                    found["securityContext"],
                    {"runAsUser": user, "capabilities": {"drop": ["ALL"]}},
                )

    def test_a_claim_with_a_seed_folder_is_filled_by_the_program_of_that_folder(self):
        seed = {"name": "seed", "mountPath": f"/models{SEED}", "readOnly": True}
        mounts = [
            {"name": "data", "mountPath": "/data", "readOnly": False},
            {"name": "models", "mountPath": "/models", "readOnly": True},
            seed,
        ]
        models = {"name": "models", "persistentVolumeClaim": {"claimName": "models"}}
        security = {"runAsUser": 10, "capabilities": {"add": ["CHOWN"]}}
        copy, found = step(mounts, (CLAIM, models), security)
        self.assertEqual(copy["volumeMounts"][0]["name"], "data")
        self.assertEqual(
            found["command"], ["python3", f"/models{SEED}/seed.py", "/models"]
        )
        self.assertEqual(
            found["volumeMounts"], [{"name": "models", "mountPath": "/models"}, seed]
        )
        self.assertEqual(
            found["securityContext"],
            {"runAsUser": 10, "capabilities": {"drop": ["ALL"]}},
        )

    def test_a_seed_folder_beside_no_claim_starts_nothing(self):
        mounts = [
            {"name": "scratch", "mountPath": "/models"},
            {"name": "seed", "mountPath": f"/models{SEED}", "readOnly": True},
        ]
        self.assertEqual(step(mounts, ({"name": "scratch", "emptyDir": {}},)), [])


class TestVolumeGroups(unittest.TestCase):
    SERVICES: ClassVar[dict] = {
        "alone": {"volumes": ["own:/own", "/etc/hosts:/etc/hosts"]},
        "web": {"volumes": ["data:/data", "public:/public"]},
        "worker": {"volumes": [{"source": "data"}, {"source": "cache"}]},
        "beat": {"volumes": ["cache:/cache:ro"]},
        "proxy": {"volumes": ["public:/public"]},
        "bare": {},
    }

    def test_services_tied_through_a_third_one_are_one_group(self):
        first, shared = volume_groups(self.SERVICES, {"own", "data", "public", "cache"})
        self.assertEqual(
            dict.fromkeys(("web", "worker", "beat", "proxy"), "web"), first
        )
        self.assertEqual({"data", "public", "cache"}, shared)

    def test_a_volume_that_several_servers_may_mount_ties_nothing(self):
        first, shared = volume_groups(self.SERVICES, {"own", "cache"})
        self.assertEqual({"worker": "worker", "beat": "worker"}, first)
        self.assertEqual({"cache"}, shared)


class TestDeclaredVolumes(unittest.TestCase):
    MODEL: ClassVar[dict] = {
        "services": {
            "app": {"volumes": ["data:/data", "/etc/hosts:/etc/hosts"]},
            "worker": {"volumes": [{"source": "data"}, {"source": "cache"}]},
        },
        "volumes": {"data": {}, "cache": {}},
    }

    def sizes(self, services):
        found = declared_volumes(
            "web-app-x", self.MODEL, services, "app", {"replicated": "own"}
        )
        return {name: int(volume.size) for name, volume in found.items()}

    def test_the_largest_size_of_a_shared_volume_wins(self):
        services = {"app": {"min_storage": "2GB"}, "worker": {"min_storage": "5GB"}}
        self.assertEqual(
            self.sizes(services), {"data": to_bytes("5GB"), "cache": to_bytes("5GB")}
        )

    def test_a_service_without_a_size_takes_the_one_of_the_primary(self):
        self.assertEqual(
            self.sizes({"app": {"min_storage": "2GB"}}),
            {"data": to_bytes("2GB"), "cache": to_bytes("2GB")},
        )

    def test_a_volume_without_any_size_is_refused(self):
        with self.assertRaisesRegex(RenderError, "min_storage"):
            self.sizes({})


if __name__ == "__main__":
    unittest.main()
