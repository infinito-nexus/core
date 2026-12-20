"""Shared fixtures of the sys-sysctl unit tests: the role's variables rendered
by a Jinja stand-in for Ansible, the consumers' effective parameters and the
real ``ansible.posix.sysctl`` module run against a temporary file."""

import contextlib
import importlib.util
import io
import itertools
import json
import posixpath
import re
import traceback
from pathlib import Path

import ansible_collections.ansible.posix as ansible_posix
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.module_utils.testing import patch_module_args
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / "sys-sysctl"
CORE_KEY = "kernel.core_pattern"
INCLUDE_MODULES = ("include_role", "ansible.builtin.include_role")
VENDOR_DROPINS = ("10-coredump-debian.conf", "50-coredump.conf")
CORENAME_MAX_SIZE = 128
IDENTIFIER = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
NAMESPACED_KEYS = (
    "net.ipv4.ip_forward",
    "net.ipv4.conf.all.rp_filter",
    "kernel.shmmax",
    "kernel.shm_rmid_forced",
    "kernel.msgmnb",
    "kernel.msg_next_id",
    "kernel.sem",
    "kernel.sem_next_id",
    "fs.mqueue.msg_max",
    "kernel.hostname",
    "kernel.domainname",
)
GLOBAL_KEYS = (
    "kernel.core_pattern",
    "vm.max_map_count",
    "fs.inotify.max_user_watches",
    "kernel.pid_max",
    "kernel.semx",
    "kernel.hostname_extra",
    "network.foo",
)
OLD_CONSUMERS = {
    "web-app-wazuh": {
        "parameters": {"vm.max_map_count": "262144"},
        "file": "/etc/sysctl.d/99-wazuh-indexer.conf",
        "in_container": {},
    },
    "svc-runner": {
        "parameters": {
            "fs.inotify.max_user_instances": "8192",
            "fs.inotify.max_user_watches": "524288",
            "fs.inotify.max_queued_events": "65536",
        },
        "file": "/etc/sysctl.d/99-runner.conf",
        "in_container": {},
    },
    "svc-net-wireguard": {
        "parameters": {"net.ipv4.ip_forward": "1"},
        "file": "/etc/sysctl.conf",
        "in_container": {"net.ipv4.ip_forward": "1"},
    },
}
ADDED_PARAMETERS = {
    "svc-runner": {"vm.max_map_count": "262144"},
}
OLD_INCLUDE_CONTEXT = {
    "svc-net-wireguard": {"WIREGUARD_IS_HUB": True, "WIREGUARD_PROVIDER_SCOPED": False},
}
MAP_COUNT_KEY = "vm.max_map_count"
MAP_COUNT_FLOOR = 262144
SEARCH_ENGINE_CONSUMERS = {
    "svc-db-elasticsearch": "/etc/sysctl.d/99-elasticsearch.conf",
    "web-app-zammad": "/etc/sysctl.d/99-zammad.conf",
    "web-app-magento": "/etc/sysctl.d/99-magento.conf",
    "web-app-shopware": "/etc/sysctl.d/99-shopware.conf",
}
CONSUMER_PREFIX = {
    "web-app-wazuh": "WAZUH",
    "svc-runner": "RUNNER",
    "svc-net-wireguard": "WIREGUARD",
    "svc-db-elasticsearch": "ELASTICSEARCH",
    "web-app-zammad": "ZAMMAD",
    "web-app-magento": "MAGENTO",
    "web-app-shopware": "SHOPWARE",
}
STACK_STAGE = "tasks/utils/stack/stage.yml"
CONSUMER_TASKS = {"web-app-magento": STACK_STAGE, "web-app-shopware": STACK_STAGE}
HANDED = {
    "sys_sysctl_owner": "OWNER",
    "sys_sysctl_parameters": "PARAMETERS",
    "sys_sysctl_retired_files": "RETIRED_FILES",
}
SYSCTL_MODULE = (
    Path(next(iter(ansible_posix.__path__))) / "plugins" / "modules" / "sysctl.py"
)
_SPEC = importlib.util.spec_from_file_location("sys_sysctl_posix_module", SYSCTL_MODULE)
SYSCTL = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SYSCTL)


def _env():
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["path_join"] = lambda parts: posixpath.join(*parts)
    env.filters["dirname"] = posixpath.dirname
    env.filters["bool"] = boolean
    env.filters["entity_name"] = entity_name
    env.filters["dict2items"] = lambda d: [{"key": k, "value": v} for k, v in d.items()]
    env.filters["items2dict"] = lambda items: {i["key"]: i["value"] for i in items}
    env.filters["product"] = lambda a, b: list(itertools.product(a, b))
    env.tests["match"] = lambda value, pattern: re.match(pattern, value) is not None
    return env


def _role_vars():
    paths = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/05_paths.yml"))
    merged = {"DIR_VAR_LIB": paths["DIR_VAR_LIB"]}
    merged.update(load_yaml_any(str(ROLE / ROLE_FILE_DEFAULTS_MAIN)))
    merged.update(load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN)))
    return merged


def _render(value, context, env):
    if isinstance(value, str) and "{{" in value:
        expression = value.strip()
        if expression.startswith("{{") and expression.endswith("}}"):
            return env.compile_expression(expression[2:-2])(**context)
        return env.from_string(value).render(**context)
    if isinstance(value, dict):
        return {k: _render(v, context, env) for k, v in value.items()}
    return value


def _resolve(overrides=None, handler_exists=True, in_container=False):
    env = _env()
    context = dict(_role_vars())
    context.update(
        DOCKER_IN_CONTAINER=in_container,
        sys_sysctl_core_handler={"stat": {"exists": handler_exists}},
    )
    context.update(overrides or {})
    pending, done = dict(context), {}
    while pending:
        ready = [
            key
            for key, value in pending.items()
            if not (set(IDENTIFIER.findall(json.dumps(value))) & set(pending)) - {key}
        ]
        if not ready:
            raise AssertionError(f"unresolvable variables: {sorted(pending)}")
        for key in ready:
            done[key] = _render(pending.pop(key), done, env)
    return done


def _writable_keys(parameters, in_container):
    resolved = _resolve(
        {"sys_sysctl_parameters": parameters}, in_container=in_container
    )
    return {item["key"] for item in resolved["sys_sysctl_writable"]}


def _tasks():
    return load_yaml_any(str(ROLE / ROLE_FILE_TASKS_MAIN))


def _sorts_last(dropin):
    return all(posixpath.basename(dropin) > vendor for vendor in VENDOR_DROPINS)


def _map_count_floor_met(applied):
    return int(applied.get(MAP_COUNT_KEY, 0)) >= MAP_COUNT_FLOOR


def _consumer_vars(role):
    return load_yaml_any(str(ROLES / role / ROLE_FILE_VARS_MAIN))


def _sysctl_includes(role):
    """
    Args:
        role: a consumer role of sys-sysctl.

    Returns:
        The vars of every task in its consumer task file that includes sys-sysctl.
    """
    pending = list(
        load_yaml_any(str(ROLES / role / CONSUMER_TASKS.get(role, "tasks/00_core.yml")))
    )
    found = []
    while pending:
        task = pending.pop(0)
        for key in ("block", "rescue", "always"):
            pending.extend(task.get(key) or [])
        include = task.get("ansible.builtin.include_role") or task.get("include_role")
        if isinstance(include, dict) and include.get("name") == "sys-sysctl":
            found.append(task.get("vars", {}))
    return found


def _consumer_effect(role, in_container):
    raw = _consumer_vars(role)
    prefix = CONSUMER_PREFIX[role]
    env = _env()
    owner = env.from_string(raw[f"{prefix}_SYSCTL_OWNER"]).render(
        application_id=raw["application_id"]
    )
    parameters = _render(
        raw[f"{prefix}_SYSCTL_PARAMETERS"], OLD_INCLUDE_CONTEXT.get(role, {}), env
    )
    retired = raw.get(f"{prefix}_SYSCTL_RETIRED_FILES", [])
    resolved = _resolve(
        {
            "sys_sysctl_owner": owner,
            "sys_sysctl_parameters": parameters,
            "sys_sysctl_retired_files": retired,
        },
        in_container=in_container,
    )
    applied = {i["key"]: i["value"] for i in resolved["sys_sysctl_writable"]}
    return parameters, resolved["sys_sysctl_file"], retired, applied


def _differences(role, old):
    parameters, dropin, retired, applied_host = _consumer_effect(role, False)
    _p, _d, _r, applied_container = _consumer_effect(role, True)
    issues = []
    if parameters != old["parameters"] or applied_host != old["parameters"]:
        issues.append("host values")
    if applied_container != old["in_container"]:
        issues.append("container behaviour")
    if dropin != old["file"] and old["file"] not in retired:
        issues.append("old file neither reused nor retired")
    return issues


def _run_sysctl_module(sysctl_file, value, state="present", name=CORE_KEY):
    args = {
        "name": name,
        "sysctl_file": str(sysctl_file),
        "state": state,
        "sysctl_set": False,
        "reload": False,
    }
    if state == "present":
        args["value"] = value
    out = io.StringIO()
    try:
        with (
            patch_module_args(args),
            contextlib.redirect_stdout(out),
            contextlib.suppress(SystemExit),
        ):
            SYSCTL.main()
    except OSError:
        return {"failed": True, "msg": traceback.format_exc()}
    return json.loads(out.getvalue())


def _replay(tasks, context, root):
    """Replays the directory and persist steps of ``tasks`` in their order.

    Args:
        tasks: role tasks as loaded from tasks/main.yml.
        context: resolved role variables the tasks render against.
        root: temporary directory every created path must stay inside.

    Returns:
        The result of every persist call, in order.
    """
    env = _env()
    results = []
    for task in tasks:
        when = task.get("when")
        if when and not env.compile_expression(when)(**context):
            continue
        directory = task.get("ansible.builtin.file", {})
        if directory.get("state") == "directory":
            path = Path(_render(directory["path"], context, env))
            if not path.is_relative_to(root):
                raise AssertionError(f"{path} escapes {root}")
            path.mkdir(parents=True, exist_ok=True)
            path.chmod(int(_render(directory["mode"], context, env), 8))
        persist = task.get("ansible.posix.sysctl", {})
        if persist.get("state") == "present":
            dropin = _render(persist["sysctl_file"], context, env)
            results.extend(
                _run_sysctl_module(dropin, item["value"], name=item["key"])
                for item in _render(task["loop"], context, env)
            )
    return results


def _hub_context(root):
    return _resolve(
        {
            "sys_sysctl_owner": "wireguard",
            "sys_sysctl_parameters": {"net.ipv4.ip_forward": "1"},
            "sys_sysctl_file": str(root / "etc/sysctl.d/99-wireguard.conf"),
        },
        in_container=True,
    )
