from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import tempfile
import tomllib
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from jinja2 import Environment, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.compose_restart import LookupModule as ComposeRestart
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.networks.render import render_compose_networks, render_container_networks
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

from .files._semaphore_fake import (
    FakeSemaphore,
    load_project,
    platform_spec,
    workspace_spec,
)
from .test_runner_isolation import reaper_findings

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
COMPOSE = ROLE / "templates" / "workspace" / "compose.yml.j2"
DOCKERFILE = ROLE / "files" / "runner" / "Dockerfile"
REMOVE = ROLE / "tasks" / "utils" / "workspace" / "runner" / "remove.yml"
REMOVE_MATCH = re.compile(r"grep -F '([^']+)'")
BASE_ARG = "SEMAPHORE_RUNNER_BASE_IMAGE"
BASE_LABEL = "nexus.infinito.semaphore.runner.base"
FINAL_FROM = f"FROM ${{{BASE_ARG}}}\n\n"
CORE_VERSION_FILE = "/usr/local/share/semaphore-runner/core-version"
RUNNER_BUILD = ROLE / "files" / "shell" / "runner" / "build.sh"
SECTION_GUARD = 'section == "[project]" && '
TOOL_FIRST = (
    '[tool.other]\nversion = "0.0.1"\n\n[project]\nname = "infinito"\nversion = "{}"\n'
)
FILTERS = ROLE / "filter_plugins" / "semaphore_workspace.py"
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
VOLUMES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))
SPAWNER = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))[
    "SEMAPHORE_SANDBOX_ENTRYPOINT"
]
WORKSPACE_RUNNERS = [{"service": "runner"}]
ALIAS = "ws-0b6f1c2e-3d4a-4b5c-8d6e-7f8091a2b3c4"
HOME = "/home/runner"
TASK_DIR = "/tmp/semaphore"
TOKEN = "/run/secrets/semaphore-runner-token"
WORKSPACE_DIR = f"/opt/compose/semaphore/workspaces/{ALIAS}"
UID = 64201
CA_TRUST = {
    "cert_host": "/etc/infinito.nexus/ca/root-ca.crt",
    "inject_cert_container": "/tmp/infinito/ca/root-ca.crt",
}
CA_MOUNT = f"{CA_TRUST['cert_host']}:{CA_TRUST['inject_cert_container']}:ro"
EGRESS = "egress:3128"
NETWORK_CONTEXT = {
    "application_id": "web-app-semaphore",
    "deployment_mode": "swarm",
    "registry": {},
    "entity_name": lambda role: role.rsplit("-", 1)[-1],
    "lookup_config": lambda app, path, default: default,
    "lookup_database": lambda app, key: "",
}
LOG_LABEL = "infinito.application"
IMAGE_TAG = f"{ALIAS}-v17.0.0"
APPS = {
    "infinito": {
        "active": True,
        "path": "bash",
        "args": ["/opt/app-control/deploy.sh"],
    },
    "infinito-script": {
        "active": True,
        "path": "bash",
        "args": ["/opt/app-control/script.sh"],
    },
}
RESTART_POLICY = "unless-stopped"


def render_template(path):
    """Args:
    path: a repository-relative template the compose file pulls in.

    Returns:
        The template rendered for the role, the way ``lookup('template')``
        renders it.
    """
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    environment.filters["to_json"] = json.dumps
    return environment.from_string(read_text(str(PROJECT_ROOT / path))).render(
        application_id=NETWORK_CONTEXT["application_id"], DOCKER_LOG_LABEL=LOG_LABEL
    )


def lookup(name, *terms, **kwargs):
    """Args:
    name: the lookup the template calls.
    terms: its positional terms.
    kwargs: its keyword arguments.

    Returns:
        What the lookup renders: the network blocks through the real
        renderers, the restart line of the real ``compose_restart`` in swarm
        mode, the real logging block, an image line from
        ``meta/services.yml`` or one naming the application, service and tag
        it was asked for.
    """
    if name == "compose_restart":
        variables = {
            "DEPLOYMENT_MODE": NETWORK_CONTEXT["deployment_mode"],
            "DOCKER_RESTART_POLICY": RESTART_POLICY,
        }
        return ComposeRestart().run(list(terms), variables=variables, **kwargs)[0]
    if name == "template":
        return render_template(*terms)
    if name == "container_networks":
        return render_container_networks(**NETWORK_CONTEXT, **kwargs)
    if name == "compose_networks":
        return render_compose_networks(
            **{**NETWORK_CONTEXT, "internal": tuple(kwargs.pop("internal"))}, **kwargs
        )
    application, service = terms
    if "version" in kwargs:
        return f'image: "{application}/{service}:{kwargs["version"]}"'
    return f'image: "{SERVICES[service]["image"]}:{SERVICES[service]["version"]}"'


def load_filters():
    """Returns:
    The module ``filter_plugins/semaphore_workspace.py``.
    """
    spec = spec_from_file_location("semaphore_workspace_filters", str(FILTERS))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def proxy_env(egress):
    """Args:
    egress: ``SEMAPHORE_WORKSPACE_EGRESS``, ``<name>:<port>``.

    Returns:
        ``SEMAPHORE_RUNNER_PROXY_ENV`` of ``vars/main.yml`` rendered for it.
    """
    variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
    return {
        name: Environment(autoescape=select_autoescape(default_for_string=False))
        .from_string(value)
        .render(SEMAPHORE_WORKSPACE_EGRESS=egress)
        for name, value in variables["SEMAPHORE_RUNNER_PROXY_ENV"].items()
    }


def image_env():
    """Returns:
    ``SEMAPHORE_RUNNER_IMAGE_ENV`` of ``vars/main.yml``.
    """
    variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
    return variables["SEMAPHORE_RUNNER_IMAGE_ENV"]


def render(injected=True):
    """Args:
    injected: what ``lookup('ca_injected', application_id)`` answers.

    Returns:
        The compose project of one workspace runner, parsed.
    """
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters["combine"] = lambda base, extra: {**base, **extra}
    environment.filters["to_json"] = json.dumps
    environment.globals["lookup"] = lambda name, *terms, **kwargs: (
        injected if name == "ca_injected" else lookup(name, *terms, **kwargs)
    )
    text = environment.from_string(read_text(str(COMPOSE))).render(
        application_id="web-app-semaphore",
        CA_TRUST=CA_TRUST,
        semaphore_workspace_alias=ALIAS,
        semaphore_workspace_dir=WORKSPACE_DIR,
        semaphore_workspace_runner_image_tag=IMAGE_TAG,
        semaphore_workspace_runner_base="infinito:v17.0.0",
        semaphore_workspace_runner_uid=UID,
        SEMAPHORE_RUNNER_SERVICE="task-runner",
        SEMAPHORE_RUNNER_BUILD_DIR="/opt/compose/semaphore/runner",
        SEMAPHORE_RUNNER_INPUTS={
            "SEMAPHORE_RUNNER_UID": 64101,
            "SEMAPHORE_RUNNER_TMP": TASK_DIR,
        },
        SEMAPHORE_RUNNER_BASE_ARG="SEMAPHORE_RUNNER_BASE_IMAGE",
        SEMAPHORE_WORKSPACE_USER="runner",
        SEMAPHORE_WORKSPACE_HOME=HOME,
        SEMAPHORE_RUNNER_TMP=TASK_DIR,
        SEMAPHORE_WEB_ROOT="https://semaphore.example.org",
        SEMAPHORE_RUNNER_TOKEN_FILE=TOKEN,
        SEMAPHORE_WORKSPACE_EGRESS=EGRESS,
        SEMAPHORE_RUNNER_PROXY_ENV=proxy_env(EGRESS),
        SEMAPHORE_RUNNER_IMAGE_ENV=image_env(),
        SEMAPHORE_EGRESS_SERVICE="egress",
        SEMAPHORE_EGRESS_CONF_FILE=VOLUMES["semaphore_egress_squid_conf"]["mounts"][0][
            "target"
        ],
        SEMAPHORE_EGRESS_HOSTS_FILE=VOLUMES["semaphore_egress_hosts"]["mounts"][0][
            "target"
        ],
        SEMAPHORE_EGRESS_LOG_DIR=VOLUMES["semaphore_egress_logs"]["mounts"][0][
            "target"
        ],
        SEMAPHORE_WORKSPACE_NETWORK="workspace",
        SEMAPHORE_APPS_JSON=json.dumps(APPS),
    )
    return load_yaml_str(text)


def final_stage_labels(dockerfile, args):
    """Args:
    dockerfile: the text of a multi-stage Dockerfile.
    args: the build arguments the compose build passes.

    Returns:
        The labels of the last stage as Docker renders them: an ``ARG`` above
        the first ``FROM`` does not reach into a stage, so ``${NAME}`` holds
        the passed value only where that stage redeclares ``ARG NAME``.
    """
    declared, labels = set(), {}
    for instruction in dockerfile.replace("\\\n", " ").splitlines():
        keyword, _, rest = instruction.strip().partition(" ")
        if keyword == "FROM":
            declared, labels = set(), {}
        elif keyword == "ARG":
            declared.add(rest.strip())
        elif keyword == "LABEL":
            for key, value in re.findall(r'([\w.-]+)="([^"]*)"', rest):
                labels[key] = re.sub(
                    r"\$\{(\w+)\}",
                    lambda match, declared=declared: (
                        str(args[match.group(1)])
                        if match.group(1) in declared and match.group(1) in args
                        else ""
                    ),
                    value,
                )
    return labels


def recorded_version(script, pyproject):
    """Args:
    script: the text of the runner build script.
    pyproject: the ``pyproject.toml`` text of a base image's core tree.

    Returns:
        What the script's release step records as the core version of that tree.
    """
    with tempfile.TemporaryDirectory() as scratch:
        src = Path(scratch) / "src"
        src.mkdir()
        (src / "pyproject.toml").write_text(pyproject)
        (src / "CHANGELOG.md").write_text("# Changelog\n")
        build = Path(scratch) / "build.sh"
        build.write_text(script)
        release = Path(scratch) / "release"
        subprocess.run(
            ["bash", str(build), "release", str(release)],
            env={**os.environ, "INFINITO_SRC_DIR": str(src)},
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        version = release / Path(CORE_VERSION_FILE).name
        return version.read_text().strip()  # nocheck: cache-read tempdir


def workspace_runner_image(variables, version, base):
    """Args:
    variables: the role vars, possibly planted.
    version: ``WORKSPACE_CORE_VERSION``.
    base: ``WORKSPACE_CORE_BASE``, empty for a release.

    Returns:
        ``(SEMAPHORE_WORKSPACE_RUNNER_BASE, SEMAPHORE_WORKSPACE_RUNNER_IMAGE_TAG)``
        for them.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    environment.filters["regex_replace"] = lambda text, find, by: re.sub(find, by, text)
    context = {
        "SOFTWARE_IMAGE": "infinito",
        "SEMAPHORE_WORKSPACE_ALIAS": ALIAS,
        "WORKSPACE_CORE_BASE": base,
        "WORKSPACE_CORE_VERSION": version,
    }
    base_template = variables["SEMAPHORE_WORKSPACE_RUNNER_BASE"]
    tag_template = variables["SEMAPHORE_WORKSPACE_RUNNER_IMAGE_TAG"]
    image = environment.from_string(base_template).render(context)
    tag = environment.from_string(tag_template).render(
        {
            **context,
            "SEMAPHORE_WORKSPACE_RUNNER_BASE": image,
            "SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX": runner_tag_prefix(variables),
        }
    )
    return image, tag


def runner_tag_prefix(variables):
    """Args:
    variables: the role vars, possibly planted.

    Returns:
        ``SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX`` for the workspace ``ALIAS``.
    """
    return (
        Environment(autoescape=select_autoescape(default_for_string=False))
        .from_string(variables["SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX"])
        .render(SEMAPHORE_WORKSPACE_ALIAS=ALIAS)
    )


def destroyed_images(shell, variables, listed, failing=""):
    """Args:
    shell: the script of the image step of ``runner/remove.yml``, possibly
        planted.
    variables: the role vars.
    listed: the images ``container image ls`` lists on the stack host.
    failing: ``ls``, ``rm`` or ``grep`` for the command that fails, empty for
        none.

    Returns:
        ``(status, removed)``: the exit status of the step under ``bash`` and
        the listed images a ``destroy`` of the workspace ``ALIAS`` removes.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    script = environment.from_string(shell).render(
        SEMAPHORE_RUNNER_LIST_FORMAT=environment.from_string(
            variables["SEMAPHORE_RUNNER_LIST_FORMAT"]
        ).render(),
        SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX=runner_tag_prefix(variables),
        semaphore_workspace_alias=ALIAS,
    )
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        stubs = root / "bin"
        stubs.mkdir()
        (stubs / "container").symlink_to(CONTAINER_STUB)
        if failing == "grep":
            (stubs / "grep").symlink_to(FAILING_GREP)
        (root / "listed").write_text("".join(f"{image}\n" for image in listed))
        status = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
            env={
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "LISTED": str(root / "listed"),
                "REMOVED": str(root / "removed"),
                "FAILING": failing,
            },
        ).returncode
        removed = root / "removed"
        return status, (read_text(str(removed)).split() if removed.exists() else [])


def workspace_runner_base(version):
    """Args:
    version: ``WORKSPACE_CORE_VERSION`` of a release.

    Returns:
        ``SEMAPHORE_WORKSPACE_RUNNER_BASE`` of ``vars/main.yml`` for it.
    """
    variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
    return workspace_runner_image(variables, version, "")[0]


def lockdown_findings(project):
    """Args:
    project: :func:`render`, possibly planted.

    Returns:
        Every property of the runner service that widens its reach.
    """
    runner = project["services"]["runner"]
    mounts = {entry.split(":")[0] for entry in runner.get("tmpfs", [])}
    findings = []
    if runner.get("read_only") is not True:
        findings.append("the root filesystem is writable")
    if not {HOME, TASK_DIR, "/tmp"} <= mounts:
        findings.append(f"the tmpfs mounts are {sorted(mounts)}")
    if runner.get("cap_drop") != ["ALL"] or runner.get("cap_add"):
        findings.append("capabilities are kept")
    if "no-new-privileges:true" not in runner.get("security_opt", []):
        findings.append("no-new-privileges is off")
    if runner.get("extra_hosts"):
        findings.append("the runner has extra hosts")
    if runner.get("privileged"):
        findings.append("the runner is privileged")
    token = f"{WORKSPACE_DIR}/runner.token:{TOKEN}:ro"
    if runner.get("volumes") not in ([token], [token, CA_MOUNT]):
        findings.append(f"the runner mounts {runner.get('volumes')}")
    if sorted(runner.get("networks") or {}) != ["workspace"]:
        findings.append(f"the runner joins {runner.get('networks')}")
    if project["networks"]["workspace"].get("internal") is not True:
        findings.append("the workspace network has a route out")
    gateway = (project["networks"]["workspace"].get("driver_opts") or {}).get(
        "com.docker.network.bridge.gateway_mode_ipv4"
    )
    if gateway != "isolated":
        findings.append("the host answers at the workspace bridge gateway")
    return findings


def egress_findings(project):
    """Args:
    project: :func:`render`, possibly planted.

    Returns:
        Why the egress proxy is not the one member of the workspace network
        with a route out, or not the pinned Squid of ``meta/services.yml``.
    """
    egress = project["services"]["egress"]
    findings = []
    if sorted(egress.get("networks") or {}) != ["default", "workspace"]:
        findings.append(f"the egress proxy joins {egress.get('networks')}")
    if sorted(project["networks"]) != ["workspace"]:
        findings.append(f"the project defines {sorted(project['networks'])}")
    pinned = f"{SERVICES['egress']['image']}:{SERVICES['egress']['version']}"
    if egress.get("image") != pinned:
        findings.append(f"the egress proxy runs {egress.get('image')}")
    if egress.get("cap_add") != ["SETUID", "SETGID"] or egress.get("cap_drop") != [
        "ALL"
    ]:
        findings.append("the egress proxy keeps capabilities beyond SETUID and SETGID")
    if egress.get("read_only") is not True:
        findings.append("the egress proxy writes its root filesystem")
    return findings


RUNNER_UP_TASKS = ROLE / "tasks" / "utils" / "workspace" / "runner" / "up.yml"
UNCHANGED_UP = (
    "#1 [runner internal] load build definition from Dockerfile\n"
    "#5 CACHED\n"
    " Service runner  Building\n"
    " Service runner  Built\n"
    " Container semaphore-ws-1-egress-1  Running\n"
    " Container semaphore-ws-1-runner-1  Running\n"
)
CHANGED_UPS = {
    "first start": " Network semaphore-ws-1_workspace  Created\n"
    " Container semaphore-ws-1-runner-1  Started\n",
    "new image": " Service runner  Built\n Container semaphore-ws-1-runner-1  Recreated\n",
    "stopped container": " Container semaphore-ws-1-egress-1  Started\n",
    "orphan": " Container semaphore-ws-1-old-1  Removed\n",
}


def bring_up_changed(task, stderr):
    """Args:
    task: the bring-up task of ``tasks/utils/workspace/runner/up.yml``.
    stderr: what ``compose up -d --build`` printed.

    Returns:
        Whether the task's ``changed_when`` reports a change.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    environment.tests["search"] = lambda value, pattern: (
        re.search(pattern, value) is not None
    )
    expression = environment.compile_expression(task["changed_when"])
    return bool(expression(semaphore_workspace_up={"stderr": stderr}))


def bring_up():
    """Returns:
    The task that runs ``compose up`` for the workspace runner.
    """
    tasks = load_yaml_str(read_text(str(RUNNER_UP_TASKS)))
    return next(t for t in tasks if t.get("register") == "semaphore_workspace_up")


CORE_CHECK = "semaphore_workspace_core_version"
CORE_BUILD = "semaphore_workspace_build"
CORE_UP = "semaphore_workspace_up"
CORE_READ_ARGV = [
    "container",
    "run",
    "--rm",
    "--pull",
    "never",
    "--network",
    "none",
    "--entrypoint",
    "cat",
]
CORE_READ_ENVIRONMENT = {"CA_CONTAINER_ENABLED": "0"}
SELECTED = "17.0.0"
OTHER = "16.2.3"
CORE_CHECK_CONTEXT = {
    "application_id": "web-app-semaphore",
    "semaphore_workspace_alias": ALIAS,
    "SEMAPHORE_RUNNER_SERVICE": "task-runner",
    "SEMAPHORE_RUNNER_IMAGE": "semaphore-runner:v17.1.0",
    "SEMAPHORE_WORKSPACE_RUNNER_IMAGE_TAG": IMAGE_TAG,
    "WORKSPACE_CORE_VERSION": SELECTED,
}


def image_lookup(name, *terms, **kwargs):
    """Args:
    name: the lookup a task calls, ``image``.
    terms: its positional terms.
    kwargs: its keyword arguments.

    Returns:
        The reference :func:`lookup` writes into the compose ``image:`` line
        for the same terms.
    """
    return load_yaml_str(lookup(f"container_{name}", *terms, **kwargs))["image"]


def core_version_passes(check, declared):
    """Args:
    check: the assert task of the core version.
    declared: what the runner image records as its core version.

    Returns:
        Whether the assert passes an apply of ``SELECTED``.
    """
    that = check["ansible.builtin.assert"]["that"]
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    variables = {
        CORE_CHECK: {"stdout": f"{declared}\n", "rc": 0},
        "WORKSPACE_CORE_VERSION": SELECTED,
    }
    return all(
        environment.compile_expression(condition)(variables)
        for condition in ([that] if isinstance(that, str) else that)
    )


def core_version_findings(tasks, image):
    """Args:
    tasks: the parsed tasks of ``tasks/utils/workspace/runner/up.yml``.
    image: the image the compose project runs its runner on.

    Returns:
        Every way an apply of ``SELECTED`` passes or starts a runner image
        that records another core version.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    environment.globals["lookup"] = image_lookup
    names = [
        environment.from_string(task["name"]).render(CORE_CHECK_CONTEXT)
        for task in tasks
    ]
    registers = [task.get("register") for task in tasks]
    step = f"Assert {ALIAS} runs core {SELECTED}"
    checks = [at for at, name in enumerate(names) if step in name]
    findings = []
    if CORE_CHECK not in registers:
        findings.append("no step reads the core version the runner image records")
    if not checks:
        findings.append(f"no step is named {step}")
    if CORE_CHECK not in registers or not checks:
        return findings
    read = tasks[registers.index(CORE_CHECK)]
    argv = [
        environment.from_string(item).render(CORE_CHECK_CONTEXT)
        for item in read["ansible.builtin.command"]["argv"]
    ]
    if argv[-2:] != [image, CORE_VERSION_FILE]:
        findings.append(f"the check reads {argv[-1]} of {argv[-2]}")
    if argv[:-2] != CORE_READ_ARGV:
        findings.append(f"the check runs {' '.join(argv[:-2])}")
    if read.get("environment") != CORE_READ_ENVIRONMENT:
        findings.append("the check runs with CA injection")
    up_at = registers.index(CORE_UP)
    order = [registers.index(CORE_BUILD), registers.index(CORE_CHECK), checks[0], up_at]
    if order != sorted(order):
        findings.append("the check does not sit between the build and the bring-up")
    verdicts = {
        declared: core_version_passes(tasks[checks[0]], declared)
        for declared in (SELECTED, OTHER)
    }
    if verdicts != {SELECTED: True, OTHER: False}:
        findings.append(f"the check of core {SELECTED} passes {verdicts}")
    return findings


UID_CHECK_PROJECT = f"semaphore-{ALIAS}"
UID_CHECK_PEERS = {
    "nextcloud": ("nextcloud", "application", ["33"], "running", "33:33"),
    "runner-b": (
        "semaphore-ws-b",
        "runner",
        [str(UID + 1)],
        "running",
        f"{UID + 1}:{UID + 1}",
    ),
    "runner-crashloop": (
        "semaphore-ws-c",
        "runner",
        [],
        "restarting",
        f"{UID + 2}:{UID + 2}",
    ),
}


def docker_top(ps_args, uids):
    """Args:
    ps_args: the ``ps`` arguments after ``container top <name>``.
    uids: the UID of each process of the container.

    Returns:
        The registered result the Docker daemon gives: it refuses a ``ps``
        format without a PID column, else a header and one row per process.
    """
    columns = ps_args[1].split(",")
    if ps_args[0] != "-eo" or "pid" not in columns:
        return {
            "rc": 1,
            "stdout_lines": [],
            "stderr": "Error response from daemon: Couldn't find PID field in ps output",
        }
    rows = [
        " ".join(str(pid) if column == "pid" else uid for column in columns)
        for pid, uid in enumerate(uids, start=1)
    ]
    header = " ".join(column.upper() for column in columns)
    return {"rc": 0, "stdout_lines": [header, *rows], "stderr": ""}


def uid_check_apply(tasks, started, peers=UID_CHECK_PEERS):
    """Args:
    tasks: the parsed tasks of ``tasks/utils/workspace/runner/up.yml``.
    started: the containers the bring-up starts, name to compose service and
        process UIDs.
    peers: the containers on the host before the bring-up, name to compose
        project, compose service, process UIDs, state and configured user.

    Returns:
        The ``fail_msg`` of the first assert that stops the apply, or ``None``
        when it passes, walked in task order over a fake ``container`` CLI.
    """
    host = dict(peers)
    text = Environment(autoescape=select_autoescape(default_for_string=False))
    native = NativeEnvironment()
    for environment in (text, native):
        environment.filters.update(load_filters().FilterModule().filters())
        environment.tests["search"] = lambda value, pattern: (
            re.search(pattern, value) is not None
        )
        environment.globals["lookup"] = image_lookup
    facts = {**CORE_CHECK_CONTEXT, "semaphore_workspace_runner_uid": UID}

    def container(argv):
        if argv[1] == "compose" and "up" in argv:
            host.update(
                (name, (UID_CHECK_PROJECT, service, uids, "running", ""))
                for name, (service, uids) in started.items()
            )
        if argv[1] == "run":
            return {"rc": 0, "stdout": f"{SELECTED}\n", "stderr": ""}
        if argv[1] == "ps":
            lines = [
                f"{name} {p} {s} {state}" for name, (p, s, _, state, _) in host.items()
            ]
            return {"rc": 0, "stdout_lines": lines, "stderr": ""}
        if argv[1] == "inspect":
            return inspect(argv[-1])
        if argv[1] == "top":
            return top(argv[2], argv[3:])
        return {"rc": 0, "stdout": "", "stderr": ""}

    def inspect(name):
        if name not in host:
            return {"rc": 1, "stdout": "", "stderr": f"Error: No such object: {name}"}
        return {"rc": 0, "stdout": f"{host[name][4]}\n", "stderr": ""}

    def top(name, ps_args):
        if name not in host:
            return {"rc": 1, "stderr": f"Error: No such container: {name}"}
        state = host[name][3]
        if state != "running":
            return {
                "rc": 1,
                "stderr": f"Error response from daemon: Container {name} is "
                f"{state}, wait until the container is running",
            }
        return docker_top(ps_args, host[name][2])

    def run(task, scope):
        argv = task["ansible.builtin.command"]["argv"]
        return container([text.from_string(item).render(scope) for item in argv])

    for task in tasks:
        if "ansible.builtin.assert" in task:
            scope = {
                **facts,
                **{
                    key: native.from_string(value).render(facts)
                    for key, value in task.get("vars", {}).items()
                },
            }
            check = task["ansible.builtin.assert"]
            that = check["that"]
            if not all(
                text.compile_expression(condition)(scope)
                for condition in ([that] if isinstance(that, str) else that)
            ):
                return text.from_string(check["fail_msg"]).render(scope)
            continue
        if "loop" not in task:
            facts[task["register"]] = run(task, facts)
            continue
        var = task["loop_control"]["loop_var"]
        results = [
            {**run(task, {**facts, var: item}), var: item}
            for item in native.from_string(task["loop"]).render(facts)
        ]
        failed = text.compile_expression(task.get("failed_when", "false"))
        if any(failed({**facts, task["register"]: result}) for result in results):
            return f"{task['register']} failed"
        facts[task["register"]] = {"results": results}
    return None


OWN_TAG = "ci-0123abcd"
OWN_BUILD = f"registry.local:5000/infinito-nexus/core:{OWN_TAG}"
RELEASE_ONLY_BASE = "{{ SOFTWARE_IMAGE }}:v{{ WORKSPACE_CORE_VERSION }}"
RELEASE_ONLY_MATCH = "grep -F ':{{ semaphore_workspace_alias }}-v'"
RUNNER_REPOSITORY = "web-app-semaphore/task-runner"
RELEASE_RUNNER = f"{RUNNER_REPOSITORY}:{ALIAS}-v17.0.0"
OWN_RUNNER = f"{RUNNER_REPOSITORY}:{ALIAS}-{OWN_TAG}"
OTHER_RUNNERS = [
    f"{RUNNER_REPOSITORY}:ws-11111111-2222-4333-8444-555555555555-{OWN_TAG}",
    f"{RUNNER_REPOSITORY}:v17.1.0",
]
LISTED_RUNNERS = [RELEASE_RUNNER, OWN_RUNNER, *OTHER_RUNNERS]
NO_MATCH_GUARD = ' || [ "$?" -eq 1 ]; }'
FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER_STUB = FIXTURES / "workspace_runner" / "container.sh"
FAILING_GREP = FIXTURES / "workspace_runner" / "failing-grep.sh"


class TestWorkspaceRunnerBase(unittest.TestCase):
    def setUp(self):
        self.variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))

    def test_a_release_and_an_own_build_each_tag_the_runner_image(self):
        self.assertEqual(
            workspace_runner_image(self.variables, "17.0.0", ""),
            ("infinito:v17.0.0", IMAGE_TAG),
        )
        self.assertEqual(
            workspace_runner_image(self.variables, "17.1.0", OWN_BUILD),
            (OWN_BUILD, f"{ALIAS}-{OWN_TAG}"),
        )

    def test_negative_control_a_release_only_base_drops_the_own_build(self):
        planted = {
            **self.variables,
            "SEMAPHORE_WORKSPACE_RUNNER_BASE": RELEASE_ONLY_BASE,
        }
        self.assertEqual(
            workspace_runner_image(self.variables, "17.1.0", OWN_BUILD)[0], OWN_BUILD
        )
        self.assertEqual(
            workspace_runner_image(planted, "17.1.0", OWN_BUILD),
            ("infinito:v17.1.0", f"{ALIAS}-v17.1.0"),
        )


class TestRunnerImageRemoval(unittest.TestCase):
    def setUp(self):
        self.variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
        steps = load_yaml_str(read_text(str(REMOVE)))
        self.shell = next(
            step["ansible.builtin.shell"]
            for step in steps
            if "ansible.builtin.shell" in step
        )

    def test_destroy_removes_the_runner_images_of_its_workspace_alone(self):
        self.assertEqual(
            destroyed_images(self.shell, self.variables, LISTED_RUNNERS),
            (0, [RELEASE_RUNNER, OWN_RUNNER]),
        )

    def test_negative_control_a_release_only_matcher_misses_an_own_build(self):
        real = REMOVE_MATCH.search(self.shell).group(0)
        planted = self.shell.replace(real, RELEASE_ONLY_MATCH)
        self.assertIn(
            OWN_RUNNER, destroyed_images(self.shell, self.variables, LISTED_RUNNERS)[1]
        )
        self.assertEqual(
            destroyed_images(planted, self.variables, LISTED_RUNNERS),
            (0, [RELEASE_RUNNER]),
        )

    def test_a_destroy_without_images_of_its_workspace_is_a_clean_no_op(self):
        for listed in (OTHER_RUNNERS, []):
            with self.subTest(listed=listed):
                self.assertEqual(
                    destroyed_images(self.shell, self.variables, listed), (0, [])
                )

    def test_negative_control_a_bare_grep_fails_the_repeated_destroy(self):
        planted = self.shell.replace("{ grep", "grep").replace(NO_MATCH_GUARD, "")
        self.assertEqual(
            destroyed_images(planted, self.variables, OTHER_RUNNERS), (1, [])
        )

    def test_a_failing_listing_match_or_removal_fails_the_destroy(self):
        for failing in ("ls", "grep", "rm"):
            with self.subTest(failing=failing):
                status, _ = destroyed_images(
                    self.shell, self.variables, LISTED_RUNNERS, failing
                )
                self.assertNotEqual(status, 0)

    def test_negative_control_a_blanket_true_hides_a_failing_match(self):
        planted = self.shell.replace(NO_MATCH_GUARD, " || true; }")
        self.assertEqual(
            destroyed_images(planted, self.variables, LISTED_RUNNERS, "grep"), (0, [])
        )


def prune_pattern_findings(variables):
    """Args:
    variables: the role vars, possibly planted.

    Returns:
        Every way the prune of the platform runner reads the workspace runner
        images apart from ``SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX``: an image
        of the workspace ``ALIAS`` the pattern misses, or a base it derives
        with a rest of the prefix.
    """
    findings = []
    pattern = variables["SEMAPHORE_RUNNER_WORKSPACE_TAG_PATTERN"]
    image = f"{RUNNER_REPOSITORY}:{runner_tag_prefix(variables)}{OWN_TAG}"
    if not re.search(f"{pattern}[^:/]+$", image):
        findings.append(f"the pattern misses {image}")
    base = re.sub(f"^.*{pattern}", "infinito:", image)
    if base != f"infinito:{OWN_TAG}":
        findings.append(f"{image} keeps the base {base}")
    return findings


class TestRunnerPrunePattern(unittest.TestCase):
    def setUp(self):
        self.variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))

    def test_the_prune_reads_the_workspace_images_by_the_runner_tag_prefix(self):
        self.assertEqual(prune_pattern_findings(self.variables), [])

    def test_negative_control_a_renamed_prefix_is_caught(self):
        renamed = {
            **self.variables,
            "SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX": "{{ SEMAPHORE_WORKSPACE_ALIAS }}_",
        }
        image = f"{RUNNER_REPOSITORY}:{ALIAS}_{OWN_TAG}"
        self.assertEqual(
            prune_pattern_findings(renamed),
            [f"the pattern misses {image}", f"{image} keeps the base {image}"],
        )


class TestBringUpChange(unittest.TestCase):
    def test_a_second_apply_with_a_cached_build_reports_no_change(self):
        self.assertFalse(bring_up_changed(bring_up(), UNCHANGED_UP))

    def test_each_real_image_or_container_change_is_reported(self):
        for name, stderr in CHANGED_UPS.items():
            with self.subTest(name):
                self.assertTrue(bring_up_changed(bring_up(), UNCHANGED_UP + stderr))

    def test_negative_control_counting_a_cached_build_reports_every_run(self):
        planted = {
            **bring_up(),
            "changed_when": "semaphore_workspace_up.stderr is search('(Created|Recreated|Started|Built)')",
        }
        self.assertTrue(bring_up_changed(planted, UNCHANGED_UP))


class TestWorkspaceRunner(unittest.TestCase):
    def setUp(self):
        self.project = render()

    def test_the_workspace_runner_compose_is_locked_down(self):
        self.assertEqual(lockdown_findings(self.project), [])
        self.assertEqual(self.project["name"], f"semaphore-{ALIAS}")

    def test_negative_control_each_widened_property_is_reported(self):
        plants = {
            "writable root": lambda r, p: r.update(read_only=False),
            "home on disk": lambda r, p: r.update(
                tmpfs=[e for e in r["tmpfs"] if not e.startswith(HOME)]
            ),
            "task dir on disk": lambda r, p: r.update(
                tmpfs=[e for e in r["tmpfs"] if not e.startswith(TASK_DIR)]
            ),
            "kept capabilities": lambda r, p: r.pop("cap_drop"),
            "added capability": lambda r, p: r.update(cap_add=["NET_ADMIN"]),
            "new privileges": lambda r, p: r.update(security_opt=[]),
            "extra host": lambda r, p: r.update(
                extra_hosts=["host.docker.internal:host-gateway"]
            ),
            "privileged": lambda r, p: r.update(privileged=True),
            "docker socket": lambda r, p: r["volumes"].append(
                "/var/run/docker.sock:/var/run/docker.sock"
            ),
            "writable ca": lambda r, p: r.update(
                volumes=[
                    v.removesuffix(":ro") if v == CA_MOUNT else v for v in r["volumes"]
                ]
            ),
            "second network": lambda r, p: r["networks"].update(default={}),
            "routed network": lambda r, p: p["networks"]["workspace"].pop("internal"),
            "host gateway": lambda r, p: p["networks"]["workspace"]["driver_opts"].pop(
                "com.docker.network.bridge.gateway_mode_ipv4"
            ),
        }
        for name, plant in plants.items():
            with self.subTest(name):
                project = copy.deepcopy(self.project)
                plant(project["services"]["runner"], project)
                self.assertEqual(
                    len(lockdown_findings(project)), 1, lockdown_findings(project)
                )

    def test_the_runner_holds_the_ca_its_tasks_are_pointed_at(self):
        self.assertIn(CA_MOUNT, self.project["services"]["runner"]["volumes"])
        self.assertEqual(lockdown_findings(render(injected=False)), [])
        self.assertNotIn(
            CA_MOUNT, render(injected=False)["services"]["runner"]["volumes"]
        )

    def test_the_egress_proxy_alone_has_a_route_out(self):
        self.assertEqual(egress_findings(self.project), [])

    def test_negative_control_each_widened_egress_property_is_reported(self):
        plants = {
            "egress off the workspace": lambda e, p: e["networks"].pop("workspace"),
            "second outside network": lambda e, p: e["networks"].update(outside={}),
            "project network": lambda e, p: p["networks"].update(outside={}),
            "unpinned image": lambda e, p: e.update(image="ubuntu/squid:latest"),
            "added capability": lambda e, p: e["cap_add"].append("NET_ADMIN"),
            "writable root": lambda e, p: e.update(read_only=False),
        }
        for name, plant in plants.items():
            with self.subTest(name):
                project = copy.deepcopy(self.project)
                plant(project["services"]["egress"], project)
                self.assertEqual(
                    len(egress_findings(project)), 1, egress_findings(project)
                )

    def test_the_workspace_runner_takes_one_task_at_a_time(self):
        env = self.project["services"]["runner"]["environment"]
        self.assertEqual(env["SEMAPHORE_RUNNER_ONE_OFF"], "true")
        self.assertEqual(env["SEMAPHORE_RUNNER_MAX_PARALLEL_TASKS"], "1")
        self.assertEqual(self.project["services"]["runner"]["restart"], RESTART_POLICY)

    def test_every_service_restarts_and_tags_its_logs_in_swarm_mode(self):
        for name in ("runner", "egress"):
            with self.subTest(name):
                service = self.project["services"][name]
                self.assertEqual(service.get("restart"), RESTART_POLICY)
                self.assertEqual(service["logging"]["driver"], "journald")
                self.assertEqual(
                    service["logging"]["options"]["tag"], "web-app-semaphore"
                )
                self.assertEqual(service["labels"][LOG_LABEL], "web-app-semaphore")

    def test_the_runner_builds_on_the_selected_version_under_its_own_uid(self):
        runner = self.project["services"]["runner"]
        args = runner["build"]["args"]
        self.assertEqual(args["SEMAPHORE_RUNNER_BASE_IMAGE"], "infinito:v17.0.0")
        self.assertEqual(args["SEMAPHORE_RUNNER_UID"], str(UID))
        self.assertEqual(args["SEMAPHORE_RUNNER_GID"], str(UID))
        self.assertEqual(runner["user"], f"{UID}:{UID}")

    def test_the_runner_image_labels_the_base_of_its_version(self):
        args = self.project["services"]["runner"]["build"]["args"]
        labels = final_stage_labels(read_text(str(DOCKERFILE)), args)
        self.assertEqual(args[BASE_ARG], workspace_runner_base("17.0.0"))
        self.assertEqual(labels[BASE_LABEL], "infinito:v17.0.0")

    def test_negative_control_a_base_arg_left_above_the_stages_labels_nothing(self):
        dockerfile = read_text(str(DOCKERFILE))
        head, _, stage = dockerfile.rpartition(FINAL_FROM)
        planted = head + FINAL_FROM + stage.replace(f"ARG {BASE_ARG}\n", "", 1)
        args = self.project["services"]["runner"]["build"]["args"]
        self.assertEqual(final_stage_labels(planted, args)[BASE_LABEL], "")

    def test_the_runner_image_records_the_version_of_its_base_tree(self):
        script = read_text(str(RUNNER_BUILD))
        pyproject = read_text(str(PROJECT_ROOT / "pyproject.toml"))
        self.assertEqual(
            recorded_version(script, pyproject),
            tomllib.loads(pyproject)["project"]["version"],
        )
        self.assertEqual(
            {
                recorded_version(script, TOOL_FIRST.format(version))
                for version in ("17.0.0", "16.2.3")
            },
            {"17.0.0", "16.2.3"},
        )

    def test_negative_control_a_record_without_the_project_table_reads_another(self):
        script = read_text(str(RUNNER_BUILD))
        planted = script.replace(SECTION_GUARD, "", 1)
        self.assertEqual(
            {
                recorded_version(planted, TOOL_FIRST.format(version))
                for version in ("17.0.0", "16.2.3")
            },
            {"0.0.1"},
        )

    def test_a_new_workspace_gets_a_uid_no_runner_holds(self):
        filters = load_filters()
        self.assertEqual(filters.semaphore_workspace_uid([], 64200), 64200)
        self.assertEqual(
            filters.semaphore_workspace_uid(["64200", "64201", "64203"], 64200), 64202
        )

    def test_the_runner_uid_is_held_by_no_other_container(self):
        filters = load_filters()
        lines = [
            "runner-a semaphore-ws-a runner",
            "egress-a semaphore-ws-a egress",
            "runner-b semaphore-ws-b runner",
            "nextcloud nextcloud application",
            "loose",
        ]
        neighbours = filters.semaphore_workspace_neighbours(lines, "semaphore-ws-a")
        self.assertEqual(neighbours, ["egress-a", "runner-b", "nextcloud", "loose"])

        def top(name, rc, *uids):
            return {
                **docker_top(["-eo", "pid,uid"], uids),
                "semaphore_workspace_container": name,
                "rc": rc,
            }

        clean = [top("egress-a", 0, "13"), top("runner-b", 0, str(UID + 1))]
        self.assertEqual(filters.semaphore_workspace_uid_findings(clean, UID), [])
        gone = [top("runner-b", 1, str(UID))]
        self.assertEqual(filters.semaphore_workspace_uid_findings(gone, UID), [])

    def test_negative_control_a_second_container_on_the_runner_uid_is_caught(self):
        filters = load_filters()
        clash = [
            {
                **docker_top(["-eo", "pid,uid"], ["0", str(UID)]),
                "semaphore_workspace_container": "runner-b",
            }
        ]
        self.assertEqual(
            filters.semaphore_workspace_uid_findings(clash, UID),
            [f"runner-b runs a process as UID {UID}"],
        )

    def test_the_apply_asserts_the_uid_check_after_the_bring_up(self):
        tasks = load_yaml_str(read_text(str(RUNNER_UP_TASKS)))
        runner = f"{UID_CHECK_PROJECT}-runner-1"
        egress = f"{UID_CHECK_PROJECT}-egress-1"
        clean = {runner: ("runner", [str(UID)]), egress: ("egress", ["13"])}
        self.assertIsNone(uid_check_apply(tasks, clean))
        started_clash = {**clean, egress: ("egress", ["13", str(UID)])}
        self.assertEqual(
            uid_check_apply(tasks, started_clash),
            f"{egress} runs a process as UID {UID}",
        )

    def test_a_neighbour_out_of_running_state_on_the_runner_uid_is_caught(self):
        tasks = load_yaml_str(read_text(str(RUNNER_UP_TASKS)))
        clean = {f"{UID_CHECK_PROJECT}-runner-1": ("runner", [str(UID)])}
        for state in ("paused", "restarting"):
            with self.subTest(state=state):
                peers = {
                    **UID_CHECK_PEERS,
                    "runner-held": (
                        "semaphore-ws-d",
                        "runner",
                        [],
                        state,
                        f"{UID}:{UID}",
                    ),
                }
                self.assertEqual(
                    uid_check_apply(tasks, clean, peers),
                    f"runner-held is configured to run as UID {UID}",
                )

    def test_negative_control_without_the_user_read_a_paused_clash_passes(self):
        tasks = [
            task
            for task in load_yaml_str(read_text(str(RUNNER_UP_TASKS)))
            if task.get("register") != "semaphore_workspace_users"
        ]
        for task in tasks:
            clashes = task.get("vars", {}).get("semaphore_workspace_uid_clashes")
            if clashes:
                task["vars"]["semaphore_workspace_uid_clashes"] = (
                    "{{ semaphore_workspace_tops.results"
                    " | semaphore_workspace_uid_findings(semaphore_workspace_runner_uid) }}"
                )
        clean = {f"{UID_CHECK_PROJECT}-runner-1": ("runner", [str(UID)])}
        peers = {
            **UID_CHECK_PEERS,
            "runner-held": ("semaphore-ws-d", "runner", [], "paused", f"{UID}:{UID}"),
        }
        self.assertIsNone(uid_check_apply(tasks, clean, peers))

    def test_the_apply_asserts_the_core_version_the_runner_image_records(self):
        tasks = load_yaml_str(read_text(str(RUNNER_UP_TASKS)))
        image = self.project["services"]["runner"]["image"]
        self.assertEqual(core_version_findings(tasks, image), [])

    def test_negative_control_each_weakened_core_version_check_is_reported(self):
        tasks = load_yaml_str(read_text(str(RUNNER_UP_TASKS)))
        image = self.project["services"]["runner"]["image"]
        read = next(at for at, t in enumerate(tasks) if t.get("register") == CORE_CHECK)
        up = next(at for at, t in enumerate(tasks) if t.get("register") == CORE_UP)
        step = f"Assert {ALIAS} runs core {SELECTED}"
        passed_both = {SELECTED: True, OTHER: True}
        platform = CORE_CHECK_CONTEXT["SEMAPHORE_RUNNER_IMAGE"]
        egress = f"web-app-semaphore/egress:{IMAGE_TAG}"
        dropped = " ".join(
            flag for flag in CORE_READ_ARGV if flag not in ("--network", "none")
        )

        def without_check(steps):
            del steps[read : read + 2]

        def presence_only(steps):
            steps[read + 1]["ansible.builtin.assert"]["that"] = f"{CORE_CHECK}.rc == 0"

        def platform_image(steps):
            steps[read]["ansible.builtin.command"]["argv"][-2] = (
                "{{ SEMAPHORE_RUNNER_IMAGE }}"
            )

        def swapped_service(steps):
            argv = steps[read]["ansible.builtin.command"]["argv"]
            argv[-2] = argv[-2].replace("SEMAPHORE_RUNNER_SERVICE", "'egress'")

        def network_kept(steps):
            argv = steps[read]["ansible.builtin.command"]["argv"]
            del argv[argv.index("--network") : argv.index("--network") + 2]

        def ca_injected(steps):
            steps[read].pop("environment")

        def read_after_up(steps):
            steps[up + 1 : up + 1] = steps[read : read + 2]
            del steps[read : read + 2]

        def read_before_build(steps):
            steps.insert(0, steps.pop(read))

        def renamed(steps):
            steps[read + 1]["name"] = "🛡️ Assert the runner image of {{ WORKSPACE }}"

        order = "the check does not sit between the build and the bring-up"
        plants = {
            "the apply without the check": (
                without_check,
                [
                    "no step reads the core version the runner image records",
                    f"no step is named {step}",
                ],
            ),
            "a check that only sees the image start": (
                presence_only,
                [f"the check of core {SELECTED} passes {passed_both}"],
            ),
            "the platform runner image": (
                platform_image,
                [f"the check reads {CORE_VERSION_FILE} of {platform}"],
            ),
            "the image of another service": (
                swapped_service,
                [f"the check reads {CORE_VERSION_FILE} of {egress}"],
            ),
            "a read with a network": (network_kept, [f"the check runs {dropped}"]),
            "a read with CA injection": (
                ca_injected,
                ["the check runs with CA injection"],
            ),
            "a check after the bring-up": (read_after_up, [order]),
            "a read before the build": (read_before_build, [order]),
            "a renamed step": (renamed, [f"no step is named {step}"]),
        }
        for name, (plant, expected) in plants.items():
            with self.subTest(name):
                steps = copy.deepcopy(tasks)
                plant(steps)
                self.assertEqual(core_version_findings(steps, image), expected)

    def test_each_read_key_candidate_is_a_fresh_ed25519_pair(self):
        filters = load_filters()
        first, second = (
            filters.semaphore_ssh_keypair(ALIAS),
            filters.semaphore_ssh_keypair(ALIAS),
        )
        self.assertTrue(
            first["private"].startswith("-----BEGIN OPENSSH PRIVATE KEY-----")
        )
        self.assertEqual(first["public"].split()[0], "ssh-ed25519")
        self.assertEqual(first["public"].split()[2], ALIAS)
        self.assertNotEqual(first["public"], second["public"])

    def test_the_workspace_runner_runs_the_apps_of_the_platform_runners(self):
        runner = self.project["services"]["runner"]
        self.assertEqual(json.loads(runner["environment"]["SEMAPHORE_APPS"]), APPS)
        self.assertEqual(runner["image"], f"web-app-semaphore/task-runner:{IMAGE_TAG}")


def tag_findings(project, applied):
    """Args:
        project: :func:`render`, possibly planted.
        applied: the entries of the workspace project in ``templates`` of a
            workspace apply's result.

    Returns:
        Every place the runner registers with or a template runs on another tag
        than the workspace ``ALIAS``. ``SEMAPHORE_RUNNER_TAGS`` is read as
        Semaphore's config loader reads a slice from the environment, a JSON
        array of strings, on which the runner panics at start otherwise.
    """
    findings = []
    raw = project["services"]["runner"]["environment"]["SEMAPHORE_RUNNER_TAGS"]
    try:
        tags = json.loads(raw)
    except json.JSONDecodeError:
        tags = None
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        findings.append(f"the runner panics at start on the tags {raw}")
    elif tags != [ALIAS]:
        findings.append(f"the runner registers with the tags {tags}")
    findings += [
        f"the template {name} runs on {entry['runner_tag']}"
        for name, entry in sorted(applied.items())
        if entry["runner_tag"] != ALIAS
    ]
    return findings


class TestOneWorkspaceOwner(unittest.TestCase):
    def setUp(self):
        self.project = render()
        mod = load_project()
        api = FakeSemaphore(mod.ApiError)
        mod.converge(api, platform_spec(), lambda seconds: None)
        templates = mod.run_workspace(api, workspace_spec(), lambda seconds: None)[1][
            "result"
        ]["templates"]
        self.applied = {
            name: entry
            for name, entry in templates.items()
            if entry["project_id"] == api.project_id(ALIAS)
        }

    def test_one_alias_names_the_workspace_tags_its_runner_and_its_image(self):
        self.assertEqual(tag_findings(self.project, self.applied), [])
        self.assertIn("deploy", self.applied)

    def test_negative_control_the_image_tag_as_runner_tag_fails(self):
        project = copy.deepcopy(self.project)
        project["services"]["runner"]["environment"]["SEMAPHORE_RUNNER_TAGS"] = (
            json.dumps([IMAGE_TAG])
        )
        self.assertEqual(
            tag_findings(project, self.applied),
            [f"the runner registers with the tags {[IMAGE_TAG]}"],
        )

    def test_the_workspace_runner_reaps_its_orphans(self):
        self.assertEqual(reaper_findings(self.project, WORKSPACE_RUNNERS, SPAWNER), [])

    def test_negative_control_a_runner_without_init_is_caught(self):
        project = copy.deepcopy(self.project)
        del project["services"]["runner"]["init"]
        self.assertEqual(
            reaper_findings(project, WORKSPACE_RUNNERS, SPAWNER),
            ["runner runs without a reaper as PID 1"],
        )

    def test_negative_control_a_bare_alias_crashes_the_runner(self):
        project = copy.deepcopy(self.project)
        project["services"]["runner"]["environment"]["SEMAPHORE_RUNNER_TAGS"] = ALIAS
        self.assertEqual(
            tag_findings(project, self.applied),
            [f"the runner panics at start on the tags {ALIAS}"],
        )


if __name__ == "__main__":
    unittest.main()
