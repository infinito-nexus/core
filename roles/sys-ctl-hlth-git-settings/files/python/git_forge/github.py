import hashlib
import hmac
import urllib.parse

from git_forge import core
from git_forge.core import (
    Api,
    count,
    flag,
    payload_default_branch,
    payload_text,
    signature_matches,
)

NAME = "github"
API_VERSION = "2022-11-28"
GIT_HOST = "github.com"
WORKFLOW_DIRS = (".github/workflows",)
WORKFLOW_PREFIXES = (".github/workflows/",)
UNSUPPORTED_WEBHOOK_FIELDS = ()
DELIVERY_HEADERS = ("X-GitHub-Delivery",)
EVENT_HEADER = "X-GitHub-Event"
EVENTS = {}

default_branch = core.api_default_branch


def client(api_url, token, timeout, user_agent, plain_http_host):
    return Api(
        api_url,
        token,
        timeout,
        {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": user_agent,
            "X-GitHub-Api-Version": API_VERSION,
        },
        plain_http_host,
    )


def repository(remote, api_url):
    """
    Args:
        remote: the checkout's origin URL.
        api_url: unused; GitHub's git host is fixed.

    Returns:
        ``owner/name`` of a github.com remote, None for any other host.
    """
    return core.repository_path(remote, GIT_HOST)


def commit_verification(api, repo, sha):
    return core.commit_signature(api.get(f"/repos/{repo}/commits/{sha}"))


def owners(api, org):
    return sorted(
        member["login"]
        for member in api.get_all(f"/orgs/{org}/members?role=admin&per_page=100")
    )


def effective_protection(classic, rules):
    """
    Args:
        classic: the classic branch protection, None when the branch has none.
        rules: the rules every active ruleset applies to the branch.

    Returns:
        The default branch's protection as classic protection and rulesets enforce it together.
    """
    classic = classic or {}
    by_type = {rule.get("type"): rule.get("parameters") or {} for rule in rules}
    reviews = classic.get("required_pull_request_reviews") or {}
    ruleset = by_type.get("pull_request") or {}

    def enabled(key):
        return bool((classic.get(key) or {}).get("enabled"))

    def blocked(classic_key, rule_type):
        return (bool(classic) and not enabled(classic_key)) or rule_type in by_type

    return {
        "required_signatures": enabled("required_signatures")
        or "required_signatures" in by_type,
        "required_approving_review_count": max(
            count(reviews.get("required_approving_review_count")),
            count(ruleset.get("required_approving_review_count")),
        ),
        "require_code_owner_review": any(
            (
                reviews.get("require_code_owner_reviews"),
                ruleset.get("require_code_owner_review"),
            )
        ),
        "dismiss_stale_reviews": any(
            (
                reviews.get("dismiss_stale_reviews"),
                ruleset.get("dismiss_stale_reviews_on_push"),
            )
        ),
        "force_push_blocked": blocked("allow_force_pushes", "non_fast_forward"),
        "deletion_blocked": blocked("allow_deletions", "deletion"),
    }


def collectors(api, scope, branch):
    """
    Args:
        api: the client.
        scope: ``org/repo``.
        branch: the repository's default branch.

    Returns:
        The expected-file key to a function reading its current value, in expected-file order.
    """
    quoted = urllib.parse.quote(branch, safe="")
    return {
        "branch_protection": lambda: effective_protection(
            api.get(f"/repos/{scope}/branches/{quoted}/protection", missing_ok=True),
            api.get_all(f"/repos/{scope}/rules/branches/{quoted}?per_page=100"),
        ),
        "collaborators": lambda: {
            user["login"]: user["role_name"]
            for user in api.get_all(
                f"/repos/{scope}/collaborators?affiliation=direct&per_page=100"
            )
        },
        "deploy_keys": lambda: core.deploy_keys(
            api.get_all(f"/repos/{scope}/keys?per_page=100")
        ),
        "actions": lambda: {
            key: value
            for key, value in {
                **api.get(f"/repos/{scope}/actions/permissions"),
                **api.get(f"/repos/{scope}/actions/permissions/workflow"),
            }.items()
            if not key.endswith("_url")
        },
        "pull_request_target": lambda: core.workflows_on_pull_request_target(
            api, scope, branch, WORKFLOW_DIRS
        ),
        "open_secret_scanning_alerts": lambda: len(
            api.get_all(
                f"/repos/{scope}/secret-scanning/alerts?state=open&per_page=100"
            )
        ),
        "open_dependabot_alerts": lambda: len(
            api.get_all(f"/repos/{scope}/dependabot/alerts?state=open&per_page=100")
        ),
    }


def webhook_verify(headers, body, secret, now):
    """
    Args:
        headers: the request headers.
        body: the raw request body.
        secret: the shared webhook secret.
        now: the current time; unused, GitHub signs no timestamp.

    Returns:
        Why the delivery's X-Hub-Signature-256 does not hold, None when it does.
    """
    header = headers.get("X-Hub-Signature-256")
    if not header:
        return "unsigned"
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not header.startswith("sha256=") or not signature_matches(expected, header):
        return "signature"
    return None


def push_fields(payload):
    return {
        **core.push_record(
            payload,
            payload_default_branch(payload),
            flag(payload.get("forced")),
            WORKFLOW_PREFIXES,
        ),
        "gh_deleted": flag(payload.get("deleted")),
        "gh_created": flag(payload.get("created")),
    }


EVENT_FIELDS = {
    "push": push_fields,
    "delete": core.delete_record,
    "branch_protection_rule": lambda payload: {
        "gh_rule_name": payload_text(payload, "rule", "name"),
    },
    "repository_ruleset": lambda payload: {
        "gh_rule_name": payload_text(payload, "repository_ruleset", "name"),
        "gh_enforcement": payload_text(payload, "repository_ruleset", "enforcement"),
    },
    "member": lambda payload: {
        "gh_member": payload_text(payload, "member", "login"),
        "gh_permission": payload_text(payload, "changes", "permission", "to"),
    },
    "organization": lambda payload: {
        "gh_member": payload_text(payload, "membership", "user", "login"),
        "gh_permission": payload_text(payload, "membership", "role"),
    },
    "deploy_key": lambda payload: {
        "gh_key_title": payload_text(payload, "key", "title"),
        "gh_key_read_only": flag(payload_text(payload, "key", "read_only")),
    },
    "secret_scanning_alert": lambda payload: {
        "gh_alert_number": payload_text(payload, "alert", "number"),
        "gh_secret_type": payload_text(payload, "alert", "secret_type"),
        "gh_url": payload_text(payload, "alert", "html_url"),
    },
    "dependabot_alert": lambda payload: {
        "gh_alert_number": payload_text(payload, "alert", "number"),
        "gh_severity": payload_text(
            payload, "alert", "security_advisory", "severity"
        ).lower(),
        "gh_package": payload_text(payload, "alert", "dependency", "package", "name"),
        "gh_url": payload_text(payload, "alert", "html_url"),
    },
}


def webhook_record(event, payload):
    """
    Args:
        event: the X-GitHub-Event header.
        payload: the decoded JSON body; for an organization webhook it can come from any repository of the organization.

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
        Whether a merged pull request into the branch lists the commit.
    """
    return any(
        pull.get("merged_at") and (pull.get("base") or {}).get("ref") == branch
        for pull in api.get(f"/repos/{repo}/commits/{sha}/pulls") or []
    )
