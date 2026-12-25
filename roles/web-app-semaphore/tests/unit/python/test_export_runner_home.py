# covers: group_vars/** library/** plugins/** roles/** templates/** roles/web-app-semaphore/tests/unit/*/** utils/**
from __future__ import annotations

import copy
import posixpath
import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._volumes import ROLE, load_volumes

EXPORT_RUNNER = "export-runner"
EXPORT_ENV = ROLE / "templates" / "env" / "export-runner.j2"
HOME_LINE = re.compile(r"^HOME=\{\{ (?P<name>\w+) \}\}$", re.MULTILINE)
VOLUME_TARGET = re.compile(
    r"^\{\{ lookup\('volume', application_id, '(?P<volume>\w+)'\)\.target \}\}$"
)


def tmpfs_targets(volumes: dict, service: str) -> dict[str, str]:
    """
    Args:
        volumes: the role's ``meta/volumes.yml``.
        service: a service of the role.

    Returns:
        ``{volume: target}`` of every tmpfs the service mounts.
    """
    return {
        name: posixpath.normpath(str(mount["target"]))
        for name, entry in volumes.items()
        if isinstance(entry, dict) and entry.get("type") == "tmpfs"
        for mount in entry.get("mounts") or []
        if mount.get("service") == service
    }


def home_findings(env: str, variables: dict, volumes: dict) -> list[str]:
    """
    Args:
        env: the export runner's env template.
        variables: the role's ``vars/main.yml``.
        volumes: the role's ``meta/volumes.yml``.

    Returns:
        Why the HOME the export runner's tasks get could sit on a tmpfs that
        mounts over a directory of the runner image: such a tmpfs takes the
        image directory's mode under ``docker stack deploy``, which drops the
        tmpfs ``mode``, and is then owned by root.
    """
    line = HOME_LINE.search(env)
    if not line:
        return ["the env sets no HOME, so HOME is the account home the image creates"]
    reference = VOLUME_TARGET.match(str(variables.get(line["name"], "")))
    if not reference:
        return [f"{line['name']} is no target of a volume of meta/volumes.yml"]
    tmpfs = tmpfs_targets(volumes, EXPORT_RUNNER)
    home = tmpfs.get(reference["volume"])
    if home is None:
        return [f"{reference['volume']} is no tmpfs of the {EXPORT_RUNNER}"]
    if not any(
        home.startswith(parent.rstrip("/") + "/")
        for name, parent in tmpfs.items()
        if name != reference["volume"]
    ):
        return [f"HOME {home} lies in no other tmpfs of the {EXPORT_RUNNER}"]
    return []


class ExportRunnerHomeTests(unittest.TestCase):
    def setUp(self):
        self.env = read_text(str(EXPORT_ENV))
        self.variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
        self.volumes = load_volumes()

    def test_the_home_is_a_tmpfs_inside_another_tmpfs_of_the_runner(self):
        self.assertEqual(home_findings(self.env, self.variables, self.volumes), [])

    def test_negative_control_an_env_without_home_falls_back_to_the_image_home(self):
        env = HOME_LINE.sub("", self.env)
        self.assertEqual(
            home_findings(env, self.variables, self.volumes),
            ["the env sets no HOME, so HOME is the account home the image creates"],
        )

    def test_negative_control_a_home_tmpfs_on_the_root_is_found(self):
        volumes = copy.deepcopy(self.volumes)
        for mount in volumes["semaphore_export_runner_home"]["mounts"]:
            mount["target"] = "/home/semaphore-runner"
        self.assertEqual(
            home_findings(self.env, self.variables, volumes),
            [
                f"HOME /home/semaphore-runner lies in no other tmpfs of the {EXPORT_RUNNER}"
            ],
        )


if __name__ == "__main__":
    unittest.main()
