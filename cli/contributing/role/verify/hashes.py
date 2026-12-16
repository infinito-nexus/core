from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from yaml import YAMLError

from cli.contributing.role.repository.pin import CORE_KEY, Core, parse_core
from cli.contributing.role.repository.render import (
    CALLER,
    PIN_FILE,
    VERIFY_WORKFLOW,
    caller_template,
    rendered_sha256,
)
from utils.cache.yaml import load_yaml_str

if TYPE_CHECKING:
    from pathlib import Path

RENDER = "python -m cli.contributing.role.repository render --force"


def sha256(content: bytes) -> str:
    """
    Args:
        content: the bytes to digest.

    Returns:
        The lower-case hex sha256 of *content*.
    """
    return hashlib.sha256(content).hexdigest()


def read_pin(root: Path) -> tuple[Core | None, list[str]]:
    """
    Args:
        root: the role repository.

    Returns:
        The ``core`` pin of its ``infinito.yml`` and no errors, or ``None``
        and one ``infinito.yml: <problem>; <fix>`` line per error.
    """
    path = root / PIN_FILE
    if not path.is_file():
        return None, [
            (
                f"{PIN_FILE}: missing; render it with `{RENDER}` or write the "
                f"{CORE_KEY} repository, version and commit the role targets"
            )
        ]
    try:
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read
        data = load_yaml_str(text)
    except (UnicodeDecodeError, YAMLError) as exc:
        return None, [f"{PIN_FILE}: is no YAML ({exc}); render it with `{RENDER}`"]
    if not isinstance(data, dict):
        return None, [f"{PIN_FILE}: must be a mapping holding only {CORE_KEY}"]
    problems: list[str] = [
        f"{key}: unknown field; {PIN_FILE} holds only {CORE_KEY}"
        for key in data
        if key != CORE_KEY
    ]
    core = parse_core(data, problems)
    errors = [
        f"{PIN_FILE}: {problem}; pin the core release the role targets"
        for problem in problems
    ]
    return (None, errors) if errors else (core, [])


def uses_refs(text: str) -> list[str]:
    """
    Args:
        text: a caller workflow.

    Returns:
        The ref of every job that calls core's verify workflow, in job order.

    Raises:
        YAMLError: *text* is no YAML.
    """
    data = load_yaml_str(text)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    refs: list[str] = []
    for job in jobs.values() if isinstance(jobs, dict) else ():
        uses = job.get("uses") if isinstance(job, dict) else None
        if isinstance(uses, str):
            path, _, ref = uses.partition("@")
            if path.endswith(f"/{VERIFY_WORKFLOW}"):
                refs.append(ref)
    return refs


def missing_template(core: Core, core_root: Path) -> str:
    """
    Args:
        core: the pin of an ``infinito.yml``.
        core_root: the core checkout that lacks ``core.commit``.

    Returns:
        The ``pin: …`` line naming the fetch that makes the caller checkable.
    """
    return (
        f"pin: core.commit {core.commit} of {PIN_FILE} is no commit of the core "
        f"checkout {core_root} holding the caller template; fetch it with `git "
        f"fetch origin tag {core.version}` or pin a core release commit"
    )


def pinned_template(core_root: Path, core: Core) -> tuple[str | None, list[str]]:
    """
    Args:
        core_root: the core checkout the caller template is read from.
        core: the pin of an ``infinito.yml``.

    Returns:
        The caller template at ``core.commit`` and no errors, or ``None`` and
        the :func:`missing_template` line.
    """
    template = caller_template(core_root, core.commit)
    if template is None:
        return None, [missing_template(core, core_root)]
    return template, []


def caller_drift(root: Path, role: str, core: Core, template: str) -> list[str]:
    """
    Args:
        root: the role repository.
        role: the role its caller verifies.
        core: the pin of its ``infinito.yml``.
        template: the caller template core holds at ``core.commit``, so a
            repository pinned to an older release meets the template of
            that release.

    Returns:
        One ``uses: …`` line when the caller does not pin core's verify
        workflow at exactly ``core.commit``, and one ``caller: …`` line when
        its sha256 differs from the caller *template* renders for *role* at
        that pin; each names the fix.
    """
    path = root / CALLER
    fix = f"re-render it with `{RENDER}`; the caller carries no logic of its own"
    if not path.is_file():
        return [f"caller: {CALLER} is missing; {fix}"]
    content = path.read_bytes()  # nocheck: cache-read
    try:
        refs = uses_refs(content.decode("utf-8"))
    except (UnicodeDecodeError, YAMLError):
        refs = []
    errors = []
    if refs != [core.commit]:
        errors.append(
            f"uses: {CALLER} calls {VERIFY_WORKFLOW} at refs {refs}, "
            f"{PIN_FILE} pins core.commit {core.commit}; call it exactly once at "
            f"that commit, e.g. with `{RENDER}`"
        )
    expected = rendered_sha256(template, core.version, core.commit, role)
    actual = sha256(content)
    if actual != expected:
        errors.append(
            f"caller: sha256 {actual} of {CALLER} differs from {expected}, the "
            f"caller core {core.version} renders for {role}; {fix}"
        )
    return errors
