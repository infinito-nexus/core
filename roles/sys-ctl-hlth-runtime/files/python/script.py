#!/usr/bin/env python3
# nocheck: file-size - sys-service installs this one file on every node, which runs it without the repository, so the engine pipeline cannot move into importable modules
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import itertools
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

PROBE_MARKER = "INFINITO-RUNTIME-PROBE"
HARDENED_SETTINGS = ("expose_php", "session.upload_progress.enabled")
PHP_PROBE = (
    f'echo "\\n{PROBE_MARKER}|", ini_get("expose_php"), "|", '
    'ini_get("session.upload_progress.enabled"), "\\n";'
)
NO_BINARY_EXIT_CODES = frozenset({126, 127})
KILLED_EXIT_CODE = 137
RECYCLE_SETTLE_SECONDS = 5
EXEC_TIMEOUT_SECONDS = 60
ENABLED_VALUES = frozenset({"1", "on", "yes", "true"})
PHASES = ("probe", "scan")
SNAPSHOT = "probe.json"

SCANNERS = ("trivy", "grype", "osv")
SBOM_BUILDER = "syft"
ENGINES = (*SCANNERS, SBOM_BUILDER)
SBOM_READERS = frozenset({"grype", "osv"})
IMAGE_MOUNT_READERS = frozenset({SBOM_BUILDER})
IMAGE_CATALOGERS = "image,file"
IMAGE_MOUNT_SINCE = (28, 0, 0)
IMAGE_MOUNT_LONG_LAYER_NAMES = ((29, 0, 0), (29, 1, 4))
IMAGE_MOUNT_API = (1, 48)
DOCKER_RELEASE = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)")
DOCKER_API = re.compile(r"([0-9]+)\.([0-9]+)")
DOCKER_VERSION_FORMAT = "{{.Server.Version}} {{.Client.APIVersion}}"
RUNTIME_ENGINE = "grype"
RUNTIME_ARTIFACT_TYPE = "binary"
TARGET_KINDS = ("host", "container")
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "NEGLIGIBLE", "NONE", "UNKNOWN")
ACTIONS = ("fail", "warn")
SUPPRESSED = "suppressed"
VERDICTS = (*ACTIONS, SUPPRESSED)
CLEAN = "ok"
METRIC = "infinito_hlth_runtime"
METRIC_LABELS = ("host", "target", "kind", "image", "severity", "scanner", "verdict")
FINDINGS_LOG = "findings.jsonl"
REPORT = "report.json"
CVE_PATTERN = re.compile(r"^CVE-\d{4}-\d{4,}$")
OSV_DB_LAYOUT = "osv-scalibr"
OSV_MISSING_DB = re.compile(r"could not load db for (.+?) ecosystem")
OSV_NO_DATABASE = "no OSV database for"
OSV_DOWNLOAD = "--download-offline-databases"
SUCCESS = frozenset({0})
OSV_ACCEPTED_EXIT_CODES = frozenset({0, 1, 128})
OSV_SOURCE_PURL_TYPES = ("deb", "apk")
OS_PACKAGE_TYPES = frozenset({"deb", "rpm", "apk"})
OWNERSHIP_RELATION = "ownership-by-file-overlap"
SYFT_ID_QUALIFIER = "package-id"
UPSTREAM_QUALIFIER = re.compile(r"([?&])upstream=([^&#]+)")
MAJOR_VERSION = re.compile(r"[0-9]+")
MEM_LIMIT = re.compile(r"(?=[0-9.]*[1-9])[0-9]+(\.[0-9]+)?[bkmg]", re.IGNORECASE)
MEM_UNITS = {"b": 1, "k": 2**10, "m": 2**20, "g": 2**30}
GO_MEMORY_SHARE = 0.9
HOST_ROOT = "/host"
IMAGE_ROOT = "/image"
WORK = "/work"
SBOM = "/sbom"
CACHE = "/cache"
DOCKER_SOCKET = "/var/run/docker.sock"
SHARED_KERNEL_RUNTIME = "runc"
JOB_TIMEOUT_SECONDS = 4 * 3600
SBOM_RETENTION_SECONDS = 7 * 24 * 3600
RUN_PREFIX = "run-"
DB_ATTEMPTS = 3
DB_RETRY_SECONDS = 30
SBOM_SEED = "sbom-seed"
DB_MARKERS = {
    "trivy": ("db/trivy.db", "java-db/trivy-java.db"),
    "grype": ("6/vulnerability.db",),
    "osv": (OSV_DB_LAYOUT,),
}
GRYPE_MAX_BUILT_AGE = dt.timedelta(hours=120)


@dataclass(frozen=True)
class Container:
    id: str
    name: str
    stack: str | None
    service: str | None
    image: str
    image_name: str


@dataclass(frozen=True)
class PhpProbe:
    settings: dict


class ProbeError(RuntimeError):
    pass


class ProbeKilledError(ProbeError):
    pass


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class OsRelease:
    """
    Args:
        name: the ``operating-system`` component name of a Syft CycloneDX
            SBOM, the ``ID`` of ``/etc/os-release``.
        version: its major version.
        until: the last day Grype alone scans its OS packages.
    """

    name: str
    version: str
    until: dt.date


@dataclass(frozen=True)
class ScanConfig:
    """What the vulnerability scan covers and when it fails.

    Args:
        targets: subset of :data:`TARGET_KINDS`.
        engines: subset of :data:`ENGINES` holding at least one scanner.
        severity: ``{severity: action}`` with each action in :data:`ACTIONS`;
            a severity it does not name is below the threshold.
        fixed_only: report only findings with a fixed version.
        workers: parallel engine runs.
        cpus: the CPUs each engine container may use; ``None`` leaves the
            engines uncapped.
        mem_limit: the memory each engine container may use, a number with
            the unit ``b``, ``k``, ``m`` or ``g``, such as ``4g``; ``None``
            leaves the engines uncapped.
        db_update: download and refresh the databases; ``False`` reads
            databases that were provided and fails when one is missing.
        trivy_unmatched_os: the OS releases whose OS packages Trivy leaves
            to Grype.
        osv_db_max_age: with ``db_update``, the age below which OSV's
            database is used as it is instead of downloaded inside the scan.
    """

    targets: tuple[str, ...]
    engines: tuple[str, ...]
    severity: Mapping[str, str]
    fixed_only: bool
    workers: int
    cpus: float | None
    mem_limit: str | None
    db_update: bool
    trivy_unmatched_os: tuple[OsRelease, ...]
    osv_db_max_age: dt.timedelta

    def scanners(self) -> tuple[str, ...]:
        return tuple(engine for engine in SCANNERS if engine in self.engines)

    def reads_sbom(self, engine: str) -> bool:
        return engine in SBOM_READERS and SBOM_BUILDER in self.engines

    def runtime_pass(self) -> bool:
        """Whether Grype scans the source-built runtimes Syft found.

        Only Grype matches a runtime compiled from source, such as the PHP
        of the official ``php`` images, through its CPE; Trivy and OSV do
        not see it. Without Grype in the list, Grype still scans the
        binary-classified packages of every SBOM.
        """
        return RUNTIME_ENGINE not in self.engines and SBOM_BUILDER in self.engines

    def databases(self) -> tuple[str, ...]:
        """The scanners whose database the scan needs."""
        needed = set(self.scanners()) | (
            {RUNTIME_ENGINE} if self.runtime_pass() else set()
        )
        return tuple(engine for engine in SCANNERS if engine in needed)


@dataclass(frozen=True)
class Target:
    """One thing a scanner reads.

    Args:
        key: file-name-safe identity.
        kind: ``host`` or ``container``.
        ref: the image id, or :data:`HOST_ROOT`.
        label: the image name or the host name.
        owners: ``(stack, service)`` of every container running the image.
        owner_tags: ``((stack, service), tag)`` pairs, the image tag each
            owner runs the image under; empty for the host.
    """

    key: str
    kind: str
    ref: str
    label: str
    owners: tuple[tuple[str | None, str | None], ...]
    owner_tags: tuple[tuple[tuple[str | None, str | None], str], ...]

    def tag_of(self, owner: tuple[str | None, str | None]) -> str | None:
        return dict(self.owner_tags).get(owner)


@dataclass(frozen=True)
class Finding:
    """One vulnerable package as one engine reports it.

    Args:
        engine: the scanner.
        target: :attr:`Target.key`.
        package: package name.
        installed: installed version.
        fixed: fixed version(s), empty when there is none.
        ids: vulnerability ids, CVE ids first.
        severity: one of :data:`SEVERITIES`.
        location: the path the engine found the package at, empty when it
            names none; excluded from equality and hashing.
    """

    engine: str
    target: str
    package: str
    installed: str
    fixed: str
    ids: tuple[str, ...]
    severity: str
    location: str = field(default="", compare=False)

    @property
    def id(self) -> str:
        return self.ids[0]


@dataclass(frozen=True)
class Suppression:
    """One accepted CVE, or every finding of one image tag.

    Args:
        id: the CVE id, ``None`` for an image tag entry.
        image_tag: the image tag, ``None`` for a CVE entry.
        until: the last day the suppression applies.
    """

    id: str | None
    image_tag: str | None
    until: dt.date

    @property
    def subject(self) -> str:
        return self.id or f"image tag {self.image_tag}"


@dataclass(frozen=True)
class Suppressions:
    """Accepted CVEs.

    Args:
        containers: ``{stack: {service: [Suppression]}}``.
        host: ``{engine: [Suppression]}`` for host findings.
    """

    containers: Mapping[str, Mapping[str, Sequence[Suppression]]]
    host: Mapping[str, Sequence[Suppression]]


@dataclass(frozen=True)
class Step:
    """One engine run.

    Args:
        label: what the run is, for error lines; its first word is the engine.
        argv: the command.
        accept: exit codes that mean success.
        scratch: the run's temporary directory, a name under the work
            directory; consecutive steps of a lane naming the same one share it.
        reads_image: whether the run takes the image slot: it reads a local
            image, through an image mount or by exporting it into its
            scratch, or it is the OSV-Scanner SBOM run; such runs take turns,
            see :class:`ImageSlot`.
        publish: ``(staged, final)`` host paths of the files the run writes
            into a directory other scans read: a successful run renames each
            staged file onto its final path, any other run removes it, and
            a run whose final paths all hold whole JSON documents when its
            turn comes is not started; empty for a run that publishes none.
    """

    label: str
    argv: tuple[str, ...]
    accept: frozenset[int]
    scratch: str
    reads_image: bool
    publish: tuple[tuple[Path, Path], ...] = ()

    @property
    def container(self) -> str | None:
        """
        Returns:
            The name of the container the run starts, ``None`` for a run that
            starts none.
        """
        if "--name" not in self.argv:
            return None
        return self.argv[self.argv.index("--name") + 1]


@dataclass(frozen=True)
class Run:
    """One run of the check, as every output names it.

    Args:
        id: unique id of the run.
        started: when the run started, timezone-aware UTC.
        host: the node's host name.
        environment: the deployment environment, e.g. ``production``.
    """

    id: str
    started: dt.datetime
    host: str
    environment: str

    def timestamp(self) -> str:
        return self.started.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Check the PHP hardening and the vulnerabilities of this node."
    )
    parser.add_argument(
        "--phase",
        required=True,
        choices=PHASES,
        help=(
            f"{PHASES[0]}: list and probe the running containers into {SNAPSHOT} "
            f"under --cache-dir; {PHASES[1]}: scan and judge that snapshot"
        ),
    )
    parser.add_argument(
        "--hardened",
        required=True,
        help='JSON: {"<stack>": ["<service mounting php_hardening>", ...]}',
    )
    parser.add_argument(
        "--scan",
        required=True,
        help=(
            "JSON: targets, engines, severity, fixed_only, workers, cpus, "
            "mem_limit, db_update, trivy_unmatched_os"
        ),
    )
    parser.add_argument(
        "--images",
        required=True,
        help='JSON: {"<engine>": "<image>:<version>"}',
    )
    parser.add_argument(
        "--suppressions",
        required=True,
        help='JSON: {"containers": {stack: {service: [..]}}, "host": {engine: [..]}}',
    )
    parser.add_argument(
        "--cache-dir", required=True, help="Scratch of every run and host reports"
    )
    parser.add_argument(
        "--sbom-dir",
        required=True,
        help="Container SBOMs and engine reports by image id, shareable by nodes",
    )
    parser.add_argument(
        "--database-dir", required=True, help="Vulnerability databases, one per scanner"
    )
    parser.add_argument(
        "--host-excludes",
        required=True,
        help="JSON: absolute host paths the host scan skips",
    )
    parser.add_argument(
        "--host-exclude-names",
        required=True,
        help="JSON: directory names or relative paths the host scan skips at any depth",
    )
    parser.add_argument(
        "--environment", required=True, help="Deployment environment of the node"
    )
    parser.add_argument(
        "--host",
        required=True,
        help="Inventory name of the node: the report's host and the metrics label",
    )
    parser.add_argument(
        "--report-dir", required=True, help=f"Directory of {REPORT}, the last run"
    )
    parser.add_argument(
        "--log-dir", required=True, help=f"Directory of {FINDINGS_LOG}, every run"
    )
    parser.add_argument(
        "--metrics-file",
        help="Prometheus textfile to write; omitted or empty writes none",
    )
    return parser.parse_args(argv)


def identity(labels: dict | None) -> tuple[str | None, str | None]:
    """Return the ``(stack, service)`` a container belongs to.

    Args:
        labels: the container's ``Config.Labels``, ``None`` when it has none.

    Returns:
        The swarm stack and service or the compose project and service;
        ``(None, None)`` for a container started outside both.
    """
    if not labels:
        return None, None
    stack = labels.get("com.docker.stack.namespace")
    if stack:
        service = labels["com.docker.swarm.service.name"]
        return stack, service.removeprefix(f"{stack}_")
    project = labels.get("com.docker.compose.project")
    if project:
        return project, labels["com.docker.compose.service"]
    return None, None


def running_containers() -> list[Container]:
    ids = subprocess.run(
        ["container", "ps", "-q", "--no-trunc"],
        capture_output=True,
        text=True,
        check=True,
        timeout=EXEC_TIMEOUT_SECONDS,
    ).stdout.split()
    if not ids:
        return []
    inspected = json.loads(
        subprocess.run(
            ["container", "inspect", "--type", "container", *ids],
            capture_output=True,
            text=True,
            check=True,
            timeout=EXEC_TIMEOUT_SECONDS,
        ).stdout
    )
    containers = []
    for entry in inspected:
        stack, service = identity(entry["Config"]["Labels"])
        containers.append(
            Container(
                id=entry["Id"],
                name=entry["Name"].lstrip("/"),
                stack=stack,
                service=service,
                image=entry["Image"],
                image_name=entry["Config"]["Image"],
            )
        )
    return containers


def parse_probe(stdout: str) -> PhpProbe:
    """Read the probe line out of the ``php -r`` output.

    Args:
        stdout: everything php printed, startup warnings included.

    Returns:
        Whether each of HARDENED_SETTINGS is on.
    """
    for line in stdout.splitlines():
        if not line.startswith(f"{PROBE_MARKER}|"):
            continue
        values = line.split("|")[1:]
        if len(values) != len(HARDENED_SETTINGS):
            raise ProbeError(f"malformed probe line: {line!r}")
        return PhpProbe(
            settings={
                name: value.strip().lower() in ENABLED_VALUES
                for name, value in zip(HARDENED_SETTINGS, values, strict=True)
            },
        )
    raise ProbeError(f"php printed no probe line: {stdout.strip()!r}")


def probe_php(container_id: str) -> PhpProbe | None:
    """Run the PHP probe inside a container.

    Args:
        container_id: the container to exec into.

    Returns:
        The probe result, or ``None`` when the container has no ``php``.
    """
    try:
        result = subprocess.run(
            ["container", "exec", container_id, "php", "-r", PHP_PROBE],
            capture_output=True,
            text=True,
            check=False,
            timeout=EXEC_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProbeError(f"php did not answer within {exc.timeout}s") from exc
    if result.returncode in NO_BINARY_EXIT_CODES:
        return None
    if result.returncode != 0:
        output = result.stderr.strip() or result.stdout.strip()
        error = (
            ProbeKilledError if result.returncode == KILLED_EXIT_CODE else ProbeError
        )
        raise error(f"php exited {result.returncode}: {output}")
    return parse_probe(result.stdout)


def container_running(container_id: str) -> bool:
    """Tell whether a container still runs.

    Args:
        container_id: the container to inspect.

    Returns:
        ``False`` only when the container engine reports it stopped or no
        longer knows it; ``True`` while it runs, and also when the engine does
        not answer in time or the inspection fails for another reason, so a
        probe error then stays a failure.
    """
    try:
        result = subprocess.run(
            [
                "container",
                "inspect",
                "--type",
                "container",
                "--format",
                "{{.State.Running}}",
                container_id,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=EXEC_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return True
    if result.returncode == 0:
        return result.stdout.strip() == "true"
    return "no such container" not in result.stderr.lower()


class ContainerStoppedError(Exception):
    pass


def _probe_once(container_id: str, probe, running) -> PhpProbe | None:
    """
    Args:
        container_id: the container to probe.
        probe: callable returning a :class:`PhpProbe` or ``None`` per id.
        running: callable telling whether a container id still runs.

    Returns:
        The probe result.

    Raises:
        ProbeError: the probe failed while the container runs.
        ContainerStoppedError: the container no longer runs after a probe error.
    """
    try:
        return probe(container_id)
    except ProbeError:
        if not running(container_id):
            raise ContainerStoppedError(container_id) from None
        raise


def probe_settled(container_id: str, probe, running) -> PhpProbe | None:
    """
    Args:
        container_id: the container to probe.
        probe: callable returning a :class:`PhpProbe` or ``None`` per id.
        running: callable telling whether a container id still runs.

    Returns:
        The result of the first probe, or of a second one taken
        RECYCLE_SETTLE_SECONDS later when the first was killed while the
        container kept running.

    Raises:
        ProbeError: the probe failed while the container runs, killed twice
            or failed any other way.
        ContainerStoppedError: the container no longer runs after a probe error.
    """
    try:
        return _probe_once(container_id, probe, running)
    except ProbeKilledError:
        time.sleep(RECYCLE_SETTLE_SECONDS)
    return _probe_once(container_id, probe, running)


def check(
    containers: list[Container],
    hardened: dict,
    probe,
    running,
) -> tuple[list[str], list[str]]:
    """Evaluate the PHP hardening of every container.

    A probe error counts as a failure only while the container still runs;
    a probe killed while the container keeps running is retried once first.
    A container that is stopped or gone when it is inspected after the error,
    as a swarm task that recycles itself is, is reported as info instead,
    even when it stopped only after its probe had failed.

    Args:
        containers: the running containers.
        hardened: ``{stack: [service, ...]}`` that must run hardened PHP.
        probe: callable returning a :class:`PhpProbe` or ``None`` per id.
        running: callable telling whether a container id still runs.

    Returns:
        ``(failures, infos)`` as printable lines.
    """
    failures: list[str] = []
    infos: list[str] = []
    for container in sorted(containers, key=lambda c: c.name):
        in_hardened_stack = container.stack in hardened
        must_harden = (
            in_hardened_stack and container.service in hardened[container.stack]
        )
        if not in_hardened_stack:
            continue
        try:
            result = probe_settled(container.id, probe, running)
        except ProbeError as exc:
            failures.append(f"{container.name}: {exc}")
            continue
        except ContainerStoppedError:
            infos.append(
                f"{container.name}: not running when inspected after its "
                "probe error, skipped"
            )
            continue
        if result is None:
            if must_harden:
                failures.append(
                    f"{container.name}: declares php_hardening but has no php to verify it"
                )
            continue
        enabled = [name for name, on in result.settings.items() if on]
        if not enabled:
            continue
        message = f"{container.name}: {', '.join(enabled)} on"
        if must_harden:
            failures.append(f"{message}, the php_hardening ini is not in effect")
        else:
            infos.append(f"{message} (sidecar without php_hardening)")
    return failures, infos


def severity_actions(raw) -> dict[str, str]:
    """Validate the mapping of severity to action.

    Args:
        raw: ``{severity: action}``, e.g. ``{CRITICAL: fail, HIGH: warn}``.

    Returns:
        The mapping in :data:`SEVERITIES` order.

    Raises:
        ConfigError: *raw* is the retired list form, empty, names an unknown
            severity or maps one to anything but an entry of :data:`ACTIONS`.
    """
    if isinstance(raw, list):
        raise ConfigError(
            "severity must map each severity to fail or warn, e.g. "
            "{CRITICAL: fail, HIGH: warn}; the list form is no longer accepted"
        )
    if not isinstance(raw, Mapping) or not raw:
        raise ConfigError(
            "severity must be a non-empty mapping of severity to fail or warn"
        )
    unknown = sorted(str(key) for key in raw if key not in SEVERITIES)
    if unknown:
        raise ConfigError(
            f"unknown severity: {', '.join(unknown)}; expected {', '.join(SEVERITIES)}"
        )
    invalid = sorted(
        f"{key}: {value}" for key, value in raw.items() if value not in ACTIONS
    )
    if invalid:
        raise ConfigError(
            f"severity actions must be {' or '.join(ACTIONS)}; got {', '.join(invalid)}"
        )
    return {severity: raw[severity] for severity in SEVERITIES if severity in raw}


def os_releases(raw) -> tuple[OsRelease, ...]:
    """
    Args:
        raw: ``[{name, version, until}]`` with ``version`` a bare major
            version and ``until`` as ``YYYY-MM-DD``.

    Raises:
        ConfigError: *raw* is no list, an entry lacks a field or its version
            is no bare major version.
    """
    if not isinstance(raw, list):
        raise ConfigError("trivy_unmatched_os must be a list")
    try:
        releases = tuple(
            OsRelease(
                name=str(item["name"]),
                version=str(item["version"]),
                until=dt.date.fromisoformat(str(item["until"])),
            )
            for item in raw
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(
            f"trivy_unmatched_os entries need name, version and until: {exc}"
        ) from exc
    for release in releases:
        if not MAJOR_VERSION.fullmatch(release.version):
            raise ConfigError(
                f"trivy_unmatched_os version {release.version!r} of {release.name} "
                "is no bare major version"
            )
    return releases


def osv_db_max_age(hours: object) -> dt.timedelta:
    """
    Args:
        hours: ``osv_db_max_age_hours``, a positive number of hours.

    Raises:
        ConfigError: *hours* is no positive number.
    """
    if isinstance(hours, bool) or not isinstance(hours, int | float) or hours <= 0:
        raise ConfigError("osv_db_max_age_hours must be a positive number")
    return dt.timedelta(hours=hours)


def _below_root(path: str) -> bool:
    parts = [part for part in path.split("/") if part]
    return (
        path.startswith("/") and bool(parts) and all(part.strip(".") for part in parts)
    )


def host_excludes(paths: object) -> list[str]:
    """Args:
        paths: absolute paths the host scan skips.

    Returns:
        The paths with repeated and trailing separators collapsed.

    Raises:
        ConfigError: not a list of strings, or a path is relative, the root
            itself or holds a dot segment.
    """
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        raise ConfigError("host_excludes must be a list of path strings")
    invalid = [path for path in paths if not _below_root(path)]
    if invalid:
        raise ConfigError(f"host_excludes needs absolute paths below /: {invalid}")
    return ["/" + "/".join(part for part in path.split("/") if part) for path in paths]


def scan_config(raw: Mapping) -> ScanConfig:
    """Validate the scan configuration.

    Args:
        raw: ``targets``, ``engines``, ``severity``, ``fixed_only``,
            ``workers``, ``cpus``, ``mem_limit``, ``db_update``,
            ``trivy_unmatched_os`` and ``osv_db_max_age_hours``.

    Raises:
        ConfigError: a value is missing, unknown or contradictory.
    """
    required = {
        "targets",
        "engines",
        "severity",
        "fixed_only",
        "workers",
        "cpus",
        "mem_limit",
        "db_update",
        "trivy_unmatched_os",
        "osv_db_max_age_hours",
    }
    missing = sorted(required - set(raw))
    if missing:
        raise ConfigError(
            f"scan config lacks {', '.join(missing)}; set it in the --scan JSON"
        )
    for key, known in (
        ("targets", TARGET_KINDS),
        ("engines", ENGINES),
    ):
        values = raw[key]
        if not isinstance(values, list) or not values:
            raise ConfigError(f"{key} must be a non-empty list")
        unknown = sorted(set(values) - set(known))
        if unknown:
            raise ConfigError(
                f"unknown {key}: {', '.join(unknown)}; expected {', '.join(known)}"
            )
    for key in ("fixed_only", "db_update"):
        if not isinstance(raw[key], bool):
            raise ConfigError(f"{key} must be true or false")
    workers = raw["workers"]
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ConfigError("workers must be a positive integer")
    cpus = raw["cpus"]
    if cpus is not None and (
        isinstance(cpus, bool) or not isinstance(cpus, int | float) or cpus <= 0
    ):
        raise ConfigError("cpus must be a positive number or null")
    mem_limit = raw["mem_limit"]
    if mem_limit is not None and (
        not isinstance(mem_limit, str) or not MEM_LIMIT.fullmatch(mem_limit)
    ):
        raise ConfigError("mem_limit must be a positive size such as 4g or null")
    config = ScanConfig(
        targets=tuple(kind for kind in TARGET_KINDS if kind in raw["targets"]),
        engines=tuple(engine for engine in ENGINES if engine in raw["engines"]),
        severity=severity_actions(raw["severity"]),
        fixed_only=raw["fixed_only"],
        workers=workers,
        cpus=None if cpus is None else float(cpus),
        mem_limit=mem_limit,
        db_update=raw["db_update"],
        trivy_unmatched_os=os_releases(raw["trivy_unmatched_os"]),
        osv_db_max_age=osv_db_max_age(raw["osv_db_max_age_hours"]),
    )
    if not config.scanners():
        raise ConfigError(
            f"engines name no scanner; expected one of {', '.join(SCANNERS)}"
        )
    if RUNTIME_ENGINE not in config.engines and SBOM_BUILDER not in config.engines:
        raise ConfigError(
            f"source-built runtimes need {RUNTIME_ENGINE} or {SBOM_BUILDER} in engines"
        )
    if (
        "osv" in config.engines
        and "host" in config.targets
        and not config.reads_sbom("osv")
    ):
        raise ConfigError("osv reads no OS packages of the host without syft")
    return config


def suppressions_from_json(raw: Mapping) -> Suppressions:
    def entries(items: Iterable[Mapping]) -> tuple[Suppression, ...]:
        return tuple(
            Suppression(
                id=item["id"],
                image_tag=item["image_tag"],
                until=dt.date.fromisoformat(item["until"]),
            )
            for item in items
        )

    return Suppressions(
        containers={
            stack: {service: entries(items) for service, items in services.items()}
            for stack, services in raw["containers"].items()
        },
        host={engine: entries(items) for engine, items in raw["host"].items()},
    )


def vulnerability_ids(ids: Iterable[str]) -> tuple[str, ...]:
    """Return the distinct ids, CVE ids first, each part sorted."""
    unique = {item for item in ids if item}
    cves = sorted(item for item in unique if CVE_PATTERN.match(item))
    return (*cves, *sorted(unique - set(cves)))


def cvss_severity(score: str) -> str:
    """Map a CVSS base score to its qualitative rating."""
    if not score:
        return "UNKNOWN"
    value = float(score)
    if value >= 9.0:
        return "CRITICAL"
    if value >= 7.0:
        return "HIGH"
    if value >= 4.0:
        return "MEDIUM"
    if value > 0.0:
        return "LOW"
    return "NONE"


def parse_trivy(report: Mapping, target: str) -> list[Finding]:
    """Normalise a ``trivy --format json`` report."""
    return [
        Finding(
            engine="trivy",
            target=target,
            package=vuln["PkgName"],
            installed=vuln["InstalledVersion"],
            fixed=vuln.get("FixedVersion") or "",
            ids=vulnerability_ids(
                [vuln["VulnerabilityID"], *(vuln.get("VendorIDs") or [])]
            ),
            severity=vuln["Severity"].upper(),
            location=vuln.get("PkgPath") or result.get("Target") or "",
        )
        for result in report.get("Results") or []
        for vuln in result.get("Vulnerabilities") or []
    ]


def parse_grype(report: Mapping, target: str) -> list[Finding]:
    """Normalise a ``grype -o json`` report."""
    findings = []
    for match in report["matches"]:
        vuln = match["vulnerability"]
        artifact = match["artifact"]
        fix = vuln["fix"]
        related = [item["id"] for item in match.get("relatedVulnerabilities") or []]
        findings.append(
            Finding(
                engine="grype",
                target=target,
                package=artifact["name"],
                installed=artifact["version"],
                fixed=", ".join(fix["versions"]) if fix["state"] == "fixed" else "",
                ids=vulnerability_ids([vuln["id"], *related]),
                severity=vuln["severity"].upper(),
                location=next(
                    (
                        item["path"]
                        for item in artifact.get("locations") or []
                        if item.get("path")
                    ),
                    "",
                ),
            )
        )
    return findings


def _osv_fixed(vulns: Iterable[Mapping], package: Mapping) -> str:
    fixed = {
        event["fixed"]
        for vuln in vulns
        for affected in vuln.get("affected") or []
        if affected["package"]["name"] == package["name"]
        and affected["package"]["ecosystem"] == package["ecosystem"]
        for version_range in affected.get("ranges") or []
        for event in version_range.get("events") or []
        if "fixed" in event
    }
    return ", ".join(sorted(fixed))


def parse_osv(report: Mapping, target_of: Callable[[str], str]) -> list[Finding]:
    """Normalise an ``osv-scanner --format json`` report.

    Args:
        report: the report.
        target_of: maps a result's ``source.path`` to its target key.

    Returns:
        One finding per package and OSV group. The severity is the group's
        highest CVSS score mapped by :func:`cvss_severity`; the fixed
        versions are the ``fixed`` events of the group's ranges for that
        package.
    """
    findings = []
    for result in report.get("results") or []:
        target = target_of(result["source"]["path"])
        for entry in result["packages"]:
            package = entry["package"]
            by_id = {vuln["id"]: vuln for vuln in entry.get("vulnerabilities") or []}
            for group in entry.get("groups") or []:
                members = [by_id[item] for item in group["ids"] if item in by_id]
                ids = [*group["ids"], *(group.get("aliases") or [])]
                for vuln in members:
                    ids += [*(vuln.get("aliases") or []), *(vuln.get("upstream") or [])]
                findings.append(
                    Finding(
                        engine="osv",
                        target=target,
                        package=package["name"],
                        installed=package["version"],
                        fixed=_osv_fixed(members, package),
                        ids=vulnerability_ids(ids),
                        severity=cvss_severity(group.get("max_severity") or ""),
                        location=result["source"]["path"],
                    )
                )
    return findings


def osv_matchable(components: Sequence[dict]) -> list[dict]:
    """Drop, at any depth, the components OSV cannot match.

    OSV walks nested ``components`` too and writes one warning line for each
    component with neither a purl nor a CPE before it skips it; for the file
    entries of a host SBOM that floods the journal with hundreds of thousands
    of lines. The matchable children of a dropped component move up to its
    place, so OSV reads exactly the components it matched before.

    Args:
        components: a CycloneDX ``components`` list, changed in place.

    Returns:
        The matchable components of the list, each keeping only its matchable
        nested components.
    """
    kept = []
    for component in components:
        nested = osv_matchable(component.pop("components", None) or [])
        if component.get("purl") or component.get("cpe"):
            if nested:
                component["components"] = nested
            kept.append(component)
        else:
            kept.extend(nested)
    return kept


def os_owned_ids(syft: Mapping) -> frozenset[str]:
    """
    Args:
        syft: a Syft ``syft-json`` document.

    Returns:
        The ids of every artifact whose files a ``deb``, ``rpm`` or ``apk``
        package of the same version owns, as Grype drops them; a copy
        vendored at its own version (``wheel`` inside ``python3-setuptools``)
        stays.
    """
    artifacts = {artifact["id"]: artifact for artifact in syft.get("artifacts") or []}
    return frozenset(
        relation["child"]
        for relation in syft.get("artifactRelationships") or []
        if relation["type"] == OWNERSHIP_RELATION
        and same_version_os_owner(
            artifacts[relation["parent"]], artifacts[relation["child"]]
        )
    )


def same_version_os_owner(parent: Mapping, child: Mapping) -> bool:
    """
    Args:
        parent: the owning Syft artifact of an ownership relation.
        child: the owned Syft artifact.

    Returns:
        Whether ``parent`` is a distro package whose version starts with the
        non-empty version of ``child``.
    """
    return (
        parent["type"] in OS_PACKAGE_TYPES
        and bool(child["version"])
        and parent["version"].startswith(child["version"])
    )


def syft_id(component: Mapping) -> str | None:
    """
    Returns:
        The Syft artifact id of a CycloneDX component: the ``package-id``
        qualifier of its ``bom-ref``, the bare ``bom-ref`` when it carries
        none, ``None`` without a ``bom-ref``.
    """
    bom_ref = component.get("bom-ref")
    if bom_ref is None:
        return None
    for key, value in urllib.parse.parse_qsl(bom_ref.partition("?")[2]):
        if key == SYFT_ID_QUALIFIER:
            return value
    return bom_ref


def osv_sbom(cyclonedx: Mapping, syft: Mapping) -> dict:
    """Return a CycloneDX copy whose distro purls name the source package.

    OSV keys Debian, Ubuntu and Alpine advisories by source package, while
    Syft names the binary package and carries the source in the ``upstream``
    qualifier (``libssl3`` from ``openssl``). The copy holds only the
    components :func:`osv_matchable` keeps, minus those an OS package owns:
    the CycloneDX format loses that ownership, so OSV would report a
    dpkg-installed ``python3-pil`` as the PyPI package ``pillow``.

    Args:
        cyclonedx: a Syft ``cyclonedx-json`` document.
        syft: the ``syft-json`` document of the same scan.
    """
    document = json.loads(json.dumps(cyclonedx))
    owned = os_owned_ids(syft)
    if "components" in document:
        document["components"] = [
            component
            for component in osv_matchable(document["components"] or [])
            if syft_id(component) not in owned
        ]
    for component in document.get("components") or []:
        purl = component.get("purl") or ""
        kind = purl.removeprefix("pkg:").partition("/")[0]
        match = UPSTREAM_QUALIFIER.search(purl)
        if kind not in OSV_SOURCE_PURL_TYPES or match is None:
            continue
        head, sep, qualifiers = purl.partition("?")
        path, _, version = head.partition("@")
        source, _, source_version = urllib.parse.unquote(match.group(2)).partition("@")
        namespace = path.rpartition("/")[0]
        component["purl"] = (
            f"{namespace}/{source}@{source_version or version}{sep}{qualifiers}"
        )
    return document


def runtime_sbom(syft: Mapping) -> dict | None:
    """Return a Syft JSON copy that holds only the binary-classified packages.

    Args:
        syft: a Syft ``syft-json`` document.

    Returns:
        The reduced document, or ``None`` when Syft classified no binary.
    """
    binaries = [
        artifact
        for artifact in syft.get("artifacts") or []
        if artifact.get("type") == RUNTIME_ARTIFACT_TYPE
    ]
    if not binaries:
        return None
    reduced = {key: value for key, value in syft.items() if key != "files"}
    reduced["artifacts"] = binaries
    reduced["artifactRelationships"] = []
    return reduced


def threshold(finding: Finding, config: ScanConfig) -> str | None:
    """Map a finding to the action its severity carries.

    Returns:
        An entry of :data:`ACTIONS`, ``None`` below the threshold.
    """
    if config.fixed_only and not finding.fixed:
        return None
    return config.severity.get(finding.severity)


def image_tag(name: str) -> str:
    """Return the tag of an image reference, ``latest`` when it names none.

    Args:
        name: ``[registry/]repository[:tag][@digest]``.
    """
    repository = name.split("@", 1)[0].rsplit("/", 1)[-1]
    _, separator, tag = repository.partition(":")
    return tag if separator else "latest"


def matching(
    rules: Sequence[Suppression], finding: Finding, tag: str | None
) -> Suppression | None:
    """Return the suppression covering the finding, latest first.

    Args:
        rules: the suppressions of the finding's owner.
        finding: the finding.
        tag: the tag of the scanned image, ``None`` for the host, where no
            image tag entry applies.
    """
    hits = [
        rule
        for rule in rules
        if (
            rule.id in finding.ids
            if rule.id
            else tag is not None and rule.image_tag == tag
        )
    ]
    return max(hits, key=lambda rule: rule.until) if hits else None


def _owner_label(owner: tuple[str | None, str | None]) -> str:
    stack, service = owner
    if stack is None:
        return "unmanaged container"
    return f"{stack}/{service}"


@dataclass(frozen=True)
class Verdict:
    """One finding at the threshold, judged for one owner.

    Args:
        finding: the finding.
        target: the target it was found in.
        owner: the ``(stack, service)`` it is judged for, ``(None, None)``
            for the host and for unmanaged containers.
        rule: the suppression that names it, ``None`` when none does.
        suppressed: whether that suppression is still in force.
        action: what the finding's severity maps to, an entry of
            :data:`ACTIONS`.
    """

    finding: Finding
    target: Target
    owner: tuple[str | None, str | None]
    rule: Suppression | None
    suppressed: bool
    action: str

    @property
    def verdict(self) -> str:
        return SUPPRESSED if self.suppressed else self.action

    def where(self) -> str:
        scope = self.target.label
        if self.target.kind == "container":
            scope = f"{_owner_label(self.owner)} {scope}"
        return f"{self.finding.engine} {self.target.kind} {scope}"

    def detail(self) -> str:
        finding = self.finding
        fixed = f"fixed in {finding.fixed}" if finding.fixed else "no fix"
        line = f"{finding.id} {finding.severity} {finding.package} {finding.installed} ({fixed})"
        return f"{line} at {finding.location}" if finding.location else line


def verdicts(
    findings: Iterable[Finding],
    targets: Mapping[str, Target],
    config: ScanConfig,
    suppressions: Suppressions,
    today: dt.date,
) -> list[Verdict]:
    """Judge the findings against the threshold and the suppressions.

    A role's suppressions cover only the containers of its own stack and
    service; a host suppression covers only the engine it is declared
    under.
    """
    judged = []
    for finding in sorted(
        set(findings),
        key=lambda f: (f.target, f.engine, f.package, f.id, f.installed),
    ):
        action = threshold(finding, config)
        if action is None:
            continue
        target = targets[finding.target]
        for owner in owners_of(target):
            if target.kind == "host":
                rules = suppressions.host.get(finding.engine, ())
            elif owner[0] is None:
                rules = ()
            else:
                rules = suppressions.containers.get(owner[0], {}).get(owner[1], ())
            rule = matching(rules, finding, target.tag_of(owner))
            judged.append(
                Verdict(
                    finding,
                    target,
                    owner,
                    rule,
                    rule is not None and rule.until >= today,
                    action,
                )
            )
    return judged


def owners_of(target: Target) -> list[tuple[str | None, str | None]]:
    """Return the distinct owners a target's findings are judged for."""
    if target.kind == "host":
        return [(None, None)]
    return sorted(set(target.owners), key=str)


def report_lines(
    judged: Iterable[Verdict],
) -> tuple[list[str], list[str], list[str]]:
    """Return verdicts as printable lines.

    Returns:
        ``(failures, warnings, infos)``: unsuppressed verdicts whose action is
        ``fail``, those whose action is ``warn``, and suppressions.
    """
    failures: list[str] = []
    warnings: list[str] = []
    infos: list[str] = []
    for verdict in judged:
        line = f"{verdict.where()}: {verdict.detail()}"
        if verdict.suppressed:
            infos.append(f"{line} suppressed until {verdict.rule.until}")
            continue
        if verdict.rule is not None:
            infos.append(
                f"{verdict.where()}: suppression of {verdict.rule.subject} expired on {verdict.rule.until}"
            )
        (failures if verdict.action == "fail" else warnings).append(line)
    return failures, warnings, infos


def evaluate(
    findings: Iterable[Finding],
    targets: Mapping[str, Target],
    config: ScanConfig,
    suppressions: Suppressions,
    today: dt.date,
) -> tuple[list[str], list[str], list[str]]:
    """Return :func:`verdicts` as :func:`report_lines`."""
    return report_lines(verdicts(findings, targets, config, suppressions, today))


def scope(target: Target, owner: tuple[str | None, str | None]) -> tuple[str, str]:
    """Name one owner of a target for the outputs.

    Returns:
        ``(target, image)``: the owner and ``<image name>@<image id>`` for a
        container, the host name twice for the host.
    """
    if target.kind == "host":
        return target.label, target.label
    return _owner_label(owner), f"{target.label}@{target.ref}"


def record(verdict: Verdict, run: Run) -> dict:
    """Return one judged finding as the record every output carries."""
    finding = verdict.finding
    target, image = scope(verdict.target, verdict.owner)
    return {
        "run_id": run.id,
        "timestamp": run.timestamp(),
        "host": run.host,
        "environment": run.environment,
        "target": target,
        "kind": verdict.target.kind,
        "image": image,
        "scanner": finding.engine,
        "id": finding.id,
        "severity": finding.severity,
        "package": finding.package,
        "installed_version": finding.installed,
        "fixed_version": finding.fixed or None,
        "suppressed": verdict.suppressed,
        "suppressed_until": (
            verdict.rule.until.isoformat() if verdict.suppressed else None
        ),
        "verdict": verdict.verdict,
    }


def tally(verdicts_of: Iterable[str]) -> dict[str, int]:
    """Return the count of each entry of :data:`VERDICTS`."""
    counts = dict.fromkeys(VERDICTS, 0)
    for verdict in verdicts_of:
        counts[verdict] += 1
    return counts


def worst(counts: Mapping[str, int]) -> str:
    """Return ``fail`` or ``warn`` while one is counted, else :data:`CLEAN`."""
    return next((action for action in ACTIONS if counts[action]), CLEAN)


def error_engine(line: str) -> str:
    """Return the engine an error line starts with."""
    return line.split(" ", 1)[0].removesuffix(":")


@dataclass(frozen=True)
class Outcome:
    """Everything one run reports.

    Args:
        run: the run.
        targets: the scanned targets.
        records: :func:`record` of every verdict.
        errors: engine runs that did not deliver.
        engines: the configured engines.
        failed: whether the run fails.
        finished: when the scan finished, Unix seconds.
    """

    run: Run
    targets: tuple[Target, ...]
    records: tuple[dict, ...]
    errors: tuple[str, ...]
    engines: tuple[str, ...]
    failed: bool
    finished: float

    def target_events(self) -> list[dict]:
        events = []
        for target in self.targets:
            for owner in owners_of(target):
                name, image = scope(target, owner)
                counts = tally(
                    item["verdict"]
                    for item in self.records
                    if (item["target"], item["kind"], item["image"])
                    == (name, target.kind, image)
                )
                events.append(
                    {
                        "event": "hlth_runtime.target",
                        "run_id": self.run.id,
                        "target": name,
                        "kind": target.kind,
                        "image": image,
                        "counts": counts,
                        "verdict": worst(counts),
                    }
                )
        return events

    def summary_event(self) -> dict:
        counts = tally(item["verdict"] for item in self.records)
        return {
            "event": "hlth_runtime.summary",
            "run_id": self.run.id,
            "counts": counts,
            "errors": len(self.errors),
            "verdict": "fail" if self.failed else worst(counts),
        }

    def report(self) -> dict:
        summary = self.summary_event()
        return {
            "run_id": self.run.id,
            "timestamp": self.run.timestamp(),
            "host": self.run.host,
            "environment": self.run.environment,
            "verdict": summary["verdict"],
            "counts": summary["counts"],
            "errors": list(self.errors),
            "targets": [
                {
                    key: value
                    for key, value in event.items()
                    if key not in ("event", "run_id")
                }
                for event in self.target_events()
            ],
            "findings": list(self.records),
        }

    def metrics(self) -> str:
        lines = [
            f"# HELP {METRIC}_findings Judged vulnerability findings of the last run.",
            f"# TYPE {METRIC}_findings gauge",
        ]
        series = Counter(
            tuple(item[label] for label in METRIC_LABELS) for item in self.records
        )
        for values, count in sorted(series.items()):
            labels = ",".join(
                f'{label}="{_label_value(value)}"'
                for label, value in zip(METRIC_LABELS, values, strict=True)
            )
            lines.append(f"{METRIC}_findings{{{labels}}} {count}")
        host = f'host="{_label_value(self.run.host)}"'
        lines += [
            f"# HELP {METRIC}_last_run_timestamp_seconds When the last run finished.",
            f"# TYPE {METRIC}_last_run_timestamp_seconds gauge",
            f"{METRIC}_last_run_timestamp_seconds{{{host}}} {int(self.finished)}",
            f"# HELP {METRIC}_last_run_success 1 when the last run did not fail, else 0.",
            f"# TYPE {METRIC}_last_run_success gauge",
            f"{METRIC}_last_run_success{{{host}}} {0 if self.failed else 1}",
            f"# HELP {METRIC}_scanner_errors Engine runs of the last run that did not deliver.",
            f"# TYPE {METRIC}_scanner_errors gauge",
        ]
        errors = Counter(error_engine(line) for line in self.errors)
        for engine in sorted({*self.engines, *errors}):
            lines.append(
                f'{METRIC}_scanner_errors{{{host},scanner="{_label_value(engine)}"}} {errors[engine]}'
            )
        return "\n".join(lines) + "\n"


def _label_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def staged_path(path: Path) -> Path:
    """
    Returns:
        A name beside ``path``, unique to the caller, to write the file under
        before it is renamed onto ``path``.
    """
    return path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")


def write_atomic(path: Path, text: str) -> None:
    """Replace a file through a staged file beside it.

    Args:
        path: the file to replace.
        text: its new content.
    """
    staged = staged_path(path)
    handle = staged.open("x", encoding="utf-8")
    try:
        with handle:
            handle.write(text)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def publish(
    outcome: Outcome, report_dir: Path, log_dir: Path, metrics_file: str | None
) -> list[dict]:
    """Write the outputs of one run.

    Args:
        outcome: the run's results.
        report_dir: where :data:`REPORT` is replaced.
        log_dir: where :data:`FINDINGS_LOG` grows by one line per record.
        metrics_file: the Prometheus textfile; ``None`` or empty writes none.

    Returns:
        The journal events, one per target and the summary last.
    """
    write_atomic(report_dir / REPORT, json.dumps(outcome.report(), indent=2) + "\n")
    if outcome.records:
        with (log_dir / FINDINGS_LOG).open("a", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(item) + "\n" for item in outcome.records))
    if metrics_file:
        write_atomic(Path(metrics_file), outcome.metrics())
    return [*outcome.target_events(), outcome.summary_event()]


def container_targets(containers: Iterable[Container]) -> list[Target]:
    """Group the running containers by image."""
    grouped: dict[str, list[Container]] = {}
    for container in containers:
        grouped.setdefault(container.image, []).append(container)
    targets = []
    for image, members in sorted(grouped.items()):
        members.sort(key=lambda c: c.name)
        targets.append(
            Target(
                key=image.removeprefix("sha256:"),
                kind="container",
                ref=image,
                label=members[0].image_name,
                owners=tuple((member.stack, member.service) for member in members),
                owner_tags=tuple(
                    ((member.stack, member.service), image_tag(member.image_name))
                    for member in members
                ),
            )
        )
    return targets


def host_target(hostname: str) -> Target:
    return Target(
        key="host",
        kind="host",
        ref=HOST_ROOT,
        label=hostname,
        owners=(),
        owner_tags=(),
    )


def _env(pairs: Mapping[str, str]) -> list[str]:
    args = []
    for key, value in sorted(pairs.items()):
        args += ["-e", f"{key}={value}"]
    return args


ENGINE_ENV = {
    "trivy": {},
    "grype": {"GRYPE_DB_CACHE_DIR": CACHE, "GRYPE_CHECK_FOR_APP_UPDATE": "false"},
    "osv": {"OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": CACHE},
    "syft": {"SYFT_CHECK_FOR_APP_UPDATE": "false"},
}
TRIVY_COMMON = (
    "--cache-dir",
    CACHE,
    "--timeout",
    f"{JOB_TIMEOUT_SECONDS}s",
    "--disable-telemetry",
    "--skip-version-check",
    "--quiet",
)


@dataclass(frozen=True)
class Layout:
    """Where one scan run keeps its files.

    Args:
        runtime: the command that starts a container, e.g. ``container run``.
        cpus: :attr:`ScanConfig.cpus`, the CPU cap of every engine container;
            ``None`` runs them without one.
        mem_limit: :attr:`ScanConfig.mem_limit`, the memory cap of every
            engine container; ``None`` runs them without one.
        databases: the database root, one directory per scanner.
        sbom: the directory of the container SBOMs and engine reports by
            image id, which the nodes of a cluster may share.
        work: the per-run scratch directory, which also holds the host SBOM,
            inside the node's own cache directory, which keeps the host's
            engine reports, see :func:`report_cache_path`.
        excludes: absolute host paths the host scan skips.
        exclude_names: directory names or relative paths the host scan skips at
            any depth.
        image_mount: whether Syft reads a container image through a read-only
            image mount instead of exporting it through the Docker socket,
            see :func:`syft_image_mount`.
        sbom_tag: :func:`sbom_fingerprint` of the Syft that builds the
            container SBOMs, part of each one's name so no other Syft build
            reuses it; ``None`` names them by image id alone.
    """

    runtime: tuple[str, ...]
    cpus: float | None
    mem_limit: str | None
    databases: Path
    sbom: Path
    work: Path
    excludes: tuple[str, ...]
    exclude_names: tuple[str, ...]
    image_mount: bool = False
    sbom_tag: str | None = None


def go_memory_limit(mem_limit: str) -> str:
    """
    Args:
        mem_limit: the memory cap of an engine container, a :data:`MEM_LIMIT`.

    Returns:
        The ``GOMEMLIMIT`` of the engine in bytes, :data:`GO_MEMORY_SHARE` of
        the cap. Every engine is a Go program, whose garbage collector does
        not know the cap and lets the heap grow until the kernel kills it.
    """
    size = float(mem_limit[:-1]) * MEM_UNITS[mem_limit[-1].lower()]
    return str(int(size * GO_MEMORY_SHARE))


def run_argv(
    layout: Layout,
    engine: str,
    image: str,
    args: Sequence[str],
    *,
    target: Target | None,
    extra_env: Mapping[str, str],
    scratch: str,
) -> tuple[str, ...]:
    """Build the command that runs one engine container.

    Args:
        layout: where the run keeps its files and its CPU and memory caps;
            a cap that is ``None`` adds no flag, the memory cap also sets
            :func:`go_memory_limit`, and the CPU cap is lowered
            to the CPUs this process may use because the engine rejects a
            cap above the host's CPUs.
        engine: the engine, which picks its database mount and environment.
        image: the engine image.
        args: the engine's arguments.
        target: the target, which picks the host mount, the read-only image
            mount at :data:`IMAGE_ROOT` for an engine of
            :data:`IMAGE_MOUNT_READERS` on a layout with
            :attr:`Layout.image_mount`, or the Docker socket for every other
            run; ``None`` for a run that reads neither. A run with any of
            these mounts runs on :data:`SHARED_KERNEL_RUNTIME`, every other
            run on the daemon's default runtime.
        extra_env: environment on top of the engine's own.
        scratch: :attr:`Step.scratch` of the run, its ``TMPDIR`` under
            :data:`WORK`; with the work directory and a random suffix it also
            names the container, so a container that a killed run left behind
            never takes the name of a later one.
    """
    container = f"{layout.work.name}-{scratch}-{uuid.uuid4().hex[:12]}"
    options = ["--rm", "--name", container]
    if layout.cpus is not None:
        options += ["--cpus", str(min(layout.cpus, len(os.sched_getaffinity(0))))]
    environment = {"TMPDIR": f"{WORK}/{scratch}", **ENGINE_ENV[engine], **extra_env}
    if layout.mem_limit is not None:
        options += ["--memory", layout.mem_limit, "--memory-swap", layout.mem_limit]
        environment["GOMEMLIMIT"] = go_memory_limit(layout.mem_limit)
    mounts = ["-v", f"{layout.sbom}:{SBOM}", "-v", f"{layout.work}:{WORK}"]
    if engine in SCANNERS:
        mounts += ["-v", f"{layout.databases / engine}:{CACHE}"]
    if target is not None:
        options += ["--runtime", SHARED_KERNEL_RUNTIME]
    if target is not None and target.kind == "host":
        mounts += ["-v", f"/:{HOST_ROOT}:ro"]
    if target is not None and target.kind == "container":
        if engine in IMAGE_MOUNT_READERS and layout.image_mount:
            mounts += [
                "--mount",
                f"type=image,source={target.ref},destination={IMAGE_ROOT},readonly",
            ]
        else:
            mounts += ["-v", f"{DOCKER_SOCKET}:{DOCKER_SOCKET}:ro"]
    return (*layout.runtime, *options, *mounts, *_env(environment), image, *args)


def scratch_of(engine: str, subject: str) -> str:
    """Name the scratch directory of one engine run.

    Args:
        engine: the engine.
        subject: :attr:`Target.key`, or what else the run is for.
    """
    return f"tmp-{engine}-{subject}"


GLOB_SPECIAL = re.compile(r"([\\*?\[\]{}])")


def glob_literal(path: str) -> str:
    """
    Args:
        path: a path to hand to Trivy, Syft or Grype as a skip pattern.

    Returns:
        The doublestar pattern that matches exactly ``path``.
    """
    return GLOB_SPECIAL.sub(r"\\\1", path)


def _relative_excludes(layout: Layout) -> list[str]:
    return [
        *(f"./{glob_literal(path.strip('/'))}" for path in layout.excludes),
        *(f"./**/{glob_literal(name)}" for name in layout.exclude_names),
    ]


def _trivy_excludes(layout: Layout) -> list[str]:
    return [
        *(glob_literal(f"{HOST_ROOT}{path}") for path in layout.excludes),
        *(f"{HOST_ROOT}/**/{glob_literal(name)}" for name in layout.exclude_names),
    ]


def db_steps(engine: str, layout: Layout, image: str) -> list[Step]:
    """Download or refresh one engine's database."""
    scratch = scratch_of(engine, "db")
    if engine == "trivy":
        return [
            Step(
                f"trivy {name}",
                run_argv(
                    layout,
                    engine,
                    image,
                    ["image", flag, *TRIVY_COMMON],
                    target=None,
                    extra_env={},
                    scratch=scratch,
                ),
                SUCCESS,
                scratch,
                False,
            )
            for name, flag in (
                ("database", "--download-db-only"),
                ("java database", "--download-java-db-only"),
            )
        ]
    if engine == "grype":
        return [
            Step(
                "grype database",
                run_argv(
                    layout,
                    engine,
                    image,
                    ["db", "update"],
                    target=None,
                    extra_env={},
                    scratch=scratch,
                ),
                SUCCESS,
                scratch,
                False,
            )
        ]
    return []


SBOM_FORMATS = ("syft", "cdx")
SBOM_OUTPUTS = ("syft-json", "cyclonedx-json")


def sbom_dirs(layout: Layout, target: Target) -> tuple[Path, str]:
    """
    Returns:
        ``(host directory, engine directory)`` of the target's SBOM: the
        node's own work directory for the host, :attr:`Layout.sbom` for a
        container image.
    """
    if target.kind == "host":
        return layout.work, WORK
    return layout.sbom, SBOM


def sbom_paths(layout: Layout, target: Target) -> tuple[Path, Path]:
    directory, _ = sbom_dirs(layout, target)
    stem = target.key
    if target.kind == "container" and layout.sbom_tag is not None:
        stem = f"{target.key}.{layout.sbom_tag}"
    syft, cyclonedx = (directory / f"{stem}.{kind}.json" for kind in SBOM_FORMATS)
    return syft, cyclonedx


def sbom_fingerprint(layout: Layout, image_id: str | None) -> str | None:
    """
    Args:
        layout: where the run keeps its files, how Syft reads images among them.
        image_id: the :func:`engine_identity` of the Syft image.

    Returns:
        A digest of the Syft image id and of how it reads a container image,
        ``None`` when the image id is missing.
    """
    if image_id is None:
        return None
    mode = [image_id, layout.image_mount, IMAGE_CATALOGERS]
    return hashlib.sha256(json.dumps(mode).encode()).hexdigest()[:16]


def sbom_layout(layout: Layout, image: str, runner: Runner) -> Layout:
    """
    Args:
        layout: where the run keeps its files.
        image: the Syft image reference.
        runner: runs one command.

    Returns:
        ``layout`` with the container SBOMs named by :func:`sbom_fingerprint`;
        when the Syft image does not resolve, with the run's own work
        directory as SBOM directory, so no SBOM of an unknown Syft is shared.
    """
    tag = sbom_fingerprint(layout, engine_identity(layout, image, runner))
    if tag is None:
        return replace(layout, sbom=layout.work)
    return replace(layout, sbom_tag=tag)


def layer_key(layers: Sequence[str]) -> str:
    """
    Returns:
        The SHA-256 of an image's ordered layer digests, the name its SBOM
        carries in the SBOM seed.
    """
    return hashlib.sha256(json.dumps(list(layers)).encode()).hexdigest()


def image_layers(layout: Layout, image: str, runner: Runner) -> list[str] | None:
    """
    Returns:
        The ordered layer digests of a local image, ``None`` when they cannot
        be read.
    """
    try:
        result = runner(
            (
                layout.runtime[0],
                "image",
                "inspect",
                "--format",
                "{{json .RootFS.Layers}}",
                image,
            )
        )
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        return None
    try:
        layers = json.loads(result.stdout)
    except ValueError:
        return None
    return layers if isinstance(layers, list) and layers else None


def seed_sbom(layout: Layout, target: Target, runner: Runner) -> str | None:
    """Take the SBOM of a container target from the SBOM seed.

    The seed directory beside the databases holds SBOMs built elsewhere, each
    named by the :func:`layer_key` of its image. One is taken only when the
    layers it records are the local image's own.

    Returns:
        The layer key when both SBOM files of *target* now come from the
        seed, ``None`` otherwise.
    """
    seed = layout.databases / SBOM_SEED
    if target.kind != "container" or not seed.is_dir():
        return None
    layers = image_layers(layout, target.ref, runner)
    if layers is None:
        return None
    key = layer_key(layers)
    try:
        syft_text = (seed / f"{key}.syft.json").read_text(encoding="utf-8")
        cyclonedx_text = (seed / f"{key}.cdx.json").read_text(encoding="utf-8")
        recorded = [
            layer["digest"]
            for layer in json.loads(syft_text)["source"]["metadata"]["layers"]
        ]
        json.loads(cyclonedx_text)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if recorded != layers:
        return None
    syft_json, cyclonedx = sbom_paths(layout, target)
    write_atomic(cyclonedx, cyclonedx_text)
    write_atomic(syft_json, syft_text)
    return key


def sbom_step(layout: Layout, image: str, target: Target) -> Step:
    """Build one target's SBOM in Syft and CycloneDX JSON.

    Args:
        layout: where the run keeps its files; with
            :attr:`Layout.image_mount` a container target's image is read
            through the read-only image mount of :func:`run_argv` with
            :data:`IMAGE_CATALOGERS`, the catalogers Syft picks for an image
            source, and every path reported relative to the image root,
            without it Syft exports the image through the Docker socket. A
            container target's SBOM is written under a staged name and
            published by :attr:`Step.publish`.
        image: the Syft image.
        target: the target.
    """
    if target.kind == "host":
        source = [f"dir:{HOST_ROOT}", "--override-default-catalogers", "image"]
        for path in _relative_excludes(layout):
            source += ["--exclude", path]
    elif layout.image_mount:
        source = [
            f"dir:{IMAGE_ROOT}",
            "--base-path",
            IMAGE_ROOT,
            "--override-default-catalogers",
            IMAGE_CATALOGERS,
        ]
    else:
        source = [f"docker:{target.ref}"]
    finals = sbom_paths(layout, target)
    shared = target.kind == "container"
    written = tuple(staged_path(final) for final in finals) if shared else finals
    _, mount = sbom_dirs(layout, target)
    args = ["scan", *source]
    for output, path in zip(SBOM_OUTPUTS, written, strict=True):
        args += ["-o", f"{output}={mount}/{path.name}"]
    scratch = scratch_of("syft", target.key)
    return Step(
        f"syft {target.kind} {target.label}",
        run_argv(
            layout,
            "syft",
            image,
            [*args, "-q"],
            target=target,
            extra_env={},
            scratch=scratch,
        ),
        SUCCESS,
        scratch,
        shared,
        tuple(zip(written, finals, strict=True)) if shared else (),
    )


def sbom_os(cyclonedx: Mapping) -> tuple[str, str] | None:
    """
    Returns:
        ``(name, major version)`` of a CycloneDX SBOM's ``operating-system``
        component, ``None`` when it names none.
    """
    for component in cyclonedx.get("components") or []:
        if component.get("type") == "operating-system":
            version = str(component.get("version") or "")
            return str(component.get("name") or ""), version.partition(".")[0]
    return None


def trivy_os_args(
    layout: Layout,
    target: Target,
    scanners: Sequence[str],
    config: ScanConfig,
    today: dt.date,
) -> list[str]:
    """
    Args:
        layout: where the run keeps its files, the target's SBOM among them.
        target: the target.
        scanners: the scanners that run.
        config: the scan configuration.
        today: the day an entry's ``until`` must not lie before.

    Returns:
        ``["--pkg-types", "library"]`` when Grype runs and the target's SBOM
        names an OS release of :attr:`ScanConfig.trivy_unmatched_os` whose
        ``until`` has not passed, else ``[]``.
    """
    if "grype" not in scanners:
        return []
    try:
        cyclonedx = _read_json(sbom_paths(layout, target)[1])
    except UNREADABLE_JSON:
        return []
    release = sbom_os(cyclonedx)
    for entry in config.trivy_unmatched_os:
        if (entry.name, entry.version) == release and today <= entry.until:
            print(
                f"ℹ️ trivy {target.label}: OS packages of {entry.name} "
                f"{entry.version} left to grype until {entry.until}"
            )
            return ["--pkg-types", "library"]
    return []


def trivy_step(
    layout: Layout,
    image: str,
    target: Target,
    config: ScanConfig,
    os_args: Sequence[str],
) -> Step:
    return trivy_args_step(
        layout, image, target, trivy_args(layout, target, config, os_args)
    )


def trivy_args(
    layout: Layout, target: Target, config: ScanConfig, os_args: Sequence[str]
) -> list[str]:
    args = [
        "rootfs" if target.kind == "host" else "image",
        *TRIVY_COMMON,
        "--skip-db-update",
        "--skip-java-db-update",
        "--scanners",
        "vuln",
        *os_args,
        "--format",
        "json",
        "--output",
        f"{WORK}/{target.key}.trivy.json",
    ]
    if not config.db_update:
        args += ["--cache-backend", "memory"]
    if target.kind == "host":
        for pattern in _trivy_excludes(layout):
            quoted = pattern.replace('"', '""')
            args += ["--skip-dirs", f'"{quoted}"']
        args.append(HOST_ROOT)
    else:
        args += ["--image-src", "docker", target.ref]
    return args


def trivy_args_step(
    layout: Layout, image: str, target: Target, args: Sequence[str]
) -> Step:
    scratch = scratch_of("trivy", target.key)
    return Step(
        f"trivy {target.kind} {target.label}",
        run_argv(
            layout, "trivy", image, args, target=target, extra_env={}, scratch=scratch
        ),
        SUCCESS,
        scratch,
        target.kind == "container",
    )


def engine_identity(layout: Layout, image: str, runner: Runner) -> str | None:
    """
    Args:
        layout: where the run keeps its files, its runtime among them.
        image: the engine image reference, a mutable tag.
        runner: runs one command.

    Returns:
        The :func:`layer_key` of the layers the reference resolves to,
        ``None`` when it does not resolve. Not the image id: a runtime on the
        containerd image store reports the digest of the multi-platform index
        as the id, one on a graph driver the digest of the platform config,
        so only the layers name the same engine on both.
    """
    layers = image_layers(layout, image, runner)
    return None if layers is None else layer_key(layers)


def verdict_inputs(config: ScanConfig, suppressions: Suppressions) -> str:
    """
    Returns:
        The inputs that turn findings into a verdict, the severity actions,
        ``fixed_only`` and the suppressions, as one canonical JSON text.
    """
    return json.dumps(
        [dict(config.severity), config.fixed_only, asdict(suppressions)],
        sort_keys=True,
        default=str,
    )


def database_version(databases: Path, engine: str) -> list[str] | None:
    """
    Args:
        databases: the database root, one directory per engine.
        engine: the engine.

    Returns:
        Path, size and modification time of every file of the engine's
        database, which every refresh changes; ``None`` when a marker holds
        no file or a file cannot be read.
    """
    stamps = []
    try:
        for marker in DB_MARKERS[engine]:
            root = databases / engine / marker
            files = (
                sorted(path for path in root.rglob("*") if path.is_file())
                if root.is_dir()
                else [root]
            )
            if not files or not files[0].is_file():
                return None
            for path in files:
                stat = path.stat()
                stamps.append(
                    f"{path.relative_to(databases)}:{stat.st_size}:{stat.st_mtime_ns}"
                )
    except OSError:
        return None
    return stamps


def grype_database_current(databases: Path) -> bool:
    """
    Args:
        databases: the database root, one directory per engine.

    Returns:
        Whether Grype's database records a build time within
        :data:`GRYPE_MAX_BUILT_AGE`, the age past which Grype refuses to
        scan; ``False`` when the build time cannot be read.
    """
    path = databases / "grype" / DB_MARKERS["grype"][0]
    try:
        with contextlib.closing(
            sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
        ) as db:
            row = db.execute("SELECT build_timestamp FROM db_metadata").fetchone()
        age = dt.datetime.now(tz=dt.UTC) - dt.datetime.fromisoformat(row[0])
    except (sqlite3.Error, TypeError, ValueError):
        return False
    return age <= GRYPE_MAX_BUILT_AGE


def osv_downloads(databases: Path, config: ScanConfig) -> bool:
    """
    Args:
        databases: the database root, one directory per engine.
        config: the scan configuration.

    Returns:
        Whether OSV downloads its database inside the scan: with
        ``db_update``, unless the newest file of its database is younger
        than :attr:`ScanConfig.osv_db_max_age`.
    """
    if not config.db_update:
        return False
    root = databases / "osv" / OSV_DB_LAYOUT
    files = root.rglob("*") if root.is_dir() else ()
    mtimes = [path.stat().st_mtime for path in files if path.is_file()]
    if not mtimes:
        return True
    newest = dt.datetime.fromtimestamp(max(mtimes), tz=dt.UTC)
    return dt.datetime.now(tz=dt.UTC) - newest >= config.osv_db_max_age


def database_stamp(
    databases: Path, engine: str, config: ScanConfig
) -> list[str] | None:
    """
    Args:
        databases: the database root, one directory per engine.
        engine: the engine.
        config: the scan configuration.

    Returns:
        The :func:`database_version` a reused report must match; ``None``
        when no report may be reused: OSV refreshes its database inside the
        scan (see :func:`osv_downloads`), or Grype's database is past the
        age its own check refuses.
    """
    if engine == "osv" and osv_downloads(databases, config):
        return None
    if engine == "grype" and not grype_database_current(databases):
        return None
    return database_version(databases, engine)


def identity_digest(identity: bytes | None) -> str | None:
    """
    Args:
        identity: what an engine matches in an SBOM, see :func:`syft_identity`
            and :func:`osv_identity`.

    Returns:
        The SHA-256 of *identity*, ``None`` when the SBOM could not be read.
    """
    return None if identity is None else hashlib.sha256(identity).hexdigest()


@dataclass(frozen=True)
class Reuse:
    """
    Args:
        engine_ids: ``{engine: identity}``, see :func:`engine_identity`;
            ``None`` for an image that did not resolve.
        databases: ``{engine: database_version}``; ``None`` for a database
            that is missing or that the engine refreshes inside its scan run.
        verdict: :func:`verdict_inputs`.
    """

    engine_ids: Mapping[str, str | None]
    databases: Mapping[str, list[str] | None]
    verdict: str

    def fingerprint(
        self, engine: str, subject: Sequence[str | None] | None, args: Sequence[str]
    ) -> str | None:
        """
        Args:
            engine: the engine whose image and database make the report.
            subject: what the report reads, the target's image id and the
                :func:`identity_digest` of the SBOM it reads; ``None`` for a
                target without a fixed identity, the host root.
            args: the engine arguments.

        Returns:
            A digest of every input, ``None`` when one of them is unknown.
        """
        image_id = self.engine_ids.get(engine)
        database = self.databases.get(engine)
        if image_id is None or database is None or subject is None or None in subject:
            return None
        inputs = [engine, image_id, database, list(subject), list(args), self.verdict]
        return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()


REUSABLE_REPORTS = {
    "trivy": "trivy",
    "grype": "grype",
    "runtime.grype": RUNTIME_ENGINE,
    "osv": "osv",
}


def report_cache_path(layout: Layout, target: Target, name: str) -> Path:
    """
    Args:
        name: one of :data:`REUSABLE_REPORTS`.

    Returns:
        Where the report is kept between runs: a container image's beside its
        SBOM in :attr:`Layout.sbom`, which the nodes of a cluster may share and
        :func:`prune_sboms` prunes; the host's in the node's own cache
        directory, the parent of :attr:`Layout.work`, which no other node
        reads and each run overwrites.
    """
    directory = layout.work.parent if target.kind == "host" else layout.sbom
    return directory / f"{target.key}.{name}.json"


def cached_report(path: Path, fingerprint: str | None) -> dict | None:
    """
    Returns:
        The report stored at ``path`` under ``fingerprint``, marked used under
        the shared :func:`cache_lock`, ``None`` when there is none.
    """
    if fingerprint is None or not path.is_file():
        return None
    with cache_lock(path.parent, fcntl.LOCK_SH):
        try:
            cached = _read_json(path)
        except UNREADABLE_JSON:
            return None
        if cached.get("fingerprint") != fingerprint or not mark_used([path]):
            return None
    return cached.get("report")


def syft_identity(document: Mapping) -> bytes:
    """
    Returns:
        What Grype matches in a Syft JSON document, its artifacts and its
        distro, without the descriptor and source data of one Syft run.
    """
    artifacts = sorted(
        json.dumps(artifact, sort_keys=True)
        for artifact in document.get("artifacts") or []
    )
    return json.dumps([artifacts, document.get("distro")], sort_keys=True).encode()


def osv_identity(document: Mapping) -> bytes:
    """
    Returns:
        What OSV-Scanner matches in a CycloneDX document, the type, name,
        version and purl of every component, without the serial number,
        timestamps and references of one Syft run.
    """
    components = sorted(
        [str(component.get(key) or "") for key in ("type", "name", "version", "purl")]
        for component in document.get("components") or []
    )
    return json.dumps(components).encode()


def sbom_report_fingerprint(
    layout: Layout,
    engine: str,
    image_id: str | None,
    args: Sequence[str],
    identity: bytes | None,
) -> str | None:
    """
    Args:
        layout: where the run keeps its files, the databases among them.
        engine: the engine that reads the SBOM.
        image_id: the :func:`engine_identity` of the engine image.
        args: the engine arguments that do not name a file of this run.
        identity: what the engine matches in the SBOM, see
            :func:`syft_identity` and :func:`osv_identity`; ``None`` when the
            SBOM could not be read.

    Returns:
        A digest of the engine identity, its arguments, its
        :func:`database_version` and *identity*, ``None`` when one of them
        is missing. The SBOM seed stores its reports under this digest, which
        names no target and no file of one run.
    """
    stamps = database_version(layout.databases, engine)
    if image_id is None or stamps is None or identity is None:
        return None
    digest = hashlib.sha256(json.dumps([image_id, list(args), stamps]).encode())
    digest.update(identity)
    return digest.hexdigest()


def read_syft_identity(path: Path) -> bytes | None:
    """Return the :func:`syft_identity` of a Syft JSON file, ``None`` when unreadable."""
    try:
        return syft_identity(_read_json(path))
    except (OSError, ValueError, AttributeError):
        return None


def seed_report_file(layer: str, name: str) -> str:
    """Return the file name of the seeded *name* report of the :func:`layer_key` *layer*."""
    return f"{layer}.{name}.json"


def seed_report_path(layout: Layout, layer: str, name: str) -> Path:
    return layout.databases / SBOM_SEED / seed_report_file(layer, name)


def _report_with(path: Path, fingerprint: str | None) -> dict | None:
    if fingerprint is None or not path.is_file():
        return None
    try:
        cached = _read_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(cached, dict) or cached.get("fingerprint") != fingerprint:
        return None
    return cached.get("report")


Store = tuple[Target, str, str | None]
Planned = list[tuple[list[Step], list[Store]]]


@dataclass(frozen=True)
class Planner:
    """
    Args:
        layout: where the run keeps its files, with the SBOMs read through
            :func:`build_sboms`.
        store: the run's own layout, whose :func:`report_cache_path` keeps
            the reports between runs, also while ``layout`` keeps the SBOMs
            of an unresolved Syft in the work directory.
        config: the scan configuration.
        images: ``{engine: image reference}``.
        reuse: what a stored report must match to be reused.
        seeded: the :func:`layer_key` of every target whose SBOM came from
            the SBOM seed, by target key.
        reused: ``{report name: count}`` of the reports :meth:`restore`
            reused.
        taken: ``{report name: count}`` of the reports :meth:`restore` took
            from the SBOM seed.
    """

    layout: Layout
    store: Layout
    config: ScanConfig
    images: Mapping[str, str]
    reuse: Reuse
    seeded: Mapping[str, str]
    reused: Counter[str]
    taken: Counter[str]

    def seed_fingerprint(
        self,
        target: Target,
        engine: str,
        args: Sequence[str],
        identity: bytes | None,
    ) -> str | None:
        """
        Args:
            engine: the engine that reads the SBOM.
            args: the engine arguments without the files of one run, see
                :func:`match_args`.
            identity: what the engine matches in the SBOM.

        Returns:
            The :func:`sbom_report_fingerprint` a seeded report of the target
            must carry, ``None`` for a target not taken from the seed.
        """
        if target.key not in self.seeded:
            return None
        return sbom_report_fingerprint(
            self.store, engine, self.reuse.engine_ids.get(engine), args, identity
        )

    def _seeded_report(
        self,
        target: Target,
        name: str,
        fingerprint: str | None,
        seed_fingerprint: str | None,
    ) -> dict | None:
        if fingerprint is None or seed_fingerprint is None:
            return None
        path = seed_report_path(self.store, self.seeded[target.key], name)
        report = _report_with(path, seed_fingerprint)
        if report is not None:
            store_report(self.store, target, name, fingerprint, report)
            self.taken[name] += 1
        return report

    def restore(
        self,
        target: Target,
        name: str,
        subject: Sequence[str | None] | None,
        args: Sequence[str],
        seed_fingerprint: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Args:
            name: the report, one of :data:`REUSABLE_REPORTS`.
            subject: see :meth:`Reuse.fingerprint`.
            args: the engine arguments.
            seed_fingerprint: :meth:`seed_fingerprint`; a seeded report is
                taken only where a stored report could be reused, so an
                unresolved engine, an unreadable or expired database and an
                OSV run that refreshes its database take none.

        Returns:
            ``(reused, fingerprint)``: whether the stored report of an earlier
            run or the seeded one now sits in the work directory, and the
            fingerprint to store a fresh report under, ``None`` when it is not
            stored.
        """
        fingerprint = self.reuse.fingerprint(REUSABLE_REPORTS[name], subject, args)
        report = cached_report(report_cache_path(self.store, target, name), fingerprint)
        if report is not None:
            self.reused[name] += 1
        else:
            report = self._seeded_report(target, name, fingerprint, seed_fingerprint)
        if report is None:
            return False, fingerprint
        (self.layout.work / f"{target.key}.{name}.json").write_text(
            json.dumps(report), encoding="utf-8"
        )
        return True, fingerprint


def image_subject(target: Target) -> list[str] | None:
    """
    Returns:
        The :meth:`Reuse.fingerprint` subject of a scan that reads the
        target itself: its image id, ``None`` for the host.
    """
    return [target.ref] if target.kind == "container" else None


def store_report(
    layout: Layout, target: Target, name: str, fingerprint: str, report: Mapping
) -> None:
    write_atomic(
        report_cache_path(layout, target, name),
        json.dumps({"fingerprint": fingerprint, "report": report}),
    )


def grype_args(layout: Layout, target: Target, config: ScanConfig) -> list[str]:
    if config.reads_sbom("grype"):
        name = sbom_paths(layout, target)[0].name
        source = [f"sbom:{sbom_dirs(layout, target)[1]}/{name}"]
    elif target.kind == "host":
        source = [f"dir:{HOST_ROOT}"]
        for path in _relative_excludes(layout):
            source += ["--exclude", path]
    else:
        source = [f"docker:{target.ref}"]
    return [*source, "-o", "json", "--file", f"{WORK}/{target.key}.grype.json", "-q"]


def grype_step(layout: Layout, image: str, target: Target, config: ScanConfig) -> Step:
    args = grype_args(layout, target, config)
    scratch = scratch_of("grype", target.key)
    return Step(
        f"grype {target.kind} {target.label}",
        run_argv(
            layout,
            "grype",
            image,
            args,
            target=None if config.reads_sbom("grype") else target,
            extra_env={"GRYPE_DB_AUTO_UPDATE": "false"},
            scratch=scratch,
        ),
        SUCCESS,
        scratch,
        target.kind == "container" and not config.reads_sbom("grype"),
    )


def osv_args(download: bool, output: str) -> list[str]:
    """
    Args:
        download: download the database inside the scan, see
            :func:`osv_downloads`.
        output: the report path inside the engine container.
    """
    args = ["--offline-vulnerabilities", "--format", "json", "--output-file", output]
    if download:
        args.append(OSV_DOWNLOAD)
    return args


def osv_sbom_step(
    layout: Layout, image: str, targets: Sequence[Target], download: bool
) -> Step:
    """Scan every target's rewritten CycloneDX in one OSV run.

    The run takes the image slot: OSV-Scanner loads the offline database of
    every ecosystem the SBOMs name into memory, and the scans that share the
    slot share the host's memory too.

    Args:
        download: see :func:`osv_args`.
    """
    args = ["scan", "source", *osv_args(download, f"{WORK}/osv.json")]
    for target in targets:
        args += ["-L", f"{WORK}/{target.key}.osv.cdx.json"]
    scratch = scratch_of("osv", "sbom")
    return Step(
        "osv sbom",
        run_argv(
            layout, "osv", image, args, target=None, extra_env={}, scratch=scratch
        ),
        OSV_ACCEPTED_EXIT_CODES,
        scratch,
        True,
    )


def osv_image_steps(
    layout: Layout, image: str, target: Target, download: bool
) -> list[Step]:
    """Export one image and scan the archive; OSV reads no docker socket.

    Args:
        download: see :func:`osv_args`.
    """
    scratch = scratch_of("osv", target.key)
    return [
        Step(
            f"osv export {target.label}",
            (
                layout.runtime[0],
                "save",
                "--output",
                str(layout.work / scratch / "image.tar"),
                target.ref,
            ),
            SUCCESS,
            scratch,
            True,
        ),
        Step(
            f"osv container {target.label}",
            run_argv(
                layout,
                "osv",
                image,
                [
                    "scan",
                    "image",
                    "--archive",
                    f"{WORK}/{scratch}/image.tar",
                    *osv_args(download, f"{WORK}/{target.key}.osv.json"),
                ],
                target=None,
                extra_env={},
                scratch=scratch,
            ),
            OSV_ACCEPTED_EXIT_CODES,
            scratch,
            False,
        ),
    ]


Runner = Callable[[Sequence[str]], subprocess.CompletedProcess]


@dataclass(frozen=True)
class Engines:
    """
    Args:
        images: ``{engine: image reference}``.
        runner: runs one command.
    """

    images: Mapping[str, str]
    runner: Runner


def default_runner(argv: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        check=False,
        timeout=JOB_TIMEOUT_SECONDS,
    )


def _tail(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return " | ".join(lines[-3:])


def _remove(step: Step, runner: Runner) -> None:
    """Remove the container of a run whose client is gone.

    A killed ``run`` client leaves its container running, so this happens
    before the run's image slot and scratch are given up.
    """
    if step.container is not None:
        runner((step.argv[0], "rm", "--force", step.container))


def _run_step(step: Step, runner: Runner) -> list[str]:
    started = time.monotonic()
    try:
        result = runner(step.argv)
    except subprocess.TimeoutExpired as exc:
        _remove(step, runner)
        return [f"{step.label}: no result within {exc.timeout}s"]
    except BaseException:
        _remove(step, runner)
        raise
    finally:
        print(f"⏱️ {step.label}: {time.monotonic() - started:.1f}s", flush=True)
    missing = OSV_MISSING_DB.findall(f"{result.stdout}\n{result.stderr}")
    if missing:
        return [f"{step.label}: {OSV_NO_DATABASE} {', '.join(sorted(set(missing)))}"]
    if result.returncode not in step.accept:
        output = _tail(result.stderr) or _tail(result.stdout)
        return [f"{step.label}: exited {result.returncode}: {output}"]
    for staged, final in step.publish:
        if staged.exists():
            staged.replace(final)
    return []


def _run_steps(steps: Sequence[Step], runner: Runner) -> list[str]:
    for step in steps:
        try:
            errors = _run_step(step, runner)
        finally:
            for staged, _final in step.publish:
                staged.unlink(missing_ok=True)
        if errors:
            return errors
    return []


def _published(steps: Sequence[Step]) -> bool:
    """
    Returns:
        Whether every step publishes and another scan already published all of
        it, see :attr:`Step.publish`.
    """
    return all(step.publish for step in steps) and reusable(
        [final for step in steps for _staged, final in step.publish]
    )


class SlotError(RuntimeError):
    """The image slot could not be taken."""


class ImageSlot:
    """Let one engine run at a time read a local image on the host.

    Syft reads the image through a read-only image mount where the daemon
    supports one (see :func:`image_export_reason`) and then writes no copy of
    it. Every other engine run that reads a local image exports it, which
    costs up to three times the image on disk: the daemon stages it, the
    engine saves it, and an engine that unpacks it copies every layer. The
    OSV-Scanner SBOM run takes the slot too, see :func:`osv_sbom_step`. Every
    scan on a host reads one database directory: the swarm lab nodes and the
    local stacks of every worktree bind-mount the same host directory there
    (``INFINITO_VULNERABILITY_DB_HOST_PATH``), while a production node keeps
    its own. A lock on that directory thus also holds back the image reads of
    the other nodes and worktree stacks whose scratch shares the disk.

    Args:
        anchor: the database directory.
    """

    def __init__(self, anchor: Path) -> None:
        self._anchor = anchor
        self._threads = threading.Lock()
        self._held = -1

    def __enter__(self) -> None:
        self._threads.acquire()
        try:
            self._anchor.mkdir(parents=True, exist_ok=True)
            self._held = os.open(self._anchor, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(self._held, fcntl.LOCK_EX)
        except OSError as exc:
            self._release()
            raise SlotError(f"no image slot on {self._anchor}: {exc}") from exc
        except BaseException:
            self._release()
            raise

    def __exit__(self, *_exc: object) -> None:
        self._release()

    def _release(self) -> None:
        if self._held >= 0:
            os.close(self._held)
            self._held = -1
        self._threads.release()


def run_lane(
    lane: Sequence[Step],
    runner: Runner,
    work: Path,
    images: contextlib.AbstractContextManager,
) -> list[str]:
    """Run steps in order and stop at the first failing one.

    Args:
        lane: the steps.
        runner: runs one command.
        work: the run's work directory, which holds every
            :attr:`Step.scratch`.
        images: held by a group of steps sharing a scratch directory while
            one of them has :attr:`Step.reads_image`, from its creation to the removal
            of it and of a container left behind; a :class:`SlotError` taking
            it fails the lane with one line instead of the whole scan. A group
            whose files another scan published while it waited for its turn
            does not run, see :func:`_published`.

    Returns:
        Error lines, empty when every step succeeded.
    """
    for scratch, group in itertools.groupby(lane, key=lambda step: step.scratch):
        steps = list(group)
        gate = (
            images
            if any(step.reads_image for step in steps)
            else contextlib.nullcontext()
        )
        try:
            with gate:
                if _published(steps):
                    print(f"ℹ️ {steps[0].label}: another scan built it meanwhile")
                    continue
                directory = work / scratch
                directory.mkdir(parents=True, exist_ok=True)
                try:
                    errors = _run_steps(steps, runner)
                finally:
                    shutil.rmtree(directory, ignore_errors=True)
        except SlotError as exc:
            errors = [f"{steps[0].label}: {exc}"]
        if errors:
            return errors
    return []


def run_lanes(
    lanes: Sequence[Sequence[Step]], runner: Runner, workers: int, layout: Layout
) -> list[list[str]]:
    """Run lanes in parallel, at most *workers* at a time.

    Steps with :attr:`Step.reads_image` take turns across every scan sharing
    :attr:`Layout.databases`, whatever *workers* is (see :class:`ImageSlot`).

    Returns:
        The error lines of each lane, in lane order.
    """
    if not lanes:
        return []
    images = ImageSlot(layout.databases)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(
            pool.map(lambda lane: run_lane(lane, runner, layout.work, images), lanes)
        )


def _flat(errors: Iterable[Sequence[str]]) -> list[str]:
    return [line for lines in errors for line in lines]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


UNREADABLE_JSON = (OSError, ValueError, RecursionError)


def _readable_json(path: Path) -> bool:
    """
    Returns:
        whether ``path`` holds a whole JSON document
    """
    try:
        _read_json(path)
    except UNREADABLE_JSON:
        return False
    return True


CACHE_LOCK = ".lock"


@contextlib.contextmanager
def cache_lock(directory: Path, operation: int) -> Iterator[None]:
    """Hold :data:`CACHE_LOCK` of a cache directory every node may share.

    Args:
        directory: the cache directory.
        operation: ``fcntl.LOCK_SH`` to reuse a cached file, ``fcntl.LOCK_EX``
            to prune, so no prune takes a file between a reuse's check and
            its :func:`mark_used`.
    """
    handle = os.open(directory / CACHE_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(handle, operation)
        yield
    finally:
        os.close(handle)


def mark_used(paths: Iterable[Path]) -> bool:
    """Set the modification time of cached files to now, see :func:`prune_sboms`.

    Returns:
        Whether every file was marked.
    """
    try:
        for path in paths:
            os.utime(path)
    except OSError:
        return False
    return True


def reusable(paths: Sequence[Path]) -> bool:
    """
    Returns:
        Whether every path holds a whole JSON document, each then marked used.
    """
    with cache_lock(paths[0].parent, fcntl.LOCK_SH):
        return all(_readable_json(path) for path in paths) and mark_used(paths)


def missing_databases(engine: str, databases: Path) -> list[str]:
    """Name every file of a provided database that is not there."""
    return [
        f"{engine}: provided database {databases / engine / marker} is missing"
        for marker in DB_MARKERS[engine]
        if not (databases / engine / marker).exists()
    ]


def prepare_databases(
    config: ScanConfig, images: Mapping[str, str], layout: Layout, runner: Runner
) -> dict[str, list[str]]:
    """Refresh or check each database the scan needs.

    Returns:
        ``{engine: error lines}``; an engine with errors does not scan.
    """
    needed = config.databases()
    if not config.db_update:
        return {
            engine: missing_databases(engine, layout.databases) for engine in needed
        }
    for engine in needed:
        (layout.databases / engine).mkdir(parents=True, exist_ok=True)
    results: dict[str, list[str]] = {}
    pending = list(needed)
    for attempt in range(DB_ATTEMPTS):
        if attempt:
            pause(DB_RETRY_SECONDS)
        lanes = [db_steps(engine, layout, images[engine]) for engine in pending]
        results.update(
            zip(
                pending,
                run_lanes(lanes, runner, config.workers, layout),
                strict=True,
            )
        )
        pending = [engine for engine in pending if results[engine]]
        if not pending:
            break
    return {engine: results[engine] for engine in needed}


def pause(seconds: float) -> None:
    time.sleep(seconds)


def match_args(args: Sequence[str]) -> list[str]:
    """Return a Grype argument list without the files of one run.

    The SBOM source and the ``--file`` output are named after the target's
    image id, which differs between the node that pushed a multi-platform
    image and the nodes that pulled its single-platform copy.
    """
    kept: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg == "--file":
            skip = True
        elif not arg.startswith("sbom:"):
            kept.append(arg)
    return kept


def runtime_args(target: Target) -> list[str]:
    return [
        f"sbom:{WORK}/{target.key}.runtime.syft.json",
        "-o",
        "json",
        "--file",
        f"{WORK}/{target.key}.runtime.grype.json",
        "-q",
    ]


def runtime_step(layout: Layout, image: str, target: Target) -> Step:
    """Scan the binary-classified packages of one SBOM with Grype."""
    args = runtime_args(target)
    scratch = scratch_of(RUNTIME_ENGINE, f"runtime-{target.key}")
    return Step(
        f"grype runtime {target.kind} {target.label}",
        run_argv(
            layout,
            RUNTIME_ENGINE,
            image,
            args,
            target=None,
            extra_env={"GRYPE_DB_AUTO_UPDATE": "false"},
            scratch=scratch,
        ),
        SUCCESS,
        scratch,
        False,
    )


def unbuilt(targets: Sequence[Target], layout: Layout) -> list[Target]:
    """Args:
        targets: the targets of the run.
        layout: the layout the SBOMs are read through.

    Returns:
        Every host target and every container target without a reusable SBOM.
    """
    return [
        target
        for target in targets
        if target.kind == "host" or not reusable(sbom_paths(layout, target))
    ]


def seed_sboms(
    targets: Sequence[Target], layout: Layout, runner: Runner
) -> dict[str, str]:
    """Args:
        targets: the targets still without an SBOM, each looked up in the
            SBOM seed by :func:`seed_sbom`.
        layout: where the run keeps its files.
        runner: runs one command.

    Returns:
        The :func:`layer_key` of every seeded target by target key.
    """
    seeded: dict[str, str] = {}
    for target in targets:
        layer = seed_sbom(layout, target, runner)
        if layer is not None:
            seeded[target.key] = layer
    if seeded:
        print(f"ℹ️ syft: {len(seeded)} SBOM(s) taken from the SBOM seed")
    return seeded


def usable_engines(
    config: ScanConfig, engines: Engines, layout: Layout
) -> tuple[list[str], bool, list[str]]:
    """
    Returns:
        ``(scanners, runtime, errors)``: the scanners whose database is
        usable, whether the runtime pass runs, and the error lines of the
        databases that are not.
    """
    databases = prepare_databases(config, engines.images, layout, engines.runner)
    usable = {engine for engine, lines in databases.items() if not lines}
    scanners = [engine for engine in config.scanners() if engine in usable]
    runtime = config.runtime_pass() and RUNTIME_ENGINE in usable
    return scanners, runtime, _flat(databases.values())


def reused_engines(scanners: Sequence[str], runtime: bool) -> list[str]:
    """
    Returns:
        The engines that scan, in :data:`SCANNERS` order.
    """
    return [
        engine
        for engine in SCANNERS
        if engine in scanners or (runtime and engine == RUNTIME_ENGINE)
    ]


def build_sboms(
    targets: Sequence[Target], config: ScanConfig, engines: Engines, layout: Layout
) -> tuple[Layout, list[Target], dict[str, str], list[str]]:
    """Build every SBOM the Syft at hand has not published yet.

    An SBOM the SBOM seed holds for the target's image is taken from there,
    see :func:`seed_sbom`, instead of running Syft.

    Returns:
        ``(layout, ready, seeded, errors)``: the layout every SBOM is read
        through, see :func:`sbom_layout`, the targets whose SBOM is there
        after building every missing or unreadable one, in target order, the
        :func:`layer_key` of every target taken from the seed by target key,
        and the error lines of the builds that failed.
    """
    image = engines.images[SBOM_BUILDER]
    if any(target.kind == "container" for target in targets):
        layout = sbom_layout(layout, image, engines.runner)
    pending = unbuilt(targets, layout)
    seeded = seed_sboms(pending, layout, engines.runner)
    pending = [target for target in pending if target.key not in seeded]
    results = run_lanes(
        [[sbom_step(layout, image, target)] for target in pending],
        engines.runner,
        config.workers,
        layout,
    )
    failed = {
        target.key for target, lines in zip(pending, results, strict=True) if lines
    }
    ready = [target for target in targets if target.key not in failed]
    return layout, ready, seeded, _flat(results)


def reuse_of(
    used: Sequence[str],
    config: ScanConfig,
    engines: Engines,
    layout: Layout,
    verdict: str,
) -> Reuse:
    """
    Args:
        used: the engines whose reports are reused, none for a scan without
            targets, which resolves no engine image.
        config: the scan configuration.
        engines: the engine images and the runner that resolves them.
        layout: where the run keeps its files, the databases among them.
        verdict: :func:`verdict_inputs`.
    """
    return Reuse(
        engine_ids={
            engine: engine_identity(layout, engines.images[engine], engines.runner)
            for engine in used
        },
        databases={
            engine: database_stamp(layout.databases, engine, config) for engine in used
        },
        verdict=verdict,
    )


def trivy_plan(
    planner: Planner,
    targets: Sequence[Target],
    sbom_ready: Sequence[Target],
    scanners: Sequence[str],
    today: dt.date,
) -> Planned:
    """
    Args:
        sbom_ready: the targets whose SBOM is there.
        scanners: the scanners that run.
        today: see :func:`trivy_os_args`.

    Returns:
        One lane scanning every target whose report is not reused, none when
        every report is.
    """
    steps = []
    stores = []
    for target in targets:
        os_args = (
            trivy_os_args(planner.layout, target, scanners, planner.config, today)
            if target in sbom_ready
            else []
        )
        args = trivy_args(planner.layout, target, planner.config, os_args)
        hit, fingerprint = planner.restore(target, "trivy", image_subject(target), args)
        if hit:
            continue
        stores.append((target, "trivy", fingerprint))
        steps.append(
            trivy_args_step(planner.layout, planner.images["trivy"], target, args)
        )
    return [(steps, stores)] if steps else []


def grype_plan(
    planner: Planner, targets: Sequence[Target], sbom_ready: Sequence[Target]
) -> Planned:
    """
    Returns:
        One lane per target whose report is not reused.
    """
    lanes: Planned = []
    reads_sbom = planner.config.reads_sbom("grype")
    for target in targets:
        if reads_sbom and target not in sbom_ready:
            continue
        args = grype_args(planner.layout, target, planner.config)
        subject = image_subject(target)
        seed = None
        if reads_sbom:
            identity = read_syft_identity(sbom_paths(planner.layout, target)[0])
            subject = [target.ref, identity_digest(identity)]
            seed = planner.seed_fingerprint(target, "grype", match_args(args), identity)
        hit, fingerprint = planner.restore(target, "grype", subject, args, seed)
        if hit:
            continue
        step = grype_step(
            planner.layout, planner.images["grype"], target, planner.config
        )
        lanes.append(([step], [(target, "grype", fingerprint)]))
    return lanes


def runtime_plan(planner: Planner, sbom_ready: Sequence[Target]) -> Planned:
    """
    Returns:
        One lane per target whose SBOM holds a runtime package and whose
        report is not reused.
    """
    lanes: Planned = []
    for target in sbom_ready:
        reduced = runtime_sbom(_read_json(sbom_paths(planner.layout, target)[0]))
        if reduced is None:
            continue
        reduced_path = planner.layout.work / f"{target.key}.runtime.syft.json"
        reduced_path.write_text(json.dumps(reduced), encoding="utf-8")
        identity = syft_identity(reduced)
        args = runtime_args(target)
        hit, fingerprint = planner.restore(
            target,
            "runtime.grype",
            [target.ref, identity_digest(identity)],
            args,
            planner.seed_fingerprint(
                target, RUNTIME_ENGINE, match_args(args), identity
            ),
        )
        if hit:
            continue
        step = runtime_step(planner.layout, planner.images[RUNTIME_ENGINE], target)
        lanes.append(([step], [(target, "runtime.grype", fingerprint)]))
    return lanes


def osv_sbom_plan(planner: Planner, sbom_ready: Sequence[Target]) -> Planned:
    """
    Returns:
        One lane scanning the rewritten SBOM of every target whose report is
        not reused in one OSV run, none when every report is.
    """
    batch = []
    stores = []
    download = osv_downloads(planner.layout.databases, planner.config)
    args = osv_args(download, f"{WORK}/osv.json")
    for target in sbom_ready:
        syft, cdx = (_read_json(path) for path in sbom_paths(planner.layout, target))
        document = osv_sbom(cdx, syft)
        rewritten = planner.layout.work / f"{target.key}.osv.cdx.json"
        rewritten.write_text(json.dumps(document), encoding="utf-8")
        identity = osv_identity(document)
        hit, fingerprint = planner.restore(
            target,
            "osv",
            [target.ref, identity_digest(identity)],
            args,
            planner.seed_fingerprint(target, "osv", osv_args(download, ""), identity),
        )
        if hit:
            continue
        batch.append(target)
        stores.append((target, "osv", fingerprint))
    if not batch:
        return []
    step = osv_sbom_step(planner.layout, planner.images["osv"], batch, download)
    return [([step], stores)]


def osv_image_plan(planner: Planner, targets: Sequence[Target]) -> Planned:
    """
    Returns:
        One lane exporting and scanning every target whose report is not
        reused, none when every report is.
    """
    steps = []
    stores = []
    download = osv_downloads(planner.layout.databases, planner.config)
    for target in targets:
        args = osv_args(download, f"{WORK}/{target.key}.osv.json")
        hit, fingerprint = planner.restore(target, "osv", image_subject(target), args)
        if hit:
            continue
        stores.append((target, "osv", fingerprint))
        steps += osv_image_steps(
            planner.layout, planner.images["osv"], target, download
        )
    return [(steps, stores)] if steps else []


def osv_download_lane(planner: Planner, stores: Sequence[Store]) -> list[Step]:
    """
    Returns:
        The OSV lane that scans the targets of *stores* again and downloads
        the database inside the scan.
    """
    image = planner.images["osv"]
    targets = [target for target, _name, _fingerprint in stores]
    if planner.config.reads_sbom("osv"):
        return [osv_sbom_step(planner.layout, image, targets, True)]
    return [
        step
        for target in targets
        for step in osv_image_steps(planner.layout, image, target, True)
    ]


def _osv_missed_database(
    config: ScanConfig, steps: Sequence[Step], errors: Sequence[str]
) -> bool:
    """
    Returns:
        Whether an OSV lane that skipped the download under ``db_update``
        found no local database for an ecosystem.
    """
    return (
        config.db_update
        and not any(OSV_DOWNLOAD in step.argv for step in steps)
        and any(OSV_NO_DATABASE in line for line in errors)
    )


def retry_osv(
    planner: Planner,
    planned: Planned,
    results: Sequence[Sequence[str]],
    runner: Runner,
) -> tuple[Planned, list[Sequence[str]]]:
    """Run every lane of :func:`_osv_missed_database` again with the download.

    Args:
        planner: plans the reruns.
        planned: the lanes and the reports each one writes.
        results: the error lines of each lane, in lane order.
        runner: runs one command.

    Returns:
        ``(planned, results)`` where a rerun lane stores its reports under no
        fingerprint and its error lines replace those of the first run.
    """
    retried = [
        index
        for index, ((steps, _stores), errors) in enumerate(
            zip(planned, results, strict=True)
        )
        if _osv_missed_database(planner.config, steps, errors)
    ]
    reruns = run_lanes(
        [osv_download_lane(planner, planned[index][1]) for index in retried],
        runner,
        planner.config.workers,
        planner.layout,
    )
    planned, results = list(planned), list(results)
    for index, errors in zip(retried, reruns, strict=True):
        steps, stores = planned[index]
        planned[index] = (steps, [(target, name, None) for target, name, _ in stores])
        results[index] = errors
    return planned, results


def store_fresh(
    layout: Layout, planned: Planned, results: Sequence[Sequence[str]]
) -> None:
    """
    Args:
        planned: the lanes and the reports each one writes; those of a lane
            that succeeded are stored under their fingerprint.
        results: the error lines of each lane, in lane order.
    """
    for (_steps, stores), errors in zip(planned, results, strict=True):
        if errors:
            continue
        for target, name, fingerprint in stores:
            report = layout.work / f"{target.key}.{name}.json"
            if fingerprint is not None and report.is_file():
                store_report(layout, target, name, fingerprint, _read_json(report))


def store_batched(
    layout: Layout, batched: Planned, results: Sequence[Sequence[str]]
) -> None:
    """
    Args:
        batched: :func:`osv_sbom_plan`; each target's slice of the batched
            report is stored under its fingerprint.
        results: the error lines of its lane.
    """
    report = layout.work / "osv.json"
    for (_steps, stores), errors in zip(batched, results, strict=True):
        if errors or not report.is_file():
            continue
        entries = _read_json(report).get("results") or []
        for target, name, fingerprint in stores:
            if fingerprint is None:
                continue
            source = f"{WORK}/{target.key}.osv.cdx.json"
            sliced = [entry for entry in entries if entry["source"]["path"] == source]
            store_report(layout, target, name, fingerprint, {"results": sliced})


def plan_lanes(
    planner: Planner,
    targets: Sequence[Target],
    sbom_ready: Sequence[Target],
    scanners: Sequence[str],
    runtime: bool,
) -> tuple[Planned, Planned]:
    """
    Args:
        sbom_ready: the targets whose SBOM is there.
        scanners: the scanners that run.
        runtime: whether the runtime pass runs.

    Returns:
        ``(planned, batched)``: the lanes of every engine but a batched OSV
        run, and the lane of that run.
    """
    planned: Planned = []
    if "trivy" in scanners:
        today = dt.datetime.now(tz=dt.UTC).date()
        planned += trivy_plan(planner, targets, sbom_ready, scanners, today)
    if "grype" in scanners:
        planned += grype_plan(planner, targets, sbom_ready)
    if runtime:
        planned += runtime_plan(planner, sbom_ready)
    if "osv" in scanners and planner.config.reads_sbom("osv"):
        return planned, osv_sbom_plan(planner, sbom_ready)
    if "osv" in scanners:
        planned += osv_image_plan(planner, targets)
    return planned, []


def scan(
    targets: Sequence[Target],
    config: ScanConfig,
    engines: Engines,
    layout: Layout,
    verdict: str,
) -> tuple[list[Finding], list[str]]:
    """Run every engine over every target.

    Args:
        engines: the engine images and the runner that starts them.
        verdict: :func:`verdict_inputs`.

    Returns:
        ``(findings, errors)``; an error is an engine run that did not
        deliver, which fails the scan.
    """
    scanners, runtime, errors = usable_engines(config, engines, layout)
    sboms, sbom_ready, seeded = layout, list(targets), {}
    if runtime or any(config.reads_sbom(engine) for engine in scanners):
        sboms, sbom_ready, seeded, sbom_errors = build_sboms(
            targets, config, engines, layout
        )
        errors += sbom_errors

    used = reused_engines(scanners, runtime) if targets else []
    planner = Planner(
        layout=sboms,
        store=layout,
        config=config,
        images=engines.images,
        reuse=reuse_of(used, config, engines, layout, verdict),
        seeded=seeded,
        reused=Counter(),
        taken=Counter(),
    )
    planned, batched = plan_lanes(planner, targets, sbom_ready, scanners, runtime)
    for name, count in sorted(planner.reused.items()):
        print(
            f"ℹ️ {name}: {count} report(s) of unchanged inputs reused "
            "against the unchanged database"
        )
    for name, count in sorted(planner.taken.items()):
        print(f"ℹ️ {name}: {count} report(s) taken from the SBOM seed")
    lanes = [steps for steps, _stores in (*planned, *batched)]
    results = run_lanes(lanes, engines.runner, config.workers, layout)
    ran, results = retry_osv(planner, [*planned, *batched], results, engines.runner)
    errors += _flat(results)
    store_fresh(layout, ran[: len(planned)], results[: len(planned)])
    store_batched(layout, ran[len(planned) :], results[len(planned) :])
    return collect_findings(layout, targets, sbom_ready), errors


def collect_findings(
    layout: Layout, targets: Sequence[Target], sbom_ready: Sequence[Target]
) -> list[Finding]:
    """
    Returns:
        The findings of every report in the work directory.
    """
    findings: list[Finding] = []
    for target in targets:
        for name, parse in (
            ("trivy", parse_trivy),
            ("grype", parse_grype),
            ("runtime.grype", parse_grype),
        ):
            report = layout.work / f"{target.key}.{name}.json"
            if report.is_file():
                findings += parse(_read_json(report), target.key)
        report = layout.work / f"{target.key}.osv.json"
        if report.is_file():
            findings += parse_osv(_read_json(report), lambda _path, key=target.key: key)
    batched = layout.work / "osv.json"
    if batched.is_file():
        by_file = {
            f"{WORK}/{target.key}.osv.cdx.json": target.key for target in sbom_ready
        }
        findings += parse_osv(_read_json(batched), by_file.__getitem__)
    return findings


def prune_sboms(layout: Layout) -> None:
    """Drop every cached file no scan has used for :data:`SBOM_RETENTION_SECONDS`.

    Other nodes may share :attr:`Layout.sbom` and read a file this node does
    not need, so only age removes one; each scan marks what it reuses, see
    :func:`mark_used`, under the shared :func:`cache_lock` this prune takes
    exclusively. The retention outlasts every scan, so no scan loses a file
    it marked before it is done reading it, and it outlasts a missed daily
    run, so no SBOM in use is built again.
    """
    cutoff = time.time() - SBOM_RETENTION_SECONDS
    with cache_lock(layout.sbom, fcntl.LOCK_EX):
        for path in layout.sbom.iterdir():
            if path.name == CACHE_LOCK or not path.is_file():
                continue
            if path.stat().st_mtime < cutoff:
                path.unlink()


def docker_root() -> str:
    return subprocess.run(
        ["container", "info", "--format", "{{.DockerRootDir}}"],
        capture_output=True,
        text=True,
        check=True,
        timeout=EXEC_TIMEOUT_SECONDS,
    ).stdout.strip()


def image_export_reason(version: str | None, api: str | None) -> str | None:
    """
    Args:
        version: the Docker daemon's server version, ``None`` when it could
            not be read.
        api: the API version the ``docker`` CLI negotiated with the daemon,
            ``None`` when it could not be read.

    Returns:
        Why Syft exports container images instead of reading them through a
        read-only image mount, ``None`` when the daemon mounts them.
    """
    release = DOCKER_RELEASE.match(version or "")
    if release is None:
        return f"Docker server version {version!r} is unreadable"
    found = tuple(int(part) for part in release.groups())
    if found < IMAGE_MOUNT_SINCE:
        since = ".".join(map(str, IMAGE_MOUNT_SINCE))
        return f"Docker {version} predates image mounts, which need {since}"
    first, fixed = IMAGE_MOUNT_LONG_LAYER_NAMES
    if first <= found < fixed:
        fix = ".".join(map(str, fixed))
        return (
            f"Docker {version} names an image mount's layer beyond 255 "
            f"characters, fixed in {fix}"
        )
    negotiated = DOCKER_API.fullmatch(api or "")
    if negotiated is None:
        return f"Docker API version {api!r} is unreadable"
    if tuple(int(part) for part in negotiated.groups()) < IMAGE_MOUNT_API:
        need = ".".join(map(str, IMAGE_MOUNT_API))
        return f"the docker CLI talks API {api}, image mounts need {need}"
    return None


def docker_versions() -> tuple[str | None, str | None]:
    """
    Returns:
        The Docker daemon's server version and the API version the CLI
        negotiated with it, each ``None`` when ``container version`` fails or
        prints none.
    """
    try:
        result = subprocess.run(
            ["container", "version", "--format", DOCKER_VERSION_FORMAT],
            capture_output=True,
            text=True,
            check=True,
            timeout=EXEC_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    version, _, api = result.stdout.strip().partition(" ")
    return version or None, api or None


def syft_image_mount(config: ScanConfig, targets: Sequence[Target]) -> bool:
    """
    Args:
        config: the scan configuration.
        targets: the targets of the run.

    Returns:
        Whether Syft reads the container images through a read-only image
        mount. The daemon is read only when Syft runs and a container is a
        target; when it cannot mount them, one ``ℹ️`` line names the reason.
    """
    if SBOM_BUILDER not in config.engines or not any(
        target.kind == "container" for target in targets
    ):
        return False
    reason = image_export_reason(*docker_versions())
    if reason is not None:
        print(f"ℹ️ syft exports container images instead of mounting them: {reason}")
    return reason is None


MOUNTINFO = Path("/proc/self/mountinfo")
NETWORK_FSTYPES = frozenset(
    {
        "nfs",
        "nfs4",
        "cifs",
        "smb3",
        "smbfs",
        "ceph",
        "fuse.ceph-fuse",
        "glusterfs",
        "fuse.glusterfs",
        "fuse.sshfs",
        "fuse.s3fs",
        "fuse.rclone",
        "afs",
        "lustre",
        "autofs",
        "davfs",
        "fuse.gcsfuse",
        "fuse.juicefs",
    }
)
MOUNTINFO_ESCAPE = re.compile(r"\\([0-7]{3})")


def network_mounts(mountinfo: str) -> list[str]:
    """
    Args:
        mountinfo: the text of a ``/proc/<pid>/mountinfo``.

    Returns:
        The mount points of every network filesystem in it, sorted, except
        ``/``: a host whose root is remote still scans its root.
    """
    points = set()
    for line in mountinfo.splitlines():
        fields = line.split(" ")
        if "-" not in fields[6:]:
            continue
        fstype = fields[fields.index("-", 6) + 1]
        point = MOUNTINFO_ESCAPE.sub(lambda m: chr(int(m.group(1), 8)), fields[4])
        if fstype in NETWORK_FSTYPES and point != "/":
            points.add(point)
    return sorted(points)


def host_network_mounts() -> list[str]:
    return network_mounts(
        MOUNTINFO.read_text(encoding="utf-8", errors="surrogateescape")
    )


def printable(path: str) -> str:
    """
    Args:
        path: a mount point as decoded from mountinfo.

    Returns:
        ``path`` with every undecodable byte as ``\\xNN`` and every other
        non-printable character in its Python escape form, so it prints as
        exactly one line.
    """
    text = os.fsencode(path).decode(errors="backslashreplace")
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in text)


def vulnerability_check(
    containers: Sequence[Container],
    config: ScanConfig,
    images: Mapping[str, str],
    suppressions: Suppressions,
    cache: Path,
    sbom: Path,
    databases: Path,
    excludes: Sequence[str],
    exclude_names: Sequence[str],
    runner: Runner,
    run: Run,
) -> tuple[list[Target], list[Verdict], list[str]]:
    """Scan the running containers and the host.

    Returns:
        ``(targets, verdicts, errors)``: what was scanned, every finding at
        the threshold judged per owner, and the engine runs that failed.
    """
    targets: list[Target] = []
    if "container" in config.targets:
        targets += container_targets(containers)
    if "host" in config.targets:
        targets.append(host_target(run.host))
    cache.mkdir(parents=True, exist_ok=True)
    sbom.mkdir(parents=True, exist_ok=True)
    for stale in cache.glob(f"{RUN_PREFIX}*"):
        shutil.rmtree(stale, ignore_errors=True)
    work = Path(tempfile.mkdtemp(prefix=RUN_PREFIX, dir=cache))
    try:
        layout = Layout(
            runtime=("container", "run"),
            cpus=config.cpus,
            mem_limit=config.mem_limit,
            databases=databases,
            sbom=sbom,
            work=work,
            excludes=tuple(
                sorted(
                    {*excludes, str(cache), str(sbom), str(databases), docker_root()}
                )
            ),
            image_mount=syft_image_mount(config, targets),
            exclude_names=tuple(sorted(set(exclude_names))),
        )
        engines = Engines(images, runner)
        verdict = verdict_inputs(config, suppressions)
        findings, errors = scan(targets, config, engines, layout, verdict)
        prune_sboms(layout)
    finally:
        shutil.rmtree(work)
    judged = verdicts(
        findings,
        {target.key: target for target in targets},
        config,
        suppressions,
        run.started.date(),
    )
    return targets, judged, errors


def snapshot_containers(snapshot: Path, hardened: dict) -> int:
    """
    Args:
        snapshot: the file the scan phase reads the probed containers back from.
        hardened: ``{stack: [service, ...]}`` that must run hardened PHP.

    Returns:
        ``1`` when the containers cannot be listed, else ``0``; a hardening
        failure travels in the snapshot and fails the scan phase.
    """
    snapshot.unlink(missing_ok=True)
    try:
        containers = running_containers()
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        print(f"❌ listing the running containers failed: {exc}")
        return 1
    failures, infos = check(containers, hardened, probe_php, container_running)
    write_atomic(
        snapshot,
        json.dumps(
            {
                "containers": [asdict(container) for container in containers],
                "failures": failures,
                "infos": infos,
            }
        ),
    )
    return 0


def take_snapshot(snapshot: Path) -> tuple[list[Container], list[str], list[str]]:
    """
    Args:
        snapshot: the file the probe phase of this run wrote; it is removed.

    Returns:
        ``(containers, failures, infos)`` as :func:`snapshot_containers` found them.
    """
    kept = _read_json(snapshot)
    snapshot.unlink()
    return (
        [Container(**container) for container in kept["containers"]],
        kept["failures"],
        kept["infos"],
    )


def main(argv=None) -> int:
    args = parse_args(argv)
    run = Run(
        id=str(uuid.uuid4()),
        started=dt.datetime.now(tz=dt.UTC),
        host=args.host,
        environment=args.environment,
    )
    hardened = json.loads(args.hardened)
    try:
        config = scan_config(json.loads(args.scan))
        excludes = host_excludes(json.loads(args.host_excludes))
    except ConfigError as exc:
        print(f"❌ {exc}")
        return 1
    snapshot = Path(args.cache_dir) / SNAPSHOT
    if args.phase == PHASES[0]:
        return snapshot_containers(snapshot, hardened)
    try:
        containers, failures, infos = take_snapshot(snapshot)
    except UNREADABLE_JSON as exc:
        print(f"❌ no probe of this run to scan: {exc}")
        return 1
    remote = host_network_mounts() if "host" in config.targets else []
    infos += [
        f"host scan skips the network or automounted filesystem at {printable(point)}"
        for point in remote
    ]
    targets, judged, errors = vulnerability_check(
        containers,
        config,
        json.loads(args.images),
        suppressions_from_json(json.loads(args.suppressions)),
        Path(args.cache_dir),
        Path(args.sbom_dir),
        Path(args.database_dir),
        [*excludes, *remote],
        json.loads(args.host_exclude_names),
        default_runner,
        run,
    )
    found, warned, noted = report_lines(judged)
    for line in infos + noted:
        print(f"ℹ️ {line}")
    for line in warned:
        print(f"⚠️ {line}")
    failed = failures + found + errors
    for line in failed:
        print(f"❌ {line}")
    if failed:
        print(f"🚨 {len(failed)} runtime failure(s).")
    elif warned:
        print(
            f"⚠️ {len(warned)} vulnerability finding(s) mapped to warn; "
            "they do not fail this check."
        )
    else:
        print(
            "✅ PHP is hardened where declared and no engine reports a vulnerability at the threshold."
        )
    outcome = Outcome(
        run=run,
        targets=tuple(targets),
        records=tuple(record(verdict, run) for verdict in judged),
        errors=tuple(errors),
        engines=config.engines,
        failed=bool(failed),
        finished=time.time(),
    )
    events = publish(
        outcome, Path(args.report_dir), Path(args.log_dir), args.metrics_file
    )
    for event in events:
        print(json.dumps(event))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
