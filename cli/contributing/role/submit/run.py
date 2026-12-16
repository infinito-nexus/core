from __future__ import annotations

from typing import Any

from cli.contributing.role.repository.pin import CORE_SLUG
from cli.contributing.role.repository.render import CALLER, VERIFY_WORKFLOW

JOB_LIST_ARTIFACT = "job-list"
JOB_LIST_FILE = "job-list.json"
CORE_VERIFY = f"{CORE_SLUG}/.github/workflows/{VERIFY_WORKFLOW}"


def _full_name(run: dict[str, Any], key: str) -> object:
    repository = run.get(key)
    return repository.get("full_name") if isinstance(repository, dict) else None


def core_verify_shas(run: dict[str, Any]) -> list[str]:
    """
    Args:
        run: a workflow run as the GitHub REST API returns it.

    Returns:
        The commit of every ``referenced_workflows`` entry that is core's
        verify workflow, whatever ref it was called at.
    """
    referenced = run.get("referenced_workflows")
    workflows = referenced if isinstance(referenced, list) else []
    return [
        str(workflow.get("sha"))
        for workflow in workflows
        if isinstance(workflow, dict)
        and str(workflow.get("path", "")).partition("@")[0] == CORE_VERIFY
    ]


def run_errors(
    run: dict[str, Any], slug: str, commit: str, core_commit: str, url: str
) -> list[str]:
    """
    Args:
        run: the verify run as the GitHub REST API returns it.
        slug: ``<owner>/<repo>`` of the role repository.
        commit: the role commit the run must have verified.
        core_commit: the ``core.commit`` of the role's ``infinito.yml``.
        url: the run URL the registry records.

    Returns:
        One ``run: …`` line per broken property: a run of another workflow
        file, repository, commit or URL, a run that did not succeed, and a
        run whose call of core's verify workflow resolved to another commit
        than *core_commit*, which would let a caller at another ref upload a
        job list of its own making.
    """
    errors: list[str] = []
    path = str(run.get("path", "")).partition("@")[0]
    if path != str(CALLER):
        errors.append(f"run: workflow {path!r} is not the caller {CALLER}")
    errors.extend(
        f"run: {key} {_full_name(run, key)!r} is not {slug}"
        for key in ("repository", "head_repository")
        if _full_name(run, key) != slug
    )
    if run.get("head_sha") != commit:
        errors.append(
            f"run: head_sha {run.get('head_sha')!r} is not the tag commit {commit}"
        )
    if (run.get("status"), run.get("conclusion")) != ("completed", "success"):
        errors.append(
            f"run: {run.get('status')}/{run.get('conclusion')} is no green verify run"
        )
    if run.get("html_url") != url:
        errors.append(f"run: html_url {run.get('html_url')!r} is not {url}")
    shas = core_verify_shas(run)
    if shas != [core_commit]:
        errors.append(
            f"run: {CORE_VERIFY} ran at {shas}, not once at core.commit {core_commit}"
        )
    return errors
