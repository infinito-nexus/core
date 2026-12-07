from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from urllib.parse import urlencode

from .declaration import ENVIRONMENT

Runner = Callable[..., subprocess.CompletedProcess]

READ_ONLY = {"contents": "read"}


class SetupError(Exception):
    pass


def run_gh(args: list[str], stdin: str | None) -> subprocess.CompletedProcess:
    """
    Args:
        args: the arguments after ``gh``.
        stdin: text passed on standard input, ``None`` for none.

    Returns:
        The completed ``gh`` process with captured output.
    """
    return subprocess.run(
        ["gh", *args], input=stdin, capture_output=True, text=True, check=False
    )


def registration_url(owner: str, organization: bool, name: str, homepage: str) -> str:
    """
    Args:
        owner: the account that owns the private repositories and the App.
        organization: whether ``owner`` is an organization.
        name: the App's name.
        homepage: the App's homepage URL.

    Returns:
        The GitHub page registering a private App with Contents: read only and
        no webhook.
    """
    base = (
        f"https://github.com/organizations/{owner}/settings/apps/new"
        if organization
        else "https://github.com/settings/apps/new"
    )
    query = {
        "name": name,
        "description": "Read-only pull of private custom roles for manual CI runs.",
        "url": homepage,
        "public": "false",
        "webhook_active": "false",
        **READ_ONLY,
    }
    return f"{base}?{urlencode(query)}"


def app_permissions(app: str, gh: Runner) -> dict | None:
    """
    Args:
        app: the App's slug.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        The App's permissions, ``None`` when no such App is visible.

    Raises:
        SetupError: ``gh`` found the App but returned no permissions.
    """
    found = gh(["api", f"/apps/{app}", "--jq", ".permissions"], None)
    if found.returncode != 0:
        return None
    if not found.stdout.strip():
        raise SetupError(f"gh returned no permissions for the {app} App")
    return json.loads(found.stdout)


def installation_problems(
    app: str, repositories: set[str], gh: Runner
) -> list[str] | None:
    """
    Args:
        app: the App's slug.
        repositories: the ``owner/repo`` names the declaration needs.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        One line per way the installations miss exactly the declared
        repositories, empty when they fit, ``None`` when no miss is known but
        the full scope is unproven: a listing failed, or the operator is
        neither the owner account nor an admin of the owning organization;
        every installation reaching all of its account's repositories counts
        as a miss before any listing runs.
    """
    found = gh(
        [
            "api",
            "/user/installations",
            "--paginate",
            "--jq",
            f'.installations[] | select(.app_slug == "{app}") | "\\(.id) \\(.repository_selection)"',
        ],
        None,
    )
    if found.returncode != 0:
        return None
    installations = [line.partition(" ")[::2] for line in found.stdout.splitlines()]
    problems = [
        f"installation {installation} reaches every repository of its account"
        for installation, selection in installations
        if selection != "selected"
    ]
    covered: set[str] = set()
    needed = {name.lower() for name in repositories}
    for installation, selection in installations:
        listed = gh(
            [
                "api",
                f"/user/installations/{installation}/repositories",
                "--paginate",
                "--jq",
                ".repositories[].full_name",
            ],
            None,
        )
        if listed.returncode != 0:
            return problems or None
        names = listed.stdout.split()
        covered |= {name.lower() for name in names}
        if selection == "selected":
            problems += [
                f"installation {installation} also reaches {name}"
                for name in sorted(names)
                if name.lower() not in needed
            ]
    problems += [
        f"not installed on {name}"
        for name in sorted(repositories)
        if name.lower() not in covered
    ]
    return problems or ([] if _sees_every_repository(repositories, gh) else None)


def _sees_every_repository(repositories: set[str], gh: Runner) -> bool:
    owner = next(iter(repositories), "").partition("/")[0]
    login = gh(["api", "/user", "--jq", ".login"], None).stdout.strip()
    if login and login.lower() == owner.lower():
        return True
    role = gh(["api", f"/user/memberships/orgs/{owner}", "--jq", ".role"], None)
    return role.returncode == 0 and role.stdout.strip() == "admin"


def environment_payload(reviewer: int) -> dict:
    """
    Args:
        reviewer: the GitHub user ID whose approval every pulling job waits for.

    Returns:
        The ``custom-roles`` environment: selected branches and one required
        reviewer.
    """
    return {
        "wait_timer": 0,
        "prevent_self_review": False,
        "reviewers": [{"type": "User", "id": reviewer}],
        "deployment_branch_policy": {
            "protected_branches": False,
            "custom_branch_policies": True,
        },
    }


def configure_environment(repo: str, reviewer: int, gh: Runner) -> None:
    """
    Args:
        repo: the ``owner/repo`` whose ``custom-roles`` environment is written.
        reviewer: the GitHub user ID of the required reviewer.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: ``gh`` refused the environment.
    """
    done = gh(
        [
            "api",
            "--method",
            "PUT",
            f"/repos/{repo}/environments/{ENVIRONMENT}",
            "--input",
            "-",
        ],
        json.dumps(environment_payload(reviewer)),
    )
    if done.returncode != 0:
        raise SetupError(f"gh could not write the {ENVIRONMENT} environment of {repo}")


def sync_branch_policies(
    repo: str, patterns: list[str], gh: Runner
) -> tuple[list[str], list[str]]:
    """
    Args:
        repo: the ``owner/repo`` whose environment is written.
        patterns: the branch name patterns allowed to pull; missing ones are added.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        The branch patterns the policy holds beyond *patterns*, left
        untouched, and the tag patterns deleted from it, each as
        ``tag:<pattern>``.

    Raises:
        SetupError: ``gh`` cannot list the policy, refused a pattern or
            refused to delete a tag pattern.
    """
    path = f"/repos/{repo}/environments/{ENVIRONMENT}/deployment-branch-policies"
    listed = gh(
        [
            "api",
            path,
            "--paginate",
            "--jq",
            '.branch_policies[] | "\\(.id) \\(.type // "branch") \\(.name)"',
        ],
        None,
    )
    if listed.returncode != 0:
        raise SetupError(f"gh cannot list the branch policy of {repo}")
    policies = [line.split(" ", 2) for line in listed.stdout.splitlines() if line]
    existing = {name for _, kind, name in policies if kind == "branch"}
    removed = []
    for policy, kind, name in policies:
        if kind == "branch":
            continue
        dropped = gh(
            [
                "api",
                "--method",
                "DELETE",
                f"{path}/{policy}",
            ],
            None,
        )
        if dropped.returncode != 0:
            raise SetupError(f"gh could not delete the tag pattern {name}")
        removed.append(f"tag:{name}")
    for pattern in patterns:
        if pattern in existing:
            continue
        added = gh(
            [
                "api",
                "--method",
                "POST",
                path,
                "-f",
                f"name={pattern}",
                "-f",
                "type=branch",
            ],
            None,
        )
        if added.returncode != 0:
            raise SetupError(f"gh could not allow the branch pattern {pattern}")
    return sorted(existing - set(patterns)), sorted(removed)


def stored_secrets(repo: str, gh: Runner) -> set[str]:
    """
    Args:
        repo: the ``owner/repo`` of the environment.
        gh: runs ``gh`` and returns the completed process.

    Returns:
        The names of the secrets the environment holds.

    Raises:
        SetupError: ``gh`` cannot list them.
    """
    listed = gh(
        [
            "secret",
            "list",
            "--env",
            ENVIRONMENT,
            "--repo",
            repo,
            "--json",
            "name",
            "--jq",
            ".[].name",
        ],
        None,
    )
    if listed.returncode != 0:
        raise SetupError(f"gh cannot list the {ENVIRONMENT} secrets of {repo}")
    return set(listed.stdout.split())


def store_secret(repo: str, name: str, text: str, gh: Runner) -> None:
    """
    Args:
        repo: the ``owner/repo`` of the environment.
        name: the secret name.
        text: the secret value, handed to ``gh secret set`` on stdin.
        gh: runs ``gh`` and returns the completed process.

    Raises:
        SetupError: ``gh`` refused the secret.
    """
    done = gh(["secret", "set", name, "--env", ENVIRONMENT, "--repo", repo], text)
    if done.returncode != 0:
        raise SetupError(f"gh secret set failed for {name}")
