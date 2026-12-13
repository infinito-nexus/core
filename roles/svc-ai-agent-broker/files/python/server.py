"""
Environment:
    BROKER_PORT:              port to listen on.
    BROKER_OIDC_ISSUER:       realm issuer every caller token MUST name.
    BROKER_OIDC_JWKS_URL:     realm key set endpoint.
    BROKER_OIDC_AUDIENCE:     audience a caller token MUST name.
    BROKER_OIDC_AZP:          JSON list of clients a caller token MAY be issued to.
    BROKER_OIDC_AGENTS:       JSON object, agent client to the account it speaks for.
    BROKER_OIDC_ONION_SUFFIX: tor host suffix, rendered from ``network_suffix``.
    BROKER_GROUPS_CLAIM:      claim carrying the caller's RBAC group paths.
    AGENT_OWNER_ALIASES:      JSON object, verified e-mail to the Open WebUI user
                              id whose agents that caller adopts.
    BROKER_ALIAS:             name agents resolve the broker by.
    ENGINE_SOCKET:            filtered engine socket of the socket proxy.
    ENGINE_MODE:              ``compose`` or ``swarm``.
    AGENT_RUNTIME:            OCI runtime of compose agents.
    AGENT_CONSTRAINT:         placement constraint of swarm agents.
    AGENT_NETWORK_PREFIX:     name every swarm agent network starts with.
    LITELLM_URL:              gateway base URL.
    LITELLM_KEY:              the broker's own gateway key.
    AGENT_MODEL:              model alias agents are configured with.
    AGENT_CONTEXT:            context window of that model in tokens; empty leaves it to the agent.
    AGENT_PLATFORMS:          JSON platform name -> spec.
    AGENT_ROLES:              JSON agent role of agents/roles/ -> its runtime, listed as agent/<role>.
    IDLE_STOP:                ``true`` stops idle agents.
    IDLE_MINUTES:             idle time before a stop.
    MAX_RUNNING:              bound on concurrently running agents.
    START_TIMEOUT:            seconds an agent gets to become healthy.
    REQUEST_TIMEOUT:          seconds a proxied request may take, and a start may wait in the queue.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import identity
import oidc
from engine import ComposeBackend, Engine, EngineError
from swarm import SwarmBackend

from agents import (
    RELAY_PATHS,
    Agents,
    CapacityError,
    model_list,
    pick,
    profile_catalog,
    resolve,
)

ENV = os.environ
PORT = int(ENV["BROKER_PORT"])
VERIFIER = oidc.from_environment(ENV, "BROKER_OIDC")
GROUPS_CLAIM = ENV["BROKER_GROUPS_CLAIM"]
LITELLM = urllib.parse.urlsplit(ENV["LITELLM_URL"])
LITELLM_KEY = ENV["LITELLM_KEY"]
REQUEST_TIMEOUT = float(ENV["REQUEST_TIMEOUT"])
PLATFORMS = json.loads(ENV["AGENT_PLATFORMS"])
PROFILES = profile_catalog(json.loads(ENV["AGENT_ROLES"]))
OWNER_ALIASES = json.loads(ENV["AGENT_OWNER_ALIASES"])
MAX_BODY_BYTES = 16 * 1024 * 1024
HOP_BY_HOP = {"connection", "transfer-encoding", "keep-alive", "content-length"}
OWNER_CONFLICT_MESSAGE = (
    "Two agents of this kind exist for your account: one from before the "
    "upgrade and a new one. Ask your administrator to keep one of them; "
    "the broker log entry owner_conflict names both."
)


def log(event, **fields):
    print(json.dumps({"ts": time.time(), "event": event, **fields}), flush=True)


ENGINE = Engine(ENV["ENGINE_SOCKET"], timeout=120)
MAX_RUNNING = int(ENV["MAX_RUNNING"])
BACKEND = (
    SwarmBackend(
        ENGINE, ENV["AGENT_CONSTRAINT"], ENV["AGENT_NETWORK_PREFIX"], MAX_RUNNING
    )
    if ENV["ENGINE_MODE"] == "swarm"
    else ComposeBackend(ENGINE, ENV["AGENT_RUNTIME"])
)
if ENV["ENGINE_MODE"] == "swarm":
    BACKEND.ensure_pool(socket.gethostname(), ENV["BROKER_ALIAS"])
AGENTS = Agents(
    backend=BACKEND,
    engine=ENGINE,
    platforms=PLATFORMS,
    self_container=socket.gethostname(),
    broker_alias=ENV["BROKER_ALIAS"],
    relay_url=f"http://{ENV['BROKER_ALIAS']}:{PORT}/llm/v1",
    model=ENV["AGENT_MODEL"],
    context=int(ENV["AGENT_CONTEXT"] or 0),
    idle_stop=ENV["IDLE_STOP"].lower() == "true",
    idle_seconds=int(ENV["IDLE_MINUTES"]) * 60,
    max_running=MAX_RUNNING,
    start_timeout=int(ENV["START_TIMEOUT"]),
    queue_timeout=REQUEST_TIMEOUT,
    log=log,
)


def bearer(headers):
    return oidc.bearer(headers.get("Authorization") or "")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, _format, *_args):
        return

    def _json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        self._json(status, {"error": {"message": message, "type": "agent_broker"}})

    def _body(self):
        """
        Returns:
            The request body, or None once a ``400`` or ``413`` answered a
            malformed or oversized ``Content-Length``.
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._error(400, "malformed Content-Length")
            return None
        if length < 0:
            self._error(400, "malformed Content-Length")
            return None
        if length > MAX_BODY_BYTES:
            self._error(413, f"body exceeds {MAX_BODY_BYTES} bytes")
            return None
        return self.rfile.read(length) if length else b""

    def _proxy(self, host, port, path, body, headers):
        connection = http.client.HTTPConnection(host, port, timeout=REQUEST_TIMEOUT)
        try:
            connection.request(self.command, path, body=body, headers=headers)
            upstream = connection.getresponse()
            self.send_response(upstream.status)
            for name, value in upstream.getheaders():
                if name.lower() not in HOP_BY_HOP:
                    self.send_header(name, value)
            self.end_headers()
            while chunk := upstream.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
            return upstream.status
        finally:
            connection.close()

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok"})
            return
        if self.path.startswith("/llm/"):
            self._relay()
            return
        if self._caller() is None:
            return
        if self.path == "/v1/models":
            self._json(200, {"object": "list", "data": model_list(PLATFORMS, PROFILES)})
            return
        self._error(404, "unknown path")

    def do_POST(self):
        if self.path.startswith("/llm/"):
            self._relay()
            return
        caller = self._caller()
        if caller is None:
            return
        if self.path != "/v1/chat/completions":
            self._error(404, "unknown path")
            return
        if caller.is_agent:
            log("refused", owner=caller.username, reason="delegation_disabled")
            self._error(403, "delegation_disabled")
            return
        self._chat(caller)

    def _caller(self):
        """
        Returns:
            The verified caller, or None once a ``401`` or ``503`` answered.
        """
        try:
            return identity.caller(self.headers, VERIFIER)
        except oidc.RefusedError as error:
            log("token_refused", error=str(error))
            self._error(401, oidc.BEARER_ERROR)
        except oidc.UnavailableError as error:
            log("key_set_unavailable", error=str(error))
            self._error(503, "token check unavailable")
        return None

    def _chat(self, caller):
        body = self._body()
        if body is None:
            return
        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            self._error(400, "body is not JSON")
            return
        requested = payload.get("model")
        platform, instance = resolve(requested, PLATFORMS, PROFILES)
        if instance is None:
            self._error(404, f"unknown agent platform '{requested}'")
            return
        if platform is None:
            self._error(
                404, f"'{requested}' runs on a runtime this broker does not offer"
            )
            return
        started = self._start(caller, platform, instance)
        if started is None:
            return
        owner, address, key = started
        payload["model"] = AGENTS.agent_model(platform, address, key)
        payload["user"] = owner
        target = urllib.parse.urlsplit(address)
        log(
            "forward",
            platform=platform,
            owner=owner,
            client=caller.client,
            model=requested,
        )
        name = AGENTS.begin(instance, owner)
        try:
            self._proxy(
                target.hostname,
                target.port,
                "/v1/chat/completions",
                json.dumps(payload).encode(),
                {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            )
        finally:
            AGENTS.end(name)

    def _start(self, caller, platform, instance):
        """
        Args:
            caller: the verified caller.
            platform: the platform the requested model runs on.
            instance: the agent instance the request selects.

        Returns:
            ``(owner, address, key)`` of the running agent, or None once a
            refusal or failure answered.
        """
        owner = caller.username
        try:
            owner = identity.entitled_owner(
                caller,
                PLATFORMS[platform]["group"],
                GROUPS_CLAIM,
                OWNER_ALIASES,
                lambda key: AGENTS.exists(instance, key),
            )
            address, key = AGENTS.ensure(platform, owner, instance)
        except identity.NotEntitledError as refusal:
            log("refused", platform=platform, owner=caller.username)
            for refused in refusal.owners:
                AGENTS.stop_owner(instance, refused)
            self._error(403, f"not entitled to the {platform} agent")
            return None
        except identity.OwnerConflictError as error:
            log(
                "owner_conflict",
                owner=caller.username,
                legacy=str(error),
                current=identity.subject_key(caller),
            )
            self._error(409, OWNER_CONFLICT_MESSAGE)
            return None
        except CapacityError as error:
            self._error(503, str(error))
            return None
        except (EngineError, TimeoutError) as error:
            log(
                "agent_failed",
                platform=platform,
                owner=owner,
                error=str(error),
            )
            self._error(502, f"agent could not be started: {error}")
            return None
        return owner, address, key

    def _relay(self):
        entry = AGENTS.owner_of_key(bearer(self.headers))
        if entry is None:
            self._error(401, "unknown agent key")
            return
        owner, platform = entry
        requested = self.path[len("/llm") :]
        path = pick(requested, RELAY_PATHS)
        if path is None:
            log("relay_refused", owner=owner, platform=platform, path=requested)
            self._error(404, "path is not relayed")
            return
        body = self._body()
        if body is None:
            return
        if body and self.command == "POST":
            try:
                payload = json.loads(body)
            except ValueError:
                payload = None
            if isinstance(payload, dict):
                payload["user"] = owner
                body = json.dumps(payload).encode()
        headers = {
            "Authorization": f"Bearer {LITELLM_KEY}",
            "Content-Type": self.headers.get("Content-Type") or "application/json",
        }
        status = self._proxy(
            LITELLM.hostname, LITELLM.port, path, body or None, headers
        )
        log("relay", owner=owner, platform=platform, path=path, status=status)


def reaper():
    while True:
        time.sleep(60)
        try:
            AGENTS.reap()
        except (EngineError, OSError) as error:
            log("reap_failed", error=str(error))


def main():
    threading.Thread(target=reaper, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)  # noqa: S104 - listens only on the broker's container networks
    try:
        owners = [AGENTS.owner_of(detail) for detail in BACKEND.list_agents()]
    except (EngineError, OSError) as error:
        log("orphan_check_degraded", error=str(error))
    else:
        orphaned = identity.unadopted(owners, OWNER_ALIASES)
        if orphaned:
            log("legacy_agents_unadopted", owners=orphaned)
    log("listening", port=PORT, mode=ENV["ENGINE_MODE"])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
