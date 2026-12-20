import base64
import binascii
import hashlib
import hmac
import urllib.parse

from git_forge import core
from git_forge.core import (
    UNSUPPORTED,
    Api,
    count,
    payload_text,
    signature_matches,
)

NAME = "gitlab"
SIGNING_PREFIX = "whsec_"
MAX_SKEW_SECONDS = 300
WORKFLOW_PREFIXES = (".gitlab-ci.yml", ".gitlab/ci/")
DELIVERY_HEADERS = ("webhook-id", "Idempotency-Key")
EVENT_HEADER = "X-Gitlab-Event"
EVENTS = {"Push Hook": "push", "Member Hook": "organization"}
MEMBER_ACTIONS = {
    "user_add_to_group": "member_added",
    "user_update_for_group": "member_added",
}
UNSUPPORTED_WEBHOOK_FIELDS = (
    "push.forced",
    "branch_protection_rule",
    "repository_ruleset",
    "member",
    "deploy_key",
    "secret_scanning_alert",
    "dependabot_alert",
)
OWNER_ACCESS = 50
ACCESS_LEVELS = {
    10: "guest",
    20: "reporter",
    30: "developer",
    40: "maintainer",
    OWNER_ACCESS: "owner",
}


def client(api_url, token, timeout, user_agent, plain_http_host):
    return Api(
        api_url,
        token,
        timeout,
        {
            "Accept": "application/json",
            "PRIVATE-TOKEN": token,
            "User-Agent": user_agent,
        },
        plain_http_host,
    )


def project(repo):
    return urllib.parse.quote(repo, safe="")


def repository(remote, api_url):
    """
    Args:
        remote: the checkout's origin URL.
        api_url: the API base URL, e.g. ``https://gitlab.example.org/api/v4``; its host is the git host.

    Returns:
        The ``group/name`` path of a remote on the GitLab host that serves the API, None for any other host.
    """
    return core.repository_path(remote, urllib.parse.urlsplit(api_url).hostname or "")


def commit_verification(api, repo, sha):
    """
    Args:
        api: the client.
        repo: ``group/name``.
        sha: the commit.

    Returns:
        Whether GitLab verified the commit's signature, and the status it reports.
    """
    signature = api.get(
        f"/projects/{project(repo)}/repository/commits/{sha}/signature",
        missing_ok=True,
    )
    if signature is None:
        return False, "unsigned"
    status = payload_text(signature, "verification_status")
    return status == "verified", status or core.NO_VERIFICATION


def default_branch(api, scope):
    return api.get(f"/projects/{project(scope)}")["default_branch"]


def owners(api, org):
    return sorted(
        member["username"]
        for member in api.get_all(f"/groups/{project(org)}/members?per_page=100")
        if member.get("access_level") == OWNER_ACCESS
    )


def protection(protected, approvals):
    """
    Args:
        protected: the default branch's protected-branch entry, None when it is unprotected.
        approvals: the project's merge request approval settings, None where the edition has none.

    Returns:
        The default branch's protection in the shared field names.
    """
    protected = protected or {}
    return {
        "required_signatures": UNSUPPORTED,
        "required_approving_review_count": count(
            approvals.get("approvals_before_merge")
        )
        if approvals
        else UNSUPPORTED,
        "require_code_owner_review": bool(
            protected.get("code_owner_approval_required")
        ),
        "dismiss_stale_reviews": bool(approvals.get("reset_approvals_on_push"))
        if approvals
        else UNSUPPORTED,
        "force_push_blocked": bool(protected) and not protected.get("allow_force_push"),
        "deletion_blocked": bool(protected),
    }


def access_level(level):
    return ACCESS_LEVELS[level] if level in ACCESS_LEVELS else str(level)


def collectors(api, scope, branch):
    """
    Args:
        api: the client.
        scope: ``group/project``.
        branch: the project's default branch.

    Returns:
        The expected-file key to a function reading its current value, or UNSUPPORTED where GitLab has no such setting.
    """
    project_id = project(scope)
    return {
        "branch_protection": lambda: protection(
            api.get(
                f"/projects/{project_id}/protected_branches/{urllib.parse.quote(branch, safe='')}",
                missing_ok=True,
            ),
            api.get(f"/projects/{project_id}/approvals", missing_ok=True),
        ),
        "collaborators": lambda: {
            member["username"]: access_level(member["access_level"])
            for member in api.get_all(f"/projects/{project_id}/members?per_page=100")
        },
        "deploy_keys": lambda: [
            {
                "id": key["id"],
                "title": key["title"],
                "read_only": not key.get("can_push"),
            }
            for key in api.get_all(f"/projects/{project_id}/deploy_keys?per_page=100")
        ],
        "actions": UNSUPPORTED,
        "pull_request_target": UNSUPPORTED,
        "open_secret_scanning_alerts": UNSUPPORTED,
        "open_dependabot_alerts": UNSUPPORTED,
    }


def signing_key(secret):
    """
    Args:
        secret: the signing token as GitLab shows it, base64 behind the ``whsec_`` prefix.

    Returns:
        The HMAC key of the signing token, empty when it does not decode.
    """
    try:
        return base64.b64decode(secret.removeprefix(SIGNING_PREFIX), validate=True)
    except (binascii.Error, ValueError):
        return b""


def expected_signature(key, message_id, timestamp, body):
    signed = f"{message_id}.{timestamp}.".encode() + body
    return (
        "v1,"
        + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    )


def webhook_verify(headers, body, secret, now):
    """
    Args:
        headers: the request headers.
        body: the raw request body.
        secret: the webhook's signing token; a delivery with only the plain X-Gitlab-Token is refused.
        now: the current time, so a delivery signed too long ago counts as a replay.

    Returns:
        Why the delivery's webhook-signature does not hold, None when it does.
    """
    header = core.first_header(headers, ("webhook-signature",))
    message_id = core.first_header(headers, ("webhook-id",))
    timestamp = core.first_header(headers, ("webhook-timestamp",))
    if not header:
        return "unsigned"
    key = signing_key(secret)
    if not (key and message_id and timestamp.isdigit()):
        return "signature"
    expected = expected_signature(key, message_id, timestamp, body)
    if not any(signature_matches(expected, part) for part in header.split()):
        return "signature"
    if abs(now - int(timestamp)) > MAX_SKEW_SECONDS:
        return "replay"
    return None


def payload_default_branch(payload):
    return payload_text(payload, "project", "default_branch")


def member_fields(payload):
    action = payload_text(payload, "event_name")
    if action in MEMBER_ACTIONS:
        action = MEMBER_ACTIONS[action]
    return {
        "gh_action": action,
        "gh_repo": payload_text(payload, "group_path"),
        "gh_member": payload_text(payload, "user_username"),
        "gh_permission": payload_text(payload, "group_access").lower(),
    }


EVENT_FIELDS = {
    "push": lambda payload: core.push_record(
        payload, payload_default_branch(payload), "unsupported", WORKFLOW_PREFIXES
    ),
    "organization": member_fields,
}


def webhook_record(event, payload):
    """
    Args:
        event: the shared event name derived from X-Gitlab-Event.
        payload: the decoded JSON body.

    Returns:
        The shared, allowlisted fields of the delivery.
    """
    base = {
        "gh_provider": NAME,
        "gh_event": event,
        "gh_action": "",
        "gh_repo": payload_text(payload, "project", "path_with_namespace"),
        "gh_sender": payload_text(payload, "user_username"),
    }
    return core.webhook_record(base, EVENT_FIELDS, event, payload)


def merged_into(api, repo, sha, branch):
    """
    Args:
        api: the client.
        repo: ``group/project``.
        sha: the commit.
        branch: the project's default branch.

    Returns:
        Whether a merged merge request into the branch contains the commit.
    """
    return any(
        request.get("state") == "merged" and request.get("target_branch") == branch
        for request in api.get_all(
            f"/projects/{project(repo)}/repository/commits/{sha}/merge_requests"
        )
    )
