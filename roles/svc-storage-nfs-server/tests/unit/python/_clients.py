from __future__ import annotations

import importlib.util

from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_DEFAULTS_MAIN, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-storage-nfs-server"
SETTING = "SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS"
EXPORT_BASE = "/srv/nfs"
STATE_PATH = "/srv/nfs/infinito-state"


def role_filters() -> dict:
    spec = importlib.util.spec_from_file_location(
        "nfs_server_clients", ROLE / "filter_plugins" / "nfs_clients.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()


def prepare_tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks" / "01_prepare.yml"))


def shipped_extra() -> list:
    return load_yaml_any(str(ROLE / ROLE_FILE_DEFAULTS_MAIN))[SETTING]


def lookup_runs(
    register: str, groups: dict[str, list[str]], server: str
) -> list[tuple[str, str]]:
    """
    Args:
        register: the variable the lookup task stores its answer in.
        groups: the hosts of every inventory group.
        server: the host the role runs for.

    Returns:
        Per run of the task, the host it runs on and the interpreter it calls.
    """
    (task,) = (task for task in prepare_tasks() if task.get("register") == register)
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters["unique"] = lambda values: list(dict.fromkeys(values))
    hosts = {server}.union(*groups.values())
    facts = {
        "groups": groups,
        "inventory_hostname": server,
        "ansible_playbook_python": "/controller/python",
        "hostvars": {
            host: {"ansible_python_interpreter": f"/{host}/python"} for host in hosts
        },
    }
    items = (
        env.from_string(task["loop"].strip()).render(facts) if "loop" in task else [""]
    )
    return [
        tuple(
            env.from_string(expression).render(facts, item=item)
            for expression in (
                task.get("delegate_to", "{{ inventory_hostname }}"),
                task["ansible.builtin.script"]["executable"],
            )
        )
        for item in items
    ]


def allowed_clients(nodes: list[str], extra: object) -> list[str]:
    """
    Args:
        nodes: the address each storage node reports, in loop order.
        extra: the value of ``SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS``.
    """
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters.update(role_filters())
    (expression,) = (
        task["ansible.builtin.set_fact"]["svc_storage_nfs_server_allowed_ips"]
        for task in prepare_tasks()
        if "svc_storage_nfs_server_allowed_ips"
        in (task.get("ansible.builtin.set_fact") or {})
    )
    return env.from_string(expression.strip()).render(
        svc_storage_nfs_server_node_addresses={
            "results": [{"stdout": f"{node}\r\n"} for node in nodes]
        },
        **{SETTING: extra},
    )


def render(template: str, clients: list[str], extra: object) -> str:
    """
    Args:
        template: file name below the role's ``templates``.
        clients: the result of ``allowed_clients``.
        extra: the value of ``SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS``.
    """
    env = Environment(
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    answers = {"nfs_export_base": EXPORT_BASE, "debug": False}
    options = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    return env.from_string(read_text(str(ROLE / "templates" / template))).render(
        lookup=lambda kind: answers[kind],
        SOFTWARE_NAME="Infinito.Nexus",
        STORAGE_NFS_STATE_PATH=STATE_PATH,
        SVC_STORAGE_NFS_SERVER_MINOR_VERSIONS="0, 1, 2",
        SVC_STORAGE_NFS_SERVER_STATE_EXPORT_OPTIONS=options[
            "SVC_STORAGE_NFS_SERVER_STATE_EXPORT_OPTIONS"
        ],
        svc_storage_nfs_server_allowed_ips=clients,
        **{SETTING: extra},
    )
