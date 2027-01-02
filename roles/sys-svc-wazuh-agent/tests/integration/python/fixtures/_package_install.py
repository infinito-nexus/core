"""
Args:
    FAKE_WORLD: see ``_world.py``.
    FAKE_HOME: Directory the package brings.
    FAKE_AUTH: Program the package brings as its enrolment tool.
"""

import os
import shutil
from pathlib import Path

from _world import world
from ansible.plugins.action import ActionBase
from ansible.template import trust_as_template

from utils.packages.facts import distribution_and_family
from utils.packages.registry import build_registry, project_root_from_env, resolve


def _unpack(home: Path) -> None:
    for folder in ("bin", "etc", "var/run", "var/incoming"):
        (home / folder).mkdir(parents=True, exist_ok=True)
    (home / "var/incoming").chmod(0o770)
    shutil.copy(os.environ["FAKE_AUTH"], home / "bin/wazuh-agent-auth")


class ActionModule(ActionBase):
    def run(self, tmp=None, task_vars=None):
        super().run(tmp, task_vars)
        package = self._task.args["id"]
        state = self._task.args.get("state", "present")
        version = self._version(package, task_vars) if state == "present" else None
        with world() as held:
            changed = held["packages"].get(package) != version
            if self._task.check_mode:
                return {"changed": changed}
            if held["lock"]["seconds"]:
                return {
                    "failed": True,
                    "msg": "Could not get lock /var/lib/dpkg/lock-frontend",
                }
            held["calls"].append(f"package {state} {package}")
            held["packages"][package] = version
            held["unit"]["installed"] = version is not None
            if changed and version is not None:
                _unpack(Path(os.environ["FAKE_HOME"]))
        return {"changed": changed}

    def _version(self, package, task_vars):
        spec = resolve(
            build_registry(project_root_from_env())[package],
            *distribution_and_family(task_vars["ansible_facts"]),
        )
        return self._templar.template(trust_as_template(spec.version))
