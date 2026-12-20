# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import json
import posixpath
import shlex
import unittest

from jinja2 import Environment, select_autoescape

from plugins.lookup.container_volumes import container_volumes
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

from .test_runner_isolation import ACTIVE_RUNNERS, ROLE, render_compose
from .test_workspace_egress import VOLUMES, render
from .test_workspace_runner import render as render_workspace

ROLE_ID = "web-app-semaphore"
PLANTED_ROLE = "x-planted-semaphore"
SERVICE = "egress"
LOG_VOLUME = "semaphore_egress_logs"
OTHERS_WRITE = 0o002
LOG_DIRECTIVES = ("access_log", "cache_log")
STDIO_LINES = ("access_log stdio:/dev/stdout", "cache_log stdio:/dev/stderr")
IMAGE_MOUNTPOINT_MODE = 0o755
EGRESS_DOCKERFILE = read_text(str(ROLE / "files" / "egress" / "Dockerfile"))
EGRESS_ENTRYPOINT = read_text(
    str(ROLE / "files" / "shell" / "egress" / "entrypoint.sh")
)
SHELL = ["/bin/sh", "-c"]
MODE_DROPPED = frozenset({"swarm"})
MODES = ("compose", "swarm")
VARIABLES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
COMPOSE = read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))


def image_exec(instruction, dockerfile):
    """
    Args:
        instruction: ``ENTRYPOINT`` or ``CMD``.
        dockerfile: the egress Dockerfile, possibly planted.

    Returns:
        The exec-form argv of the last such instruction.
    """
    return next(
        json.loads(line.split(maxsplit=1)[1])
        for line in reversed(dockerfile.splitlines())
        if line.startswith(f"{instruction} ")
    )


IMAGE_ENTRYPOINT = image_exec("ENTRYPOINT", EGRESS_DOCKERFILE)
IMAGE_COMMAND = image_exec("CMD", EGRESS_DOCKERFILE)


def journal_findings(config, entrypoint):
    """
    Args:
        config: a rendered ``squid.conf``.
        entrypoint: the egress image's ``entrypoint.sh``, possibly planted.

    Returns:
        Every log Squid writes whose lines the entrypoint does not follow onto
        the container output, which journald collects for ``egress_log.py``.
    """
    followed = {
        word
        for line in entrypoint.splitlines()
        if shlex.split(line)[:2] == ["tail", "-F"]
        for word in shlex.split(line)
        if word.startswith("/")
    }
    return [
        f"{directive} {path} never reaches the journal"
        for directive, path in sorted(log_paths(config).items())
        if path not in followed
    ]


def log_paths(config):
    """Args:
    config: a rendered ``squid.conf``.

    Returns:
        ``{directive: path}`` of every log Squid opens, its ``stdio:`` module
        prefix stripped.
    """
    paths = {}
    for line in config.splitlines():
        fields = line.split()
        if fields and fields[0] in LOG_DIRECTIVES:
            paths[fields[0]] = fields[1].removeprefix("stdio:")
    return paths


def tmpfs_targets(volumes=VOLUMES, service=SERVICE):
    """Args:
    volumes: the parsed ``meta/volumes.yml``.
    service: the service whose tmpfs mounts are collected.

    Returns:
        Every tmpfs target the service mounts.
    """
    return {
        mount["target"]
        for entry in volumes.values()
        if entry.get("type") == "tmpfs"
        for mount in entry.get("mounts") or []
        if mount.get("service") == service
    }


def role_variable(name, volumes=VOLUMES):
    """Args:
    name: a ``vars/main.yml`` key that reads a single-target volume.
    volumes: the parsed ``meta/volumes.yml``.

    Returns:
        The value of ``name``, its ``lookup('volume', ...)`` resolved against
        ``volumes``.
    """

    def lookup(*terms):
        targets = {mount["target"] for mount in volumes[terms[-1]]["mounts"]}
        return {"target": next(iter(targets))} if len(targets) == 1 else {}

    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    environment.globals["lookup"] = lookup
    return environment.from_string(VARIABLES[name]).render(application_id=ROLE_ID)


def render_egress(mode):
    """Args:
    mode: compose or swarm.

    Returns:
        The egress service of the role's ``compose.yml.j2``.
    """
    project = render_compose(
        COMPOSE,
        VARIABLES,
        mode,
        ACTIVE_RUNNERS,
        SEMAPHORE_EGRESS_LOG_DIR=role_variable("SEMAPHORE_EGRESS_LOG_DIR"),
        SEMAPHORE_EGRESS_CONF_FILE=role_variable("SEMAPHORE_EGRESS_CONF_FILE"),
    )
    return project["services"][SERVICE]


def egress_mounts(volumes=None):
    """Args:
    volumes: a planted ``meta/volumes.yml``, the role's own when ``None``.

    Returns:
        The ``volumes`` block ``container_volumes`` renders for the egress.
    """
    application_id = ROLE_ID if volumes is None else PLANTED_ROLE
    applications = {} if volumes is None else {PLANTED_ROLE: {"volumes": volumes}}
    block = container_volumes(
        applications,
        application_id,
        SERVICE,
        render_jinja=lambda expression: (
            "True" if ".enabled') | bool" in expression else "/planted"
        ),
    )
    return load_yaml_str(block).get("volumes", [])


def start(egress):
    """Args:
    egress: the rendered egress service.

    Returns:
        ``(chmods, argv)``: ``{directory: mode}`` its start command sets
        before it execs, and the argv it execs.
    """
    entrypoint = egress.get("entrypoint")
    if entrypoint is None:
        return {}, [*IMAGE_ENTRYPOINT, *(egress.get("command") or IMAGE_COMMAND)]
    if entrypoint != SHELL or len(egress.get("command") or []) != 1:
        return {}, [*entrypoint, *(egress.get("command") or [])]
    *steps, last = [shlex.split(step) for step in egress["command"][0].split("&&")]
    chmods = {
        step[2]: int(step[1], 8)
        for step in steps
        if len(step) == 3 and step[0] == "chmod"
    }
    return chmods, last[1:] if last[:1] == ["exec"] else last


def started_modes(egress, mounts, mode):
    """Args:
    egress: the rendered egress service.
    mounts: :func:`egress_mounts`.
    mode: compose or swarm.

    Returns:
        ``{target: octal mode}`` of every egress tmpfs as Squid finds it: the
        mount's mode where the deploy keeps it, else the image mountpoint's,
        which runc copies onto a tmpfs without one, then the start command's
        chmod.
    """
    chmods, _ = start(egress)
    modes = {}
    for mount in mounts:
        if not isinstance(mount, dict) or mount.get("type") != "tmpfs":
            continue
        declared = (mount.get("tmpfs") or {}).get("mode")
        kept = (
            declared
            if declared is not None and mode not in MODE_DROPPED
            else IMAGE_MOUNTPOINT_MODE
        )
        modes[mount["target"]] = f"{chmods.get(mount['target'], kept):o}"
    return modes


def workspace_tmpfs_modes(project):
    """Args:
    project: the parsed compose project of a workspace runner.

    Returns:
        ``{target: mode}`` of every short-form tmpfs of its egress, ``None``
        where the entry sets no mode.
    """
    modes = {}
    for entry in project["services"][SERVICE].get("tmpfs") or []:
        target, _, options = entry.partition(":")
        fields = dict(
            option.split("=", 1) for option in options.split(",") if "=" in option
        )
        modes[target] = fields.get("mode")
    return modes


def log_dir_findings(config, modes):
    """Args:
    config: a rendered ``squid.conf``.
    modes: :func:`started_modes` or :func:`workspace_tmpfs_modes`.

    Returns:
        Every log directory the ``proxy`` user Squid drops to cannot write.
    """
    findings = []
    for directory in sorted({posixpath.dirname(p) for p in log_paths(config).values()}):
        mode = modes.get(directory)
        if mode is None or not int(str(mode), 8) & OTHERS_WRITE:
            findings.append(f"{directory} is a tmpfs of mode {mode} proxy cannot write")
    return findings


def log_findings(config, volumes=VOLUMES):
    """Args:
    config: a rendered ``squid.conf``.
    volumes: the parsed ``meta/volumes.yml``.

    Returns:
        Every log directive that is missing or writes outside a tmpfs of the
        egress.
    """
    paths = log_paths(config)
    writable = tmpfs_targets(volumes)
    findings = [
        f"{directive} is not set"
        for directive in LOG_DIRECTIVES
        if directive not in paths
    ]
    for directive, path in sorted(paths.items()):
        if posixpath.dirname(path) not in writable:
            findings.append(f"{directive} writes {path} outside a tmpfs of the egress")
    return findings


class TestEgressLogs(unittest.TestCase):
    def test_squid_logs_to_files_in_an_egress_tmpfs(self):
        self.assertEqual(log_findings(render("squid.conf", [])), [])

    def test_negative_control_logs_on_the_stdio_pipes_are_reported(self):
        config = render("squid.conf", [])
        lines = [
            line for line in config.splitlines() if not line.startswith(LOG_DIRECTIVES)
        ]
        stdio = "\n".join([*lines, *STDIO_LINES])
        self.assertEqual(
            log_findings(stdio),
            [
                "access_log writes /dev/stdout outside a tmpfs of the egress",
                "cache_log writes /dev/stderr outside a tmpfs of the egress",
            ],
        )

    def test_negative_control_a_log_dir_without_tmpfs_is_reported(self):
        volumes = {
            name: entry
            for name, entry in VOLUMES.items()
            if entry.get("type") != "tmpfs"
        }
        self.assertEqual(
            log_findings(render("squid.conf", []), volumes),
            [
                "access_log writes /var/log/squid/access.log outside a tmpfs of the egress",
                "cache_log writes /var/log/squid/cache.log outside a tmpfs of the egress",
            ],
        )

    def test_the_proxy_user_writes_the_stack_egress_logs_in_both_modes(self):
        config = render("squid.conf", [])
        mounts = egress_mounts()
        for mode in MODES:
            with self.subTest(mode=mode):
                modes = started_modes(render_egress(mode), mounts, mode)
                self.assertEqual(log_dir_findings(config, modes), [])

    def test_the_stack_egress_start_execs_the_image_entrypoint(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(
                    start(render_egress(mode))[1], [*IMAGE_ENTRYPOINT, *IMAGE_COMMAND]
                )
        self.assertEqual(role_variable("SEMAPHORE_EGRESS_CONF_FILE"), IMAGE_COMMAND[1])

    def test_the_image_entrypoint_follows_every_squid_log_into_the_journal(self):
        self.assertEqual(
            journal_findings(render("squid.conf", []), EGRESS_ENTRYPOINT), []
        )

    def test_negative_control_an_unfollowed_access_log_is_reported(self):
        config = render("squid.conf", [])
        access = log_paths(config)["access_log"]
        planted = EGRESS_ENTRYPOINT.replace(f" {access}", "")
        self.assertNotEqual(planted, EGRESS_ENTRYPOINT)
        self.assertEqual(
            journal_findings(config, planted),
            [f"access_log {access} never reaches the journal"],
        )

    def test_negative_control_the_stack_egress_exec_of_another_entrypoint_is_reported(
        self,
    ):
        planted = EGRESS_DOCKERFILE.replace(
            f"ENTRYPOINT {json.dumps(IMAGE_ENTRYPOINT)}", 'ENTRYPOINT ["squid"]'
        )
        self.assertNotEqual(planted, EGRESS_DOCKERFILE)
        self.assertNotEqual(
            start(render_egress("compose"))[1],
            [*image_exec("ENTRYPOINT", planted), *image_exec("CMD", planted)],
        )

    def test_negative_control_a_tmpfs_mode_without_the_chmod_fails_in_swarm(self):
        config = render("squid.conf", [])
        volumes = copy.deepcopy(VOLUMES)
        volumes[LOG_VOLUME]["mounts"][0]["mode"] = "1777"
        mounts = egress_mounts(volumes)
        egress = render_egress("swarm")
        egress.pop("entrypoint")
        egress.pop("command")
        self.assertEqual(
            log_dir_findings(config, started_modes(egress, mounts, "compose")), []
        )
        self.assertEqual(
            log_dir_findings(config, started_modes(egress, mounts, "swarm")),
            ["/var/log/squid is a tmpfs of mode 755 proxy cannot write"],
        )

    def test_the_proxy_user_writes_the_workspace_egress_logs(self):
        self.assertEqual(
            log_dir_findings(
                render("squid.conf", []), workspace_tmpfs_modes(render_workspace())
            ),
            [],
        )

    def test_negative_control_a_workspace_log_tmpfs_without_a_mode_is_reported(self):
        project = render_workspace()
        egress = project["services"][SERVICE]
        egress["tmpfs"] = [entry.split(":")[0] for entry in egress["tmpfs"]]
        self.assertEqual(
            log_dir_findings(render("squid.conf", []), workspace_tmpfs_modes(project)),
            ["/var/log/squid is a tmpfs of mode None proxy cannot write"],
        )

    def test_negative_control_a_log_tmpfs_closed_to_others_is_reported(self):
        self.assertEqual(
            log_dir_findings(render("squid.conf", []), {"/var/log/squid": "0755"}),
            ["/var/log/squid is a tmpfs of mode 0755 proxy cannot write"],
        )


if __name__ == "__main__":
    unittest.main()
