from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FEW_ROLES = Path(__file__).parent / "fixtures" / "_few_roles.py"


def by_group(hosts: Mapping[str, Iterable[str]]) -> dict[str, list[str]]:
    """
    Args:
        hosts: the groups of every host.

    Returns:
        The hosts of every group, in the order they were given.
    """
    groups: dict[str, list[str]] = {}
    for host, joined in hosts.items():
        for group in joined:
            groups.setdefault(group, []).append(host)
    return groups


def write_inventory(
    work: Path,
    groups: Mapping[str, Iterable[str]],
    hosts: Mapping[str, Mapping[str, object]],
) -> None:
    """
    Args:
        work: the folder the play runs in.
        groups: the hosts of every group.
        hosts: the variables of every host of the inventory, each of which is
            this machine.
    """
    local = {
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
    }
    dump_yaml(
        work / "inventory.yml",
        {
            "all": {
                "hosts": {host: {**local, **own} for host, own in hosts.items()},
                "children": {
                    group: {"hosts": {host: {} for host in members}}
                    for group, members in groups.items()
                },
            }
        },
    )


def only_roles(work: Path, *names: str) -> dict[str, str]:
    """
    Args:
        work: the folder the play runs in.
        names: the roles whose settings the play reads.

    Returns:
        The environment in which a play renders the settings of these roles
        and of no other.
    """
    roles, callbacks = work / "few" / "roles", work / "few" / "callbacks"
    roles.mkdir(parents=True)
    callbacks.mkdir()
    (callbacks / "few_roles.py").symlink_to(FEW_ROLES)
    for name in names:
        (roles / name).symlink_to(PROJECT_ROOT / "roles" / name)
    plugins = f"{callbacks}:{PROJECT_ROOT / 'plugins/callback'}"
    return {"ANSIBLE_CALLBACK_PLUGINS": plugins, "FAKE_ROLES": str(roles)}


def run_plays(
    work: Path,
    plays: list[dict],
    variables: Mapping[str, object],
    *options: str,
    **environment: str,
) -> tuple[bool, str]:
    """
    Args:
        work: the folder with the inventory, which the play runs in.
        plays: the plays, in order.
        variables: the variables of ``ansible-playbook -e``.
        options: more options of ``ansible-playbook``.
        environment: what the programs of the play find in their environment.

    Returns:
        Whether the plays are green, and all they printed.
    """
    dump_yaml(work / "play.yml", plays)
    (work / "extra.json").write_text(json.dumps(variables))
    done = subprocess.run(
        [
            *(str(PLAYBOOK), "-i", "inventory.yml", "-e", "@extra.json"),
            *(*options, "play.yml"),
        ],
        cwd=work,
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_NOCOLOR": "1",
            "PYTHONPATH": str(PROJECT_ROOT),
            **environment,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode == 0, done.stdout + done.stderr
