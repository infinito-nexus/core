import re
import unittest

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "sys-svc-container"
FIRST_STABLE_READDIR = (1, 16)
RELEASES = "https://github.com/containers/fuse-overlayfs/releases/download"
VAR_NAMES = (
    "SYS_SVC_CONTAINER_FUSE_OVERLAYFS",
    "SYS_SVC_CONTAINER_FUSE_OVERLAYFS_SHA256",
    "SYS_SVC_CONTAINER_FUSE_OVERLAYFS_URL",
    "SYS_SVC_CONTAINER_FUSE_OVERLAYFS_BINARY",
)


def load(relative):
    """
    Args:
        relative: path of a YAML file inside the role.

    Returns:
        The parsed document.
    """
    return load_yaml_any(ROLE / relative)


def pin():
    """
    Returns:
        The ``fuse_overlayfs`` entry of the role's ``meta/services.yml``.
    """
    return load(ROLE_FILE_META_SERVICES)["fuse_overlayfs"]


def render(architecture):
    """
    Args:
        architecture: ``ansible_facts['architecture']`` of the target host.

    Returns:
        The shadow task's ``get_url_retry`` arguments rendered as Ansible would
        on that host, whether its ``when`` holds there, and the raw task.
    """
    services = load(ROLE_FILE_META_SERVICES)
    templates = load(ROLE_FILE_VARS_MAIN)

    def lookup(kind, application_id, path):
        """
        Args:
            kind: lookup plugin name, ``config`` only.
            application_id: role the key belongs to.
            path: dotted key below the role's config.

        Returns:
            The value at ``path`` in this role's ``meta/services.yml``.
        """
        assert (kind, application_id) == ("config", "sys-svc-container")
        node = {"services": services}
        for part in path.split("."):
            node = node[part]
        return node

    env = NativeEnvironment(undefined=StrictUndefined)
    context = {"lookup": lookup, "ansible_facts": {"architecture": architecture}}
    for name in VAR_NAMES:
        context[name] = env.from_string(templates[name].strip()).render(context)
    task = next(
        task
        for task in load("tasks/02_docker_in_docker.yml")
        if "get_url_retry" in task
        and "FUSE_OVERLAYFS" in str(task["get_url_retry"].get("dest", ""))
    )
    args = {
        key: env.from_string(str(value)).render(context)
        for key, value in task["get_url_retry"].items()
    }
    runs = env.from_string("{{ " + task["when"] + " }}").render(context)
    return args, runs, task


class TestFuseOverlayfsRelease(unittest.TestCase):
    def test_pinned_release_lists_large_directories_once(self):
        match = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)?", pin()["version"])
        self.assertIsNotNone(match, pin()["version"])
        self.assertGreaterEqual(
            tuple(int(part) for part in match.groups()), FIRST_STABLE_READDIR
        )

    def test_pinned_architectures_fetch_the_release_asset_by_digest(self):
        version = pin()["version"]
        for architecture in ("x86_64", "aarch64"):
            with self.subTest(architecture=architecture):
                args, runs, task = render(architecture)
                self.assertTrue(runs)
                self.assertEqual(
                    args["url"],
                    f"{RELEASES}/v{version}/fuse-overlayfs-{architecture}",
                )
                self.assertRegex(args["checksum"], r"^sha256:[0-9a-f]{64}$")
                self.assertEqual(args["dest"], "/usr/local/bin/fuse-overlayfs")
                self.assertEqual(task["notify"], "container-manager-restart")

    def test_architecture_without_a_pinned_asset_keeps_the_distro_package(self):
        _, runs, _ = render("armv6l")
        self.assertFalse(runs)

    def test_updater_moves_every_digest_with_the_version(self):
        entry = pin()
        moved = {item["checksum_key"] for item in entry["update"]}
        pinned = {key for key in entry if key.startswith("sha256_")}
        self.assertEqual(moved, pinned)
        for item in entry["update"]:
            architecture = item["checksum_key"].removeprefix("sha256_")
            self.assertEqual(item["checksum_url"], entry[f"url_{architecture}"])


if __name__ == "__main__":
    unittest.main()
