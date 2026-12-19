import base64
import dataclasses
import hmac
import importlib
import json
import re
import syslog
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SHARED_MODULES = ("__init__", "core")
PROVIDERS = tuple(
    sorted(
        path.stem
        for path in Path(__file__).parent.glob("*.py")
        if path.stem not in SHARED_MODULES
    )
)
NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
PRT_KEY = re.compile(r"""^\s*(?:-\s*)?["']?pull_request_target["']?\s*:?\s*$""")
PRT_INLINE = re.compile(r"""^\s*["']?on["']?\s*:.*\bpull_request_target\b""")
UNSUPPORTED = object()
MAX_COMMITS = 50
ZERO_SHA = "0" * 40
BRANCH_PREFIX = "refs/heads/"
NO_VERIFICATION = "no verification data"


class CheckError(Exception):
    pass


def provider(name):
    """
    Args:
        name: one of PROVIDERS, the adapter modules deployed next to this one.

    Returns:
        The adapter module of the git provider.

    Raises:
        CheckError: the name is not a known provider.
    """
    if name not in PROVIDERS:
        raise CheckError(f"unknown git provider {name!r}")
    return importlib.import_module(f"git_forge.{name}")


def allowed_url(url, plain_http_host):
    """
    Args:
        url: the URL, configured or taken from a Link header.
        plain_http_host: the host of a test's API stub that may be reached over plain http; None in production, where only https is opened.

    Returns:
        Whether the URL may be opened: https, or plain http only to the one host a test named.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return True
    return (
        parts.scheme == "http"
        and plain_http_host is not None
        and parts.hostname == plain_http_host
    )


def first_header(headers, names):
    """
    Args:
        headers: the response or request headers, None when there were none.
        names: the header names to try, in order.

    Returns:
        The first of the headers that is set and not empty, "" when none is.
    """
    return next((headers[name] for name in names if headers and headers.get(name)), "")


def is_rate_limit(status, message, headers):
    remaining = first_header(headers, ("X-RateLimit-Remaining", "RateLimit-Remaining"))
    return status == 429 or (
        status == 403 and (remaining == "0" or "rate limit" in message.lower())
    )


def failure_reason(status, body, headers):
    """
    Args:
        status: the HTTP status.
        body: the response body.
        headers: the response headers, None when there were none.

    Returns:
        Why an API call failed, naming the rate limit when it is the cause.
    """
    try:
        message = str(json.loads(body).get("message", ""))
    except (ValueError, AttributeError):
        message = ""
    if is_rate_limit(status, message, headers):
        reset = first_header(headers, ("X-RateLimit-Reset", "RateLimit-Reset"))
        when = f"resets at epoch {reset}" if reset else "reset time not reported"
        return f"HTTP {status}: rate limit exceeded, {when}"
    return f"HTTP {status}: {message}" if message else f"HTTP {status}: no message"


def read_token(path):
    """
    Args:
        path: the token file.

    Returns:
        The token stored in the file, without surrounding whitespace.
    """
    return Path(path).read_text(encoding="utf-8").strip()


def emit(tag, events, kind_key):
    """
    Args:
        tag: the syslog identifier the Wazuh agent collects; each event is logged under it as one JSON line and printed.
        events: the event dicts, in order.
        kind_key: the key whose value ``run`` marks the run summary, logged as info; every other event is a warning.
    """
    syslog.openlog(ident=tag, facility=syslog.LOG_DAEMON)
    for event in events:
        line = json.dumps(event)
        syslog.syslog(
            syslog.LOG_INFO if event[kind_key] == "run" else syslog.LOG_WARNING, line
        )
        print(line)


@dataclasses.dataclass
class Api:
    """
    Attributes:
        base_url: the API base URL of a read-only JSON REST API.
        token: the read-only token; empty when none is configured.
        timeout: seconds per request.
        headers: the request headers the provider's adapter builds, including its authorization.
        plain_http_host: see ``allowed_url``; None in production.

    Raises:
        ValueError: the base URL may not be opened.
    """

    base_url: str
    token: str = dataclasses.field(repr=False)
    timeout: float
    headers: dict = dataclasses.field(repr=False)
    plain_http_host: str | None

    def __post_init__(self):
        if not allowed_url(self.base_url, self.plain_http_host):
            raise ValueError(f"refusing API URL {self.base_url}: https is required")
        self.base_url = self.base_url.rstrip("/")

    def _open(self, url):
        if not allowed_url(url, self.plain_http_host):
            raise CheckError(f"refusing to open {url}: not https")
        request = urllib.request.Request(url, headers=self.headers)  # noqa: S310 - allowed_url admits only https, or http to the stub host a test named
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - scheme checked by allowed_url
                return response.status, response.read(), response.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers
        except urllib.error.URLError as error:
            raise CheckError(f"API unreachable: {error.reason}") from error
        except OSError as error:
            raise CheckError(f"API unreachable: {error}") from error

    def _get(self, url, missing_ok):
        status, body, headers = self._open(url)
        if status == 404 and missing_ok:
            return None, headers
        if status != 200:
            raise CheckError(failure_reason(status, body, headers))
        if not body:
            return None, headers
        try:
            return json.loads(body), headers
        except ValueError as error:
            raise CheckError(f"HTTP {status}: not JSON") from error

    def get(self, path, missing_ok=False):
        return self._get(self.base_url + path, missing_ok)[0]

    def get_all(self, path):
        items = []
        url = self.base_url + path
        while url:
            page, headers = self._get(url, False)
            if not isinstance(page, list):
                raise CheckError(f"{path}: expected a list")
            items.extend(page)
            match = NEXT_LINK.search(first_header(headers, ("Link",)))
            url = match.group(1) if match else None
        return items


def uses_pull_request_target(workflow):
    """
    Args:
        workflow: the workflow file's text.

    Returns:
        Whether the workflow file is triggered by pull_request_target.
    """
    for line in workflow.splitlines():
        code = line.split("#", 1)[0].rstrip()
        if PRT_KEY.match(code) or PRT_INLINE.match(code):
            return True
    return False


def workflows_on_pull_request_target(api, scope, branch, directories):
    """
    Args:
        api: the client; GitHub and Gitea serve the same contents API shape.
        scope: ``owner/repo``.
        branch: the default branch.
        directories: the workflow directories the provider reads, in order.

    Returns:
        The workflow files on the branch that run on pull_request_target.
    """
    ref = urllib.parse.quote(branch, safe="")
    paths = []
    for directory in directories:
        entries = api.get(
            f"/repos/{scope}/contents/{directory}?ref={ref}", missing_ok=True
        )
        for entry in entries or []:
            if entry.get("type") != "file" or not entry["name"].endswith(
                (".yml", ".yaml")
            ):
                continue
            content = api.get(
                f"/repos/{scope}/contents/{urllib.parse.quote(entry['path'])}?ref={ref}"
            )
            text = base64.b64decode(content.get("content") or "")
            if uses_pull_request_target(text.decode("utf-8", "replace")):
                paths.append(entry["path"])
    return paths


def flag(value):
    return "true" if value else "false"


def count(value):
    """
    Args:
        value: a count from an API response; None or absent means none is required.

    Returns:
        The count as an int, 0 when the response carries none.
    """
    return int(value) if value else 0


def signature_matches(expected, received):
    return hmac.compare_digest(expected.encode(), received.encode())


def payload_text(payload, *keys):
    """
    Args:
        payload: a decoded JSON object.
        keys: the path of nested keys to read.

    Returns:
        The value at the path as a string, "" when any step is missing or empty.
    """
    value = payload
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return str(value or "")


def payload_default_branch(payload):
    return payload_text(payload, "repository", "default_branch")


def api_default_branch(api, scope):
    return api.get(f"/repos/{scope}")["default_branch"]


def commit_signature(commit):
    """
    Args:
        commit: the commit object of a GitHub-style commit API, None when there is none.

    Returns:
        Whether the provider verified the commit's signature, and the reason it gives.
    """
    verification = ((commit or {}).get("commit") or {}).get("verification") or {}
    reason = payload_text(verification, "reason")
    return verification.get("verified") is True, reason or NO_VERIFICATION


def deploy_keys(keys):
    return [
        {"id": key["id"], "title": key["title"], "read_only": key["read_only"]}
        for key in keys
    ]


def workflow_paths(commits, prefixes):
    """
    Args:
        commits: the push payload's commits, each with added, modified and removed path lists.
        prefixes: the paths, or path prefixes, the provider runs CI workflows from.

    Returns:
        The CI workflow files the push added, changed or removed, comma-joined and sorted.
    """
    paths = set()
    for commit in commits or []:
        for key in ("added", "modified", "removed"):
            paths.update(
                path for path in commit.get(key) or [] if path.startswith(prefixes)
            )
    return ",".join(sorted(paths))


def pushed_commits(payload):
    """
    Args:
        payload: the push payload; a commit marked ``distinct: false`` was already on another branch, and ``after``, the branch head after the push, is checked when it lists no commit.

    Returns:
        The SHAs the push brought to the branch, or None when the payload lists too many to check.
    """
    shas = [
        str(commit["id"])
        for commit in payload.get("commits") or []
        if commit.get("distinct") is not False and commit.get("id")
    ]
    if len(shas) > MAX_COMMITS:
        return None
    after = payload.get("after")
    if not shas and after and after != ZERO_SHA:
        shas = [str(after)]
    return shas


def on_default_branch(ref, default_branch):
    return flag(bool(default_branch) and ref == BRANCH_PREFIX + default_branch)


def push_record(payload, default_branch, forced, prefixes):
    """
    Args:
        payload: the push payload; every provider names its ``ref``, ``before``, ``after`` (all zeros for a deleted branch) and ``commits`` alike.
        default_branch: the repository's default branch, empty when the payload has none.
        forced: ``true``, ``false``, or ``unsupported`` when the provider does not report force pushes.
        prefixes: the provider's workflow paths.

    Returns:
        The shared fields of the push, whichever provider sent it.
    """
    ref = payload_text(payload, "ref")
    before = payload_text(payload, "before")
    after = payload_text(payload, "after")
    return {
        "gh_ref": ref,
        "gh_default_branch": default_branch,
        "gh_on_default_branch": on_default_branch(ref, default_branch),
        "gh_forced": forced,
        "gh_deleted": flag(after == ZERO_SHA),
        "gh_created": flag(before == ZERO_SHA),
        "gh_before": before,
        "gh_after": after,
        "gh_workflow_paths": workflow_paths(payload.get("commits"), prefixes),
    }


def delete_record(payload):
    """
    Args:
        payload: a GitHub-style ``delete`` payload; only a deleted branch has a ref.

    Returns:
        The shared fields of the deleted ref.
    """
    branch = payload_default_branch(payload)
    ref = (
        BRANCH_PREFIX + payload_text(payload, "ref")
        if payload.get("ref_type") == "branch"
        else ""
    )
    return {
        "gh_ref": ref,
        "gh_default_branch": branch,
        "gh_on_default_branch": on_default_branch(ref, branch),
        "gh_deleted": "true",
    }


def repository_record(name, event, payload):
    """
    Args:
        name: the provider.
        event: the shared event name.
        payload: a GitHub-style payload naming its repository and sender.

    Returns:
        The fields every delivery of the provider logs.
    """
    return {
        "gh_provider": name,
        "gh_event": event,
        "gh_action": payload_text(payload, "action"),
        "gh_repo": payload_text(payload, "repository", "full_name"),
        "gh_sender": payload_text(payload, "sender", "login"),
    }


def webhook_record(base, event_fields, event, payload):
    """
    Args:
        base: the fields every delivery logs.
        event_fields: event name to the function returning that event's own fields from the payload.
        event: the shared event name.
        payload: the decoded JSON body.

    Returns:
        A flat dict of strings; keys start with ``gh_`` so they never collide with Wazuh's static fields.
    """
    if event not in event_fields:
        return base
    return {**base, **event_fields[event](payload)}


def webhook_delivery(adapter, headers):
    return first_header(headers, adapter.DELIVERY_HEADERS)


def webhook_event(adapter, headers):
    """
    Args:
        adapter: the provider's adapter; its ``EVENTS`` maps a header value to a shared event name.
        headers: the request headers.

    Returns:
        The shared event name, any unmapped header value lower-cased with its `` Hook`` suffix dropped.
    """
    name = first_header(headers, (adapter.EVENT_HEADER,))
    if name in adapter.EVENTS:
        return adapter.EVENTS[name]
    return name.lower().replace(" hook", "").replace(" ", "_")


def repository_path(url, host):
    """
    Args:
        url: the remote URL, https, scp-like or ssh.
        host: the provider's git host, e.g. ``github.com``.

    Returns:
        The ``owner/name`` path of the git remote on the given host, None when the remote is elsewhere.
    """
    pattern = re.compile(
        rf"^(?:https://(?:[^@/]+@)?{re.escape(host)}/|git@{re.escape(host)}:|ssh://git@{re.escape(host)}(?::\d+)?/)(.+?)(?:\.git)?/?$"
    )
    match = pattern.match(url.strip())
    return match.group(1) if match and "/" in match.group(1) else None
