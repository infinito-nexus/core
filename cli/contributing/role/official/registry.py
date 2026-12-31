from __future__ import annotations

import base64
import io
import zipfile
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cli.administration.roles.manifest import STATUSES
from cli.contributing.role.repository.pin import PIN_FILE
from cli.contributing.role.repository.render import CALLER, ROLES_DIR
from cli.contributing.role.submit.entry import (
    VERIFIED,
    Tagged,
    Verified,
    build_entry,
    parse_release,
    slug_of,
)
from cli.contributing.role.submit.run import (
    JOB_LIST_ARTIFACT,
    JOB_LIST_FILE,
    core_verify_shas,
    run_errors,
)
from cli.contributing.role.verify.hashes import sha256
from utils.cache.yaml import dump_yaml_str, load_yaml_any
from utils.github.rest import HTTPError
from utils.roles.custom import MANIFEST_FILE
from utils.roles.mapping import ROLE_FILE_META_MAIN
from utils.update.custom_roles import CustomRolePin, entry_block, newest_release

if TYPE_CHECKING:
    from pathlib import Path

    from cli.contributing.role.submit.entry import Release
    from utils.github.rest import Rest

INCOMPATIBLE = STATUSES[1]
UPDATE_BRANCH = "update/infinito-"
RUNS = "repos/{slug}/actions/workflows/" + CALLER.name + "/runs?{query}"


@dataclass(frozen=True)
class Listed:
    """
    Args:
        role: the role the registry entry is keyed by.
        entry: the entry as the registry holds it.
        slug: ``<owner>/<repo>`` of its repository.
    """

    role: str
    entry: dict[str, Any]
    slug: str


def _registry_text(registry: Path) -> str:
    if not registry.is_file():
        return ""
    return registry.read_text(  # nocheck: cache-read
        encoding="utf-8"
    )


def write_entry(registry: Path, role: str, entry: dict[str, Any]) -> None:
    """
    Args:
        registry: the ``meta/official_roles.yml`` to write.
        role: the role the entry is keyed by.
        entry: the whole entry; it replaces the role's block or is appended.
    """
    block = dump_yaml_str({role: entry}, sort_keys=False)
    text = _registry_text(registry)
    match = entry_block(role).search(text)
    if match is None:
        separator = "" if not text or text.endswith("\n") else "\n"
        rewritten = f"{text}{separator}{block}"
    else:
        rewritten = f"{text[: match.start()]}{block}{text[match.end() :]}"
    registry.write_text(rewritten, encoding="utf-8")


def listed(repo_root: Path) -> list[Listed]:
    """
    Args:
        repo_root: the core checkout holding the registry.

    Returns:
        Every entry whose url names the ``i8-role-<entity>`` repository of
        its role on GitHub; a deprecated ``web-app-cst-*`` entry lives in a
        product repository, so its url never does.
    """
    data = load_yaml_any(str(repo_root / MANIFEST_FILE), default_if_missing={})
    if not isinstance(data, dict):
        return []
    out: list[Listed] = []
    for role, entry in sorted(data.items(), key=lambda item: str(item[0])):
        if not isinstance(entry, dict):
            continue
        slug = slug_of(str(entry.get("url")), str(role))
        if slug is not None:
            out.append(Listed(str(role), entry, slug))
    return out


def _contents(rest: Rest, slug: str, path: str, ref: str) -> str | None:
    try:
        answer = rest.get(f"repos/{slug}/contents/{path}?ref={ref}")
    except HTTPError:
        return None
    if not isinstance(answer, dict) or answer.get("encoding") != "base64":
        return None
    return base64.b64decode(answer["content"]).decode("utf-8")


def _runs(rest: Rest, slug: str, query: str) -> list[dict[str, Any]]:
    answer = rest.get(RUNS.format(slug=slug, query=query))
    runs = answer.get("workflow_runs") if isinstance(answer, dict) else None
    return [run for run in runs if isinstance(run, dict)] if runs else []


class UnreadableError(Exception):
    pass


def http_status(error: HTTPError) -> int | None:
    """
    Args:
        error: a request GitHub refused.

    Returns:
        The status GitHub answered; ``None`` when no answer arrived.
    """
    return None if error.response is None else error.response.status_code


def job_list_sha256(rest: Rest, slug: str, run_id: int) -> str | None:
    """
    Args:
        rest: a client that may download the run's artefacts.
        slug: ``<owner>/<repo>`` of the role repository.
        run_id: the verify run.

    Returns:
        The sha256 of the ``job-list.json`` the run uploaded, or ``None``
        when the run lists no such artefact.

    Raises:
        UnreadableError: the listed artefact cannot be downloaded, because it
            expired or GitHub refused it, or its zip holds no
            ``job-list.json``.
    """
    answer = rest.get(
        f"repos/{slug}/actions/runs/{run_id}/artifacts?name={JOB_LIST_ARTIFACT}"
    )
    artifacts = answer.get("artifacts") if isinstance(answer, dict) else None
    if not artifacts:
        return None
    source = f"the {JOB_LIST_ARTIFACT} artefact of run {run_id} in {slug}"
    try:
        archive = rest.download(artifacts[0]["archive_download_url"])
    except HTTPError as error:
        status = http_status(error)
        raise UnreadableError(f"{source} answered HTTP {status}") from error
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            return sha256(bundle.read(JOB_LIST_FILE))
    except (KeyError, zipfile.BadZipFile) as error:
        raise UnreadableError(f"{source} holds no {JOB_LIST_FILE}") from error


def _remote_release(rest: Rest, item: Listed, tagged: Tagged) -> Release | None:
    pin = _contents(rest, item.slug, PIN_FILE, tagged.commit)
    meta = _contents(
        rest, item.slug, f"{ROLES_DIR}/{item.role}/{ROLE_FILE_META_MAIN}", tagged.commit
    )
    if pin is None or meta is None:
        return None
    release, _ = parse_release(tagged, pin, meta)
    return release


def bump(
    rest: Rest,
    item: Listed,
    tags: dict[str, str],
    core_tags: dict[str, str],
    today: str,
) -> dict[str, Any] | None:
    """
    Args:
        rest: a client reading the role repository.
        item: the registry entry.
        tags: every tag of the role repository with the commit it peels to.
        core_tags: every release tag of core with its commit.
        today: the date the new run is recorded, ``YYYY-MM-DD``.

    Returns:
        The rewritten entry when the role repository carries a newer release
        tag whose green verify run passes every check of the submission
        job, its core pin is a core release and its job list is still
        downloadable; else ``None``, which leaves the entry as it is.

    Raises:
        UnreadableError: the job list of the green run cannot be read.
    """
    entry = item.entry
    pin = CustomRolePin(item.role, entry["url"], entry["version"], entry["commit"])
    update = newest_release(pin, tags)
    if update is None:
        return None
    tagged = Tagged(entry["url"], update.version, update.commit, item.role)
    release = _remote_release(rest, item, tagged)
    if release is None or core_tags.get(release.core.version) != release.core.commit:
        return None
    for run in _runs(rest, item.slug, f"head_sha={update.commit}&status=success"):
        url = str(run.get("html_url"))
        if run_errors(run, item.slug, update.commit, release.core.commit, url):
            continue
        jobs = job_list_sha256(rest, item.slug, int(run["id"]))
        if jobs is not None:
            verified = Verified(url, today, jobs)
            return build_entry(release, entry["maintainer"], verified, entry["bundled"])
    return None


def failed_reverify(
    rest: Rest, item: Listed, core_version: str, core_commit: str
) -> dict[str, Any] | None:
    """
    Args:
        rest: a client reading the role repository.
        item: the registry entry.
        core_version: the newest core release tag.
        core_commit: the commit of that tag.

    Returns:
        The red verify run of the role's update branch for that release when
        the entry is ``verified`` on an older core and the newest completed
        run of that branch called core's verify workflow at *core_commit*
        and failed; else ``None``.
    """
    entry = item.entry
    if entry.get("status") != VERIFIED or entry["infinito"]["commit"] == core_commit:
        return None
    query = f"branch={UPDATE_BRANCH}{core_version}&status=completed&per_page=1"
    for run in _runs(rest, item.slug, query)[:1]:
        if (
            core_verify_shas(run) == [core_commit]
            and run.get("conclusion") != "success"
        ):
            return run
    return None


def incompatible(entry: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        entry: a registry entry.

    Returns:
        The entry with ``status: incompatible``; the role stays listed.
    """
    return {**entry, "status": INCOMPATIBLE}


def issue_title(core_version: str) -> str:
    """
    Args:
        core_version: the core release the role failed on.
    """
    return f"Verify fails on Infinito.Nexus core {core_version}"


def open_issue(rest: Rest, slug: str, core_version: str, run_url: str) -> bool:
    """
    Args:
        rest: a client of the App installation covering *slug*.
        slug: ``<owner>/<repo>`` of the role repository.
        core_version: the core release the role failed on.
        run_url: the red verify run.

    Returns:
        Whether an issue was opened; an open issue of the same title is kept.
    """
    title = issue_title(core_version)
    issues = rest.get(f"repos/{slug}/issues?state=open&per_page=100")
    if any(issue.get("title") == title for issue in issues):
        return False
    rest.post(
        f"repos/{slug}/issues",
        {
            "title": title,
            "body": (
                f"The verify run {run_url} against core {core_version} is red, so "
                f"core lists this role as `{INCOMPATIBLE}` in {MANIFEST_FILE}. "
                "A green verify and a new release tag bring it back to verified."
            ),
        },
    )
    return True
