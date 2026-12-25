# covers: roles/svc-storage-nfs-server/tasks/03_controller_mount.yml
import unittest

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = (
    PROJECT_ROOT
    / "roles"
    / "svc-storage-nfs-server"
    / "tasks"
    / "03_controller_mount.yml"
)
MOUNT_POINT = "/var/lib/infinito"
WANTED = "172.30.0.10:/srv/nfs/state"
_ENV = NativeEnvironment(undefined=StrictUndefined)


class _RefusedError(Exception):
    pass


def _deploy(source: str) -> tuple[str, bool]:
    """Play the tasks on a controller whose server admits WANTED only.

    Args:
        source: what is mounted before the deploy, empty when nothing is.

    Returns:
        What is mounted afterwards, and whether the deploy released a mount.

    Raises:
        _RefusedError: a task used the mount point while a source the server does
            not admit was mounted there.
    """
    facts = {
        "DIR_VAR_LIB": MOUNT_POINT,
        "STORAGE_NFS_CONTROLLER_SRC": WANTED,
        "_ctrl_premount_state": {
            "stdout": "STATE=mounted\n" if source else "STATE=empty\n"
        },
        "_ctrl_mount_src": {"stdout": f"{source}\n"},
    }
    mounted, released = source, False
    for task in load_yaml_any(str(TASKS)):
        mount = task.get("ansible.posix.mount")
        options = mount or task.get("ansible.builtin.file")
        if options is None or not all(
            _ENV.compile_expression(condition)(**facts)
            for condition in task.get("when", [])
        ):
            continue
        if mount and "src" not in mount:
            mounted, released = "", True
        elif mounted not in ("", WANTED):
            raise _RefusedError(task["name"])
        elif mount:
            mounted = _ENV.from_string(mount["src"]).render(facts)
    return mounted, released


class TestControllerMount(unittest.TestCase):
    def test_a_mount_the_server_no_longer_admits_gives_way(self) -> None:
        mounted, released = _deploy("127.0.0.1:/srv/nfs/state")
        self.assertTrue(released)
        self.assertEqual(mounted, WANTED)

    def test_an_admitted_mount_and_an_empty_folder_are_not_released(self) -> None:
        for source in (WANTED, ""):
            with self.subTest(source=source):
                mounted, released = _deploy(source)
                self.assertFalse(released)
                self.assertEqual(mounted, WANTED)


if __name__ == "__main__":
    unittest.main()
