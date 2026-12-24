from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import yaml

from cli.meta.ci.roles.runtime.logparse import ANSI_RE, SEGMENT_RE
from utils.ansible_log import LOG_PREFIX_RE
from utils.cache.yaml import load_yaml_str
from utils.github.role_proof.model import (
    FAILED,
    INITIAL,
    MAX_SKIPS,
    PARTIAL,
    PASSED,
    SKIPPED,
    UNMARKED,
    UNREADABLE,
    UPDATE,
    CliRun,
)
from utils.github.role_proof.skip import skip_line

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

UNMARKED_ROUND = 0
_TASK = re.compile(r"TASK \[(?P<name>.+)\] \*{2,}")
_CLI_TASK = re.compile(r"test-e2e-cli : \S+ Run CLI test script for (?P<role>\S+)")
_RESULT = re.compile(
    r"^(?:ok|changed|failed|fatal): \[[^\]]+\](?:[^=]*=>)?(?P<rest>.*)$"
)
_BROWSER_RETRY = re.compile(
    r"^included: \S+/test-e2e-playwright/\S+ for .+ => \(item=(?P<role>\S+) \(retry\)\)"
)
_ANSWER = {"rc", "stdout", "stderr"}


@dataclass(frozen=True)
class DeployLog:
    """
    Args:
        cli: role -> its command line test runs, one per host that ran the
            test in a round and pass.
        retried: ``(role, pass)`` of every browser run that a retry replaced.
    """

    cli: dict[str, list[CliRun]]
    retried: set[tuple[str, str]]


def read_log(lines: Iterable[str]) -> DeployLog:
    """
    Args:
        lines: the Ansible log a deploy row wrote on its own runner.
    """
    found = DeployLog(cli={}, retried=set())
    number, deploy_pass = UNMARKED_ROUND, UNMARKED
    role: str | None = None
    for head, block in _entries(lines):
        segment = SEGMENT_RE.search(head)
        if segment and segment["mode"] in (INITIAL, UPDATE):
            number, deploy_pass = int(segment["round"]), segment["mode"]
        elif task := _TASK.match(head):
            cli_task = _CLI_TASK.fullmatch(task["name"])
            role = cli_task["role"] if cli_task else None
        elif retry := _BROWSER_RETRY.match(head):
            found.retried.add((retry["role"], deploy_pass))
        elif role and (result := _RESULT.match(head)):
            verdict, skips = _verdict("\n".join([result["rest"], *block]))
            found.cli.setdefault(role, []).append(
                CliRun(number, deploy_pass, verdict, skips)
            )
    return found


def _entries(lines: Iterable[str]) -> Iterator[tuple[str, list[str]]]:
    """
    Returns:
        every line that starts at the margin, with the indented and the empty
        lines below it.
    """
    head = ""
    block: list[str] = []
    for raw in lines:
        line = LOG_PREFIX_RE.sub("", ANSI_RE.sub("", raw.rstrip("\n")))
        if line.startswith(" ") or not line.strip():
            block.append(line)
            continue
        yield head, block
        head, block = line, []
    yield head, block


def _verdict(answer: str) -> tuple[str, tuple[str, ...]]:
    """
    Args:
        answer: the task result as the log shows it.

    Returns:
        the result and the SKIP lines of the test.
    """
    found = _loaded(answer)
    if not isinstance(found, dict) or _ANSWER - set(found):
        return UNREADABLE, ()
    if type(found["rc"]) is not int:
        return UNREADABLE, ()
    printed = f"{found['stdout']}\n{found['stderr']}".splitlines()
    lines = [line.strip() for line in printed if line.strip()]
    skips = tuple(skip for line in lines if (skip := skip_line(line)))
    return _outcome(found["rc"], len(lines), len(skips)), skips[:MAX_SKIPS]


def _outcome(rc: int, lines: int, skips: int) -> str:
    """A test that prints SKIP left something unproven, although it exits with 0."""
    if rc:
        return FAILED
    if not skips:
        return PASSED
    return SKIPPED if skips == lines else PARTIAL


def _loaded(answer: str) -> Any:
    try:
        return load_yaml_str(textwrap.dedent(answer))
    except (yaml.YAMLError, ValueError):
        return None
