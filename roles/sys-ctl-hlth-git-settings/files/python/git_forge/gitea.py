import hashlib
import hmac
import urllib.parse

from git_forge import core
from git_forge.core import (
    UNSUPPORTED,
    Api,
    CheckError,
    count,
    payload_default_branch,
    signature_matches,
)

NAME = "gitea"
OWNERS_TEAM = "Owners"
WORKFLOW_DIRS = (".gitea/workflows", ".github/workflows")
WORKFLOW_PREFIXES = (".gitea/workflows/", ".github/workflows/")
UNSUPPORTED_WEBHOOK_FIELDS = (
    "push.forced",
    "branch_protection_rule",
    "repository_ruleset",
    "member",
    "organization",
    "deploy_key",
    "secret_scanning_alert",
    "dependabot_alert",
)
DELIVERY_HEADERS = ("X-Gitea-Delivery",)
EVENT_HEADER = "X-Gitea-Event"
EVENTS = {}
UNPROTECTED = {
    "required_signatures": False,
    "required_approving_review_count": 0,
    "require_code_owner_review": UNSUPPORTED,
    "dismiss_stale_reviews": False,
    "force_push_blocked": False,
    "deletion_blocked": False,
}

default_branch = core.api_default_branch


def client(api_url, token, timeout, user_agent, plain_http_host):
    return Api(
        api_url,
        token,
        timeout,
        {
            "Accept": "application/json",
            "Authorization": f"token {token}",
            "User-Agent": user_agent,
        },
        plain_http_host,
    )


def repository(remote, api_url):
    """
    Args:
        remote: the checkout's origin URL.
        api_url: the API base URL, e.g. ``https://git.example.org/api/v1``; its host is the git host.

    Returns:
        ``owner/name`` of a remote on the Gitea host that serves the API, None for any other host.
    """
    return core.repository_path(remote, urllib.parse.urlsplit(api_url).hostname or "")


def commit_verification(api, repo, sha):
    return core.commit_signature(api.get(f"/repos/{repo}/git/commits/{sha}"))


def owners(api, org):
    """
    Args:
        api: the client.
        org: the organization.

    Returns:
        The members of the organization's Owners team, Gitea's equivalent of organization admins.

    Raises:
        CheckError: the organization has no Owners team.
    """
    team = next(
        (
            team
            for team in api.get_all(f"/orgs/{org}/teams?limit=50")
            if team.get("name") == OWNERS_TEAM
        ),
        None,
    )
    if team is None:
        raise CheckError(f"{org} has no {OWNERS_TEAM} team")
    return sorted(
        member["login"]
        for member in api.get_all(f"/teams/{team['id']}/members?limit=50")
    )


def protection(rules, branch):
    """
    Args:
        rules: Gitea's branch protection rules of the repository.
        branch: the default branch.

    Returns:
        The default branch's protection in the shared field names.
    """
    rule = next(
        (r for r in rules if (r.get("rule_name") or r.get("branch_name")) == branch),
        None,
    )
    if rule is None:
        return dict(UNPROTECTED)
    return {
        "required_signatures": bool(rule.get("require_signed_commits")),
        "required_approving_review_count": count(rule.get("required_approvals")),
        "require_code_owner_review": UNSUPPORTED,
        "dismiss_stale_reviews": bool(rule.get("dismiss_stale_approvals")),
        "force_push_blocked": not rule.get("enable_force_push"),
        "deletion_blocked": True,
    }


def collaborators(api, scope):
    return {
        user["login"]: api.get(
            f"/repos/{scope}/collaborators/{urllib.parse.quote(user['login'])}/permission"
        )["permission"]
        for user in api.get_all(f"/repos/{scope}/collaborators?limit=50")
    }


def collectors(api, scope, branch):
    """
    Args:
        api: the client.
        scope: ``org/repo``.
        branch: the repository's default branch.

    Returns:
        The expected-file key to a function reading its current value, or UNSUPPORTED where Gitea has no such setting.
    """
    return {
        "branch_protection": lambda: protection(
            api.get_all(f"/repos/{scope}/branch_protections"), branch
        ),
        "collaborators": lambda: collaborators(api, scope),
        "deploy_keys": lambda: core.deploy_keys(
            api.get_all(f"/repos/{scope}/keys?limit=50")
        ),
        "actions": UNSUPPORTED,
        "pull_request_target": lambda: core.workflows_on_pull_request_target(
            api, scope, branch, WORKFLOW_DIRS
        ),
        "open_secret_scanning_alerts": UNSUPPORTED,
        "open_dependabot_alerts": UNSUPPORTED,
    }


def webhook_verify(headers, body, secret, now):
    """
    Args:
        headers: the request headers.
        body: the raw request body.
        secret: the shared webhook secret.
        now: the current time; unused, Gitea signs no timestamp.

    Returns:
        Why the delivery's X-Gitea-Signature does not hold, None when it does.
    """
    header = headers.get("X-Gitea-Signature") or ""
    if not header:
        return "unsigned"
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return None if signature_matches(expected, header) else "signature"


EVENT_FIELDS = {
    "push": lambda payload: core.push_record(
        payload, payload_default_branch(payload), "unsupported", WORKFLOW_PREFIXES
    ),
    "delete": core.delete_record,
}


def webhook_record(event, payload):
    """
    Args:
        event: the X-Gitea-Event header.
        payload: the decoded JSON body.

    Returns:
        The shared, allowlisted fields of the delivery.
    """
    return core.webhook_record(
        core.repository_record(NAME, event, payload), EVENT_FIELDS, event, payload
    )


def merged_into(api, repo, sha, branch):
    """
    Args:
        api: the client.
        repo: ``owner/name``.
        sha: the commit.
        branch: the repository's default branch.

    Returns:
        Whether the pull request Gitea reports for the commit was merged into the branch.
    """
    pull = api.get(f"/repos/{repo}/commits/{sha}/pull", missing_ok=True) or {}
    return bool(pull.get("merged")) and (pull.get("base") or {}).get("ref") == branch
