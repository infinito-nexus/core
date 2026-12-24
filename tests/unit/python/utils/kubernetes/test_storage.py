import unittest
from typing import ClassVar

from utils.kubernetes.errors import RenderError
from utils.kubernetes.storage import FILL, declared_volumes, fill_volumes
from utils.sizes import to_bytes

RESOURCES = {"requests": {"memory": "1"}, "limits": {"memory": "2"}}
CLAIM = {"name": "data", "persistentVolumeClaim": {"claimName": "data"}}


def step(mounts, volumes=(CLAIM,), account=None):
    container = {"image": "app:1", "resources": RESOURCES, "volumeMounts": mounts}
    return fill_volumes(container, volumes, account or {})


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

    def test_kubernetes_leaves_the_script_as_it_is(self):
        mounts = [{"name": "data", "mountPath": "/data", "readOnly": False}]
        script = step(mounts)[0]["command"][2]
        self.assertEqual(script.replace("$$(", "$("), FILL)
        self.assertNotIn("$(", script.replace("$$(", ""))

    def test_root_copies_only_where_the_role_names_no_other_user(self):
        mounts = [{"name": "data", "mountPath": "/data", "readOnly": False}]
        for account, user in (
            ({}, 0),
            ({"runAsUser": 0, "runAsGroup": 0}, 0),
            ({"runAsUser": 10}, 10),
        ):
            with self.subTest(account):
                security = step(mounts, account=account)[0]["securityContext"]
                self.assertEqual(security["runAsUser"], user)
                self.assertEqual("capabilities" in security, user == 0)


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
