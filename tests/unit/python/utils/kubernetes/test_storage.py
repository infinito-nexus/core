import os
import subprocess
import tempfile
import unittest
from pathlib import Path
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


class TestFill(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.image, self.volume = self.root / "image", self.root / "volume"
        (self.image / "deep").mkdir(parents=True)
        (self.image / ".hidden").write_text("dot")
        (self.image / "deep" / "run.sh").write_text("new")
        (self.image / "deep" / "run.sh").chmod(0o750)
        self.volume.mkdir()

    def fill(self, *pairs, uid="10"):
        tools = self.root / "bin"
        tools.mkdir(exist_ok=True)
        (tools / "id").write_text(f"#!/bin/sh\necho {uid}\n")
        (tools / "id").chmod(0o755)
        return subprocess.run(
            ["sh", "-c", FILL, "sh", *map(str, pairs or (self.image, self.volume))],
            env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
        )

    def held(self, folder=None):
        folder = folder or self.volume
        return sorted(
            str(item.relative_to(folder))
            for item in folder.rglob("*")
            if item.is_file()
        )

    def test_an_empty_volume_gets_the_files_of_the_image(self):
        for uid in ("0", "10"):
            for beside in ((), ("lost+found",)):
                with self.subTest(uid=uid, beside=beside):
                    volume = self.root / f"volume-{uid}-{len(beside)}"
                    volume.mkdir()
                    for name in beside:
                        (volume / name).mkdir()
                    done = self.fill(self.image, volume, uid=uid)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(self.held(volume), [".hidden", "deep/run.sh"])
                    self.assertTrue(os.access(volume / "deep" / "run.sh", os.X_OK))

    def test_a_volume_in_use_is_left_alone(self):
        (self.volume / "own").write_text("kept")
        self.assertEqual(self.fill().returncode, 0)
        self.assertEqual(self.held(), ["own"])

    def test_a_mark_the_step_did_not_leave_starts_no_copy(self):
        (self.volume / "own").write_text("kept")
        mark = self.volume / ".infinito-filling"
        mark.mkdir()
        self.assertEqual(self.fill().returncode, 0)
        mark.rmdir()
        mark.symlink_to("/etc/passwd")
        self.assertEqual(self.fill().returncode, 0)
        self.assertNotIn(".hidden", self.held())

    def test_a_volume_that_cannot_be_listed_is_not_touched(self):
        (self.root / "bin").mkdir()
        broken = self.root / "bin" / "ls"
        broken.write_text("#!/bin/sh\nexit 2\n")
        broken.chmod(0o755)
        self.assertNotEqual(self.fill().returncode, 0)
        self.assertEqual(self.held(), [])

    def test_a_file_the_app_deleted_stays_deleted(self):
        self.fill()
        (self.volume / ".hidden").unlink()
        self.fill()
        self.assertEqual(self.held(), ["deep/run.sh"])

    def test_a_copy_that_broke_off_is_finished(self):
        (self.root / "bin").mkdir()
        broken = self.root / "bin" / "cp"
        broken.write_text(
            '#!/bin/sh\n: >"$3/.hidden"\nchmod 444 "$3/.hidden"\nexit 1\n'
        )
        broken.chmod(0o755)
        self.assertNotEqual(self.fill().returncode, 0)
        broken.unlink()
        self.assertEqual(self.fill().returncode, 0)
        self.assertEqual((self.volume / ".hidden").read_text(), "dot")
        self.assertEqual(self.held(), [".hidden", "deep/run.sh"])

    def test_a_path_the_image_does_not_hold_leaves_the_volume_empty(self):
        second = self.root / "second"
        second.mkdir()
        done = self.fill(self.root / "absent", self.volume, self.image, second)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.held(), [])
        self.assertEqual(self.held(second), [".hidden", "deep/run.sh"])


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
