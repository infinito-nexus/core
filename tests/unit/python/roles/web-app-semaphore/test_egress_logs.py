from __future__ import annotations

import copy
import posixpath
import unittest

from .test_workspace_egress import VOLUMES, render
from .test_workspace_runner import render as render_workspace

SERVICE = "egress"
OTHERS_WRITE = 0o002
LOG_DIRECTIVES = ("access_log", "cache_log")
ENTRYPOINT_FORWARDED = frozenset(
    {"/var/log/squid/access.log", "/var/log/squid/cache.log"}
)
STDIO_LINES = ("access_log stdio:/dev/stdout", "cache_log stdio:/dev/stderr")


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


def tmpfs_modes(volumes=VOLUMES, service=SERVICE):
    """Args:
    volumes: the parsed ``meta/volumes.yml``.
    service: the service whose tmpfs mounts are collected.

    Returns:
        ``{target: mode}`` of every tmpfs the service mounts, ``None`` where
        the mount sets no mode.
    """
    return {
        mount["target"]: mount.get("mode")
        for entry in volumes.values()
        if entry.get("type") == "tmpfs"
        for mount in entry.get("mounts") or []
        if mount.get("service") == service
    }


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
    modes: :func:`tmpfs_modes` or :func:`workspace_tmpfs_modes`.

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
        Every log directive that is missing, writes outside a tmpfs of the
        egress, or names a file the image entrypoint does not forward.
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
        if path not in ENTRYPOINT_FORWARDED:
            findings.append(
                f"{directive} writes {path}, which no entrypoint tail forwards"
            )
    return findings


class TestEgressLogs(unittest.TestCase):
    def test_squid_logs_to_files_the_entrypoint_forwards(self):
        config = render("squid.conf", [])
        self.assertEqual(log_findings(config), [])
        self.assertEqual(set(log_paths(config).values()), ENTRYPOINT_FORWARDED)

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
                "access_log writes /dev/stdout, which no entrypoint tail forwards",
                "cache_log writes /dev/stderr outside a tmpfs of the egress",
                "cache_log writes /dev/stderr, which no entrypoint tail forwards",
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

    def test_the_proxy_user_writes_the_log_tmpfs_of_both_egress_proxies(self):
        config = render("squid.conf", [])
        self.assertEqual(log_dir_findings(config, tmpfs_modes()), [])
        self.assertEqual(
            log_dir_findings(config, workspace_tmpfs_modes(render_workspace())), []
        )

    def test_negative_control_a_log_tmpfs_without_a_mode_is_reported(self):
        config = render("squid.conf", [])
        volumes = copy.deepcopy(VOLUMES)
        for mount in volumes["semaphore_egress_scratch"]["mounts"]:
            mount.pop("mode", None)
        project = render_workspace()
        egress = project["services"][SERVICE]
        egress["tmpfs"] = [entry.split(":")[0] for entry in egress["tmpfs"]]
        expected = ["/var/log/squid is a tmpfs of mode None proxy cannot write"]
        self.assertEqual(log_dir_findings(config, tmpfs_modes(volumes)), expected)
        self.assertEqual(
            log_dir_findings(config, workspace_tmpfs_modes(project)), expected
        )

    def test_negative_control_a_log_tmpfs_closed_to_others_is_reported(self):
        self.assertEqual(
            log_dir_findings(render("squid.conf", []), {"/var/log/squid": "0755"}),
            ["/var/log/squid is a tmpfs of mode 0755 proxy cannot write"],
        )


if __name__ == "__main__":
    unittest.main()
