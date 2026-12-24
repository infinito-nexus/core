from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields
from typing import TYPE_CHECKING, Any

from utils.github.role_proof.skip import skip_line
from utils.github.variant.label import Label, artifact_slug, parse_label
from utils.github.variant.pools import ARCHITECTURES, DISTROS, FILESYSTEMS, MODES
from utils.networks.reachability import NETWORKS, NODE_MODES
from utils.roles.categories import ROLE_NAME_PATTERN

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

ARTIFACT_PREFIX = "role-proof-"
PROOF_FILE = "role-proof.json"
SCHEMA = 1

CANONICAL = "canonical"

INITIAL = "initial"
UPDATE = "update"
UNMARKED = "unmarked"
PASSES = (INITIAL, UPDATE, UNMARKED)

PASSED = "passed"
PARTIAL = "partial"
SKIPPED = "skipped"
FAILED = "failed"
UNREADABLE = "unreadable"
CLI_RESULTS = (PASSED, PARTIAL, SKIPPED, FAILED, UNREADABLE)

MAX_COUNT = 99_999
MAX_ROLES = 1_000
MAX_RUNS = 50
MAX_SKIPS = 20
MAX_TEXT = 200
MAX_ROLE_NAME = 80
_COMMIT = re.compile(r"[0-9a-f]{40}")
_VARIANT = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{1,3}){0,9})?")


class ProofError(ValueError):
    pass


@dataclass(frozen=True)
class Counts:
    """
    Args:
        passed: tests that passed at the first try, and the flaky ones too
            when ``flaky`` is None.
        failed: tests that failed in every try.
        flaky: tests that failed first and passed on a retry; None when the
            run kept no record of retries.
        skipped: tests that did not run.
    """

    passed: int
    failed: int
    flaky: int | None
    skipped: int


@dataclass(frozen=True)
class BrowserRun:
    """
    Args:
        network: the network the browser used; ``CANONICAL`` for the first one
            the role is served on, which its report folder does not name.
        variant: the variant of the role, None when the deploy ended before it
            filed the report.
        deploy_pass: one of ``PASSES``.
        retried: whether the run repeats a first one that failed, mostly with
            the failed tests alone.
        counts: None when the report could not be read.
    """

    network: str
    variant: int | None
    deploy_pass: str
    retried: bool
    counts: Counts | None


@dataclass(frozen=True)
class CliRun:
    """
    Args:
        round: the round of the deploy, 0 when its log names none.
        deploy_pass: one of ``PASSES``.
        result: one of ``CLI_RESULTS``; ``PARTIAL`` ran some checks and
            skipped others, ``UNREADABLE`` is what a swarm row leaves, whose log
            holds no output of a task.
        skips: the SKIP lines the test printed, as ``skip_line`` spells them.
    """

    round: int
    deploy_pass: str
    result: str
    skips: tuple[str, ...]


@dataclass(frozen=True)
class RoleProof:
    role: str
    browser: tuple[BrowserRun, ...]
    cli: tuple[CliRun, ...]


@dataclass(frozen=True)
class Row:
    role: str
    variant: str
    mode: str
    network: str
    tunnel: bool
    distribution: str
    filesystem: str
    architecture: str

    @property
    def artifact(self) -> str:
        return ARTIFACT_PREFIX + artifact_slug(
            self.mode,
            self.role,
            self.variant,
            self.network,
            self.distribution,
            self.filesystem,
            self.architecture,
            self.tunnel,
        )


@dataclass(frozen=True)
class Proof:
    schema: int
    commit: str
    label: str
    row: Row
    roles: tuple[RoleProof, ...]


def valid_role(name: str) -> bool:
    return len(name) <= MAX_ROLE_NAME and bool(ROLE_NAME_PATTERN.fullmatch(name))


def title_label(title: str) -> Label | None:
    """
    Args:
        title: the title of a deploy job.

    Returns:
        what it says about the row, None when it does not name every axis or
        is longer than a result file may repeat.
    """
    label = parse_label(title) if len(title) <= MAX_TEXT else None
    if label and label.distro and label.filesystem and label.architecture:
        return label
    return None


def row_of(label: Label, role: str) -> Row:
    return Row(
        role=role,
        variant=label.variant,
        mode=label.mode,
        network=label.network,
        tunnel=label.vpn,
        distribution=label.distro,
        filesystem=label.filesystem,
        architecture=label.architecture,
    )


def dumped(proof: Proof) -> str:
    return json.dumps(asdict(proof), ensure_ascii=False, indent=1) + "\n"


def parsed(text: str) -> Proof:
    """
    Args:
        text: a result file, written by code nobody reviewed yet.

    Returns:
        the proof it holds, every field checked against what a deploy row can
        write.

    Raises:
        ProofError: *text* is no such file.
    """
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise ProofError("no JSON") from error
    found = _fields(data, Proof)
    if type(found["schema"]) is not int or found["schema"] != SCHEMA:
        raise ProofError("another schema")
    roles = _each(found["roles"], MAX_ROLES, _role_proof)
    if len({entry.role for entry in roles}) != len(roles):
        raise ProofError("a role stands there twice")
    return Proof(
        schema=SCHEMA,
        commit=_matching(found["commit"], _COMMIT),
        label=_text(found["label"]),
        row=_row(found["row"]),
        roles=roles,
    )


def _fields(value: Any, shape: type) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {f.name for f in fields(shape)}:
        raise ProofError(f"not the fields of {shape.__name__}")
    return value


def _each(value: Any, limit: int, read: Callable[[Any], Any]) -> tuple[Any, ...]:
    if not isinstance(value, list) or len(value) > limit:
        raise ProofError(f"no list of at most {limit} entries")
    return tuple(read(entry) for entry in value)


def _text(value: Any) -> str:
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise ProofError(f"no text of at most {MAX_TEXT} characters")
    return value


def _matching(value: Any, pattern: re.Pattern[str]) -> str:
    if not pattern.fullmatch(_text(value)):
        raise ProofError(f"no match of {pattern.pattern}")
    return value


def _one_of(value: Any, allowed: Collection[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ProofError(f"none of {', '.join(allowed)}")
    return value


def _count(value: Any) -> int:
    if type(value) is not int or not 0 <= value <= MAX_COUNT:
        raise ProofError(f"no number from 0 to {MAX_COUNT}")
    return value


def _role(value: Any) -> str:
    if not valid_role(_text(value)):
        raise ProofError("no role name")
    return value


def _flag(value: Any) -> bool:
    if type(value) is not bool:
        raise ProofError("no boolean")
    return value


def _row(value: Any) -> Row:
    found = _fields(value, Row)
    return Row(
        role=_role(found["role"]),
        variant=_matching(found["variant"], _VARIANT),
        mode=_one_of(found["mode"], MODES),
        network=_one_of(found["network"], NODE_MODES),
        tunnel=_flag(found["tunnel"]),
        distribution=_one_of(found["distribution"], DISTROS),
        filesystem=_one_of(found["filesystem"], FILESYSTEMS),
        architecture=_one_of(found["architecture"], ARCHITECTURES),
    )


def _role_proof(value: Any) -> RoleProof:
    found = _fields(value, RoleProof)
    return RoleProof(
        role=_role(found["role"]),
        browser=_each(found["browser"], MAX_RUNS, _browser_run),
        cli=_each(found["cli"], MAX_RUNS, _cli_run),
    )


def _browser_run(value: Any) -> BrowserRun:
    found = _fields(value, BrowserRun)
    return BrowserRun(
        network=_one_of(found["network"], (CANONICAL, *NETWORKS)),
        variant=None if found["variant"] is None else _count(found["variant"]),
        deploy_pass=_one_of(found["deploy_pass"], PASSES),
        retried=_flag(found["retried"]),
        counts=None if found["counts"] is None else _counts(found["counts"]),
    )


def _counts(value: Any) -> Counts:
    found = _fields(value, Counts)
    return Counts(
        passed=_count(found["passed"]),
        failed=_count(found["failed"]),
        flaky=None if found["flaky"] is None else _count(found["flaky"]),
        skipped=_count(found["skipped"]),
    )


def _cli_run(value: Any) -> CliRun:
    found = _fields(value, CliRun)
    run = CliRun(
        round=_count(found["round"]),
        deploy_pass=_one_of(found["deploy_pass"], PASSES),
        result=_one_of(found["result"], CLI_RESULTS),
        skips=_each(found["skips"], MAX_SKIPS, _skip),
    )
    if run.result != FAILED and bool(run.skips) != (run.result in (PARTIAL, SKIPPED)):
        raise ProofError(f"{run.result} with {len(run.skips)} SKIP lines")
    return run


def _skip(value: Any) -> str:
    if not isinstance(value, str) or skip_line(value) != value:
        raise ProofError("no SKIP line")
    return value
