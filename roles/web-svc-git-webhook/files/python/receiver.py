"""
Environment:
    WEBHOOK_PROVIDERS     JSON: path to {provider, secret, api_url, token}; a provider without a secret is not served
    WEBHOOK_PORT          port to listen on
    WEBHOOK_MAX_BYTES     largest body accepted; a larger one is refused unread
    WEBHOOK_STATE_DB      SQLite file of the delivery IDs and body digests already accepted
    WEBHOOK_STATEMENTS    SQL file of the replay store's named statements
    WEBHOOK_REPLAY_DAYS   days a delivery ID and body digest are remembered
    WEBHOOK_API_TIMEOUT   seconds one API request of the direct-push check may take
    WEBHOOK_PR_ATTEMPTS   lookups per commit before a push counts as direct
    WEBHOOK_PR_DELAY      seconds between two lookups
    WEBHOOK_PR_QUEUE      pushes waiting for the direct-push check; one beyond it is logged as an error, not checked
"""

import hashlib
import ipaddress
import json
import os
import queue
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from git_forge.core import (
    CheckError,
    provider,
    pushed_commits,
    webhook_delivery,
    webhook_event,
)
from replay_store import DeliveryStore, load_statements

LOG_LOCK = threading.Lock()
MAX_LOGGED_PATH = 200
MAX_DISCARD = 16 * 1024 * 1024
DISCARD_CHUNK = 64 * 1024
MAX_DELIVERY_ID = 64
HEALTH_PATHS = ("/", "/healthz")
USER_AGENT = "infinito-git-webhook"


class RefusedError(Exception):
    """
    Args:
        status: the HTTP status the delivery is refused with.
        reason: the logged reason.
    """

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def request_path(raw_path):
    return raw_path.split("?", 1)[0]


def logged_path(raw_path, known):
    """
    Args:
        raw_path: the request target, possibly with a query string.
        known: paths the receiver serves; they are logged whole.

    Returns:
        A known path as is; any other path decoded and cut after its first segment, so a token
        further down a URL, or in the query string, never reaches the log.
    """
    path = request_path(raw_path)
    if path in known:
        return path
    segments = path.lstrip("/").split("/", 1)
    first = urllib.parse.unquote(segments[0])[:MAX_LOGGED_PATH]
    return f"/{first}/..." if len(segments) > 1 else f"/{first}"


def emit(record):
    with LOG_LOCK:
        sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
        sys.stdout.flush()


def default_gateway(route_table):
    """
    Args:
        route_table: the content of /proc/net/route.

    Returns:
        The IPv4 default gateway, None when there is none.
    """
    for fields in (line.split() for line in route_table.splitlines()[1:]):
        if len(fields) > 2 and fields[1] == "00000000":
            return str(ipaddress.IPv4Address(int(fields[2], 16).to_bytes(4, "little")))
    return None


def client_ip(peer, real_ip, trusted_proxy):
    """
    Args:
        peer: the direct peer address.
        real_ip: the X-Real-IP header, None when absent.
        trusted_proxy: the address the front proxy connects from, None when unknown.

    Returns:
        The client address to log: X-Real-IP only from the front proxy, otherwise the direct peer.
    """
    if trusted_proxy is None or peer != trusted_proxy or not real_ip:
        return peer
    try:
        return str(ipaddress.ip_address(real_ip.strip()))
    except ValueError:
        return peer


class Endpoint:
    """
    Args:
        path: the request path the provider posts to.
        settings: ``provider``, ``secret``, ``api_url`` and ``token``; only a test sets ``plain_http_host``, its API stub's host, absent in production so only https is opened.
        timeout: seconds per API request of the direct-push check.
    """

    def __init__(self, path, settings, timeout):
        self.path = path
        self.adapter = provider(settings["provider"])
        self.secret = settings["secret"]
        self.token = settings.get("token") or ""
        api_url = settings.get("api_url") or ""
        self.api = (
            self.adapter.client(
                api_url,
                self.token,
                timeout,
                USER_AGENT,
                settings.get("plain_http_host"),
            )
            if api_url
            else None
        )


def direct_push_record(adapter, delivery, repo, payload):
    return {
        "gh_kind": "direct_push",
        "gh_provider": adapter.NAME,
        "gh_delivery": delivery,
        "gh_repo": repo,
        "gh_default_branch": adapter.payload_default_branch(payload),
        "gh_after": str(payload.get("after") or ""),
    }


def unmerged_commits(config, endpoint, repo, branch, shas):
    """
    Args:
        config: the receiver settings (see ``load_config``).
        endpoint: the provider the push came from.
        repo: the repository path.
        branch: the default branch the commits must have been merged into.
        shas: the pushed commits.

    Returns:
        The commits no merged pull or merge request into the branch lists, after every lookup attempt.

    Raises:
        CheckError: a lookup failed.
    """
    unmatched = []
    for sha in shas:
        for attempt in range(config["pr_attempts"]):
            try:
                if endpoint.adapter.merged_into(endpoint.api, repo, sha, branch):
                    break
            except (CheckError, OSError, ValueError, KeyError) as error:
                raise CheckError(f"lookup failed: {type(error).__name__}") from error
            if attempt + 1 < config["pr_attempts"]:
                config["sleep"](config["pr_delay"])
        else:
            unmatched.append(sha)
    return unmatched


def check_direct_push(config, endpoint, delivery, repo, payload):
    """
    Args:
        config: the receiver settings (see ``load_config``); its ``sleep`` waits between lookups.
        endpoint: the provider the push came from.
        delivery: the delivery ID, logged for correlation.
        repo: the repository path.
        payload: the push payload; it names the default branch. Whether every commit came through a merged pull or merge request into it is logged.
    """
    record = direct_push_record(endpoint.adapter, delivery, repo, payload)
    shas = pushed_commits(payload)
    if endpoint.api is None or not endpoint.token:
        emit({**record, "gh_result": "error", "gh_reason": "no token configured"})
        return
    if shas is None:
        emit({**record, "gh_result": "error", "gh_reason": "too many commits"})
        return
    try:
        unmatched = unmerged_commits(
            config, endpoint, repo, record["gh_default_branch"], shas
        )
    except CheckError as failure:
        emit({**record, "gh_result": "error", "gh_reason": str(failure)})
        return
    if unmatched:
        emit({**record, "gh_result": "no_pr", "gh_commits": ",".join(unmatched)})
    else:
        emit({**record, "gh_result": "ok", "gh_commits": ",".join(shas)})


def schedule_check(checks, endpoint, delivery, repo, payload):
    """
    Args:
        checks: the bounded queue the check worker consumes; a push beyond a full queue is logged as a failed check, never dropped silently.
        endpoint: the provider the push came from.
        delivery: the delivery ID.
        repo: the repository path.
        payload: the push payload.
    """
    try:
        checks.put_nowait((endpoint, delivery, repo, payload))
    except queue.Full:
        record = direct_push_record(endpoint.adapter, delivery, repo, payload)
        emit({**record, "gh_result": "error", "gh_reason": "check queue full"})


def run_checks(config, checks):
    """
    Args:
        config: the receiver settings (see ``load_config``).
        checks: the queue ``schedule_check`` fills; its checks run one after another for the life of the process.
    """
    while True:
        endpoint, delivery, repo, payload = checks.get()
        try:
            check_direct_push(config, endpoint, delivery, repo, payload)
        except Exception as error:  # Exception: any error escaping here ends the only worker and every later check
            record = direct_push_record(endpoint.adapter, delivery, repo, payload)
            emit(
                {
                    **record,
                    "gh_result": "error",
                    "gh_reason": f"check failed: {type(error).__name__}",
                }
            )


def load_config(env):
    timeout = float(env["WEBHOOK_API_TIMEOUT"])
    providers = json.loads(env["WEBHOOK_PROVIDERS"])
    if not isinstance(providers, dict):
        raise TypeError(
            "WEBHOOK_PROVIDERS must be a JSON object of path to provider settings, "
            f"got a JSON {type(providers).__name__}; a value quoted once too often decodes to a str"
        )
    endpoints = {
        path: Endpoint(path, settings, timeout)
        for path, settings in providers.items()
        if settings.get("secret")
    }
    return {
        "endpoints": endpoints,
        "port": int(env["WEBHOOK_PORT"]),
        "max_bytes": int(env["WEBHOOK_MAX_BYTES"]),
        "state_db": env["WEBHOOK_STATE_DB"],
        "statements": load_statements(Path(env["WEBHOOK_STATEMENTS"])),
        "keep_seconds": int(env["WEBHOOK_REPLAY_DAYS"]) * 86400,
        "pr_attempts": int(env["WEBHOOK_PR_ATTEMPTS"]),
        "pr_delay": float(env["WEBHOOK_PR_DELAY"]),
        "pr_queue": pr_queue_size(env["WEBHOOK_PR_QUEUE"]),
        "sleep": time.sleep,
    }


def pr_queue_size(raw):
    size = int(raw)
    if size < 1:
        raise ValueError(
            f"WEBHOOK_PR_QUEUE must be at least 1, got {size}; queue.Queue treats 0 as unbounded"
        )
    return size


def report_unsupported(endpoints):
    """
    Args:
        endpoints: the served endpoints; every event field one of them cannot deliver is logged once per start, so a gap is an alert and never silence.
    """
    for endpoint in endpoints.values():
        for field in endpoint.adapter.UNSUPPORTED_WEBHOOK_FIELDS:
            emit(
                {
                    "gh_kind": "unsupported",
                    "gh_provider": endpoint.adapter.NAME,
                    "gh_field": field,
                }
            )


def decode(body):
    """
    Args:
        body: the verified request body.

    Returns:
        The decoded JSON object.

    Raises:
        RefusedError: the body is not a JSON object.
    """
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise RefusedError(400, "malformed") from error
    if not isinstance(payload, dict):
        raise RefusedError(400, "malformed")
    return payload


def verify(endpoint, headers, body):
    """
    Args:
        endpoint: the provider the delivery claims to come from.
        headers: the request headers.
        body: the raw request body.

    Raises:
        RefusedError: the signature does not hold, or was made too long ago.
    """
    failure = endpoint.adapter.webhook_verify(
        headers, body, endpoint.secret, time.time()
    )
    if failure:
        raise RefusedError(409 if failure == "replay" else 401, failure)


def is_default_branch_push(event, record):
    return (
        event == "push"
        and record["gh_on_default_branch"] == "true"
        and record["gh_deleted"] == "false"
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "git-webhook"
    sys_version = ""
    config: dict
    store: DeliveryStore
    checks: queue.Queue

    def log_message(self, format, *args):  # noqa: A002 - BaseHTTPRequestHandler's signature names it format
        return

    def client_ip(self):
        return client_ip(
            self.client_address[0],
            self.headers.get("X-Real-IP"),
            self.config["trusted_proxy"],
        )

    def respond(self, status, body=b""):
        path = logged_path(self.path, (*HEALTH_PATHS, *self.config["endpoints"]))
        emit(
            {
                "gh_kind": "access",
                "gh_srcip": self.client_ip(),
                "gh_request": f"{self.command} {path} {self.request_version}",
                "gh_status": str(status),
            }
        )
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def discard(self, length):
        remaining = min(length, MAX_DISCARD)
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, DISCARD_CHUNK))
            if not chunk:
                return
            remaining -= len(chunk)

    def reject(self, endpoint, status, reason, delivery=""):
        emit(
            {
                "gh_kind": "rejected",
                "gh_provider": endpoint.adapter.NAME,
                "gh_reason": reason,
                "gh_delivery": delivery,
                "gh_srcip": self.client_ip(),
            }
        )
        self.close_connection = True
        self.respond(status)

    def read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError as error:
            raise RefusedError(411, "malformed") from error
        if length < 0:
            raise RefusedError(400, "malformed")
        if length > self.config["max_bytes"]:
            self.discard(length)
            raise RefusedError(413, "oversized")
        return self.rfile.read(length)

    def receive(self, endpoint, delivery):
        body = self.read_body()
        verify(endpoint, self.headers, body)
        payload = decode(body)
        event = webhook_event(endpoint.adapter, self.headers)
        if not delivery or not event:
            raise RefusedError(400, "malformed")
        name = endpoint.adapter.NAME
        if not self.store.first_time(
            f"{name}:{delivery}",
            f"{name}:{hashlib.sha256(body).hexdigest()}",
            time.time(),
        ):
            raise RefusedError(409, "replay")
        return event, payload

    def do_GET(self):
        healthy = request_path(self.path) in HEALTH_PATHS
        self.respond(200 if healthy else 404, b"ok\n" if healthy else b"")

    def do_HEAD(self):
        self.respond(200 if request_path(self.path) in HEALTH_PATHS else 404)

    def do_POST(self):
        endpoint = self.config["endpoints"].get(request_path(self.path))
        if endpoint is None:
            self.respond(404)
            return
        adapter = endpoint.adapter
        delivery = webhook_delivery(adapter, self.headers)[:MAX_DELIVERY_ID]
        try:
            event, payload = self.receive(endpoint, delivery)
        except RefusedError as refusal:
            self.reject(endpoint, refusal.status, refusal.reason, delivery)
            return
        record = adapter.webhook_record(event, payload)
        emit(
            {
                "gh_kind": "delivery",
                "gh_delivery": delivery,
                "gh_srcip": self.client_ip(),
                **record,
            }
        )
        self.respond(202)
        if is_default_branch_push(event, record):
            schedule_check(self.checks, endpoint, delivery, record["gh_repo"], payload)

    do_PUT = do_PATCH = do_DELETE = lambda self: self.respond(405)  # noqa: N815 - http.server dispatches on these exact method names


def make_handler(config, store):
    checks = queue.Queue(maxsize=config["pr_queue"])
    threading.Thread(target=run_checks, args=(config, checks), daemon=True).start()
    return type(
        "BoundHandler",
        (Handler,),
        {"config": config, "store": store, "checks": checks},
    )


def main():
    config = {
        **load_config(os.environ),
        "trusted_proxy": default_gateway(
            Path("/proc/net/route").read_text(encoding="ascii")
        ),
    }
    store = DeliveryStore(
        config["state_db"], config["keep_seconds"], config["statements"]
    )
    report_unsupported(config["endpoints"])
    bind = "0.0.0.0"  # noqa: S104 - binds inside its own container network namespace; the compose port mapping decides what the host exposes
    server = ThreadingHTTPServer((bind, config["port"]), make_handler(config, store))
    server.serve_forever()


if __name__ == "__main__":
    main()
