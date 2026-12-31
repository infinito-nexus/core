# nocheck: mirrored-unit-test - builds its engine, agents and access clients from the environment at import and is exercised end to end by tests/e2e/cli/test.sh
"""
Environment:
    BROKER_PORT:              port to listen on.
    BROKER_KEY:               bearer Open WebUI presents.
    BROKER_ALIAS:             name agents resolve the broker by.
    ENGINE_SOCKET:            filtered engine socket of the socket proxy, not read in pods.
    ENGINE_MODE:              ``compose``, ``swarm`` or ``kubernetes``.
    AGENT_RUNTIME:            OCI runtime of compose agents, RuntimeClass of pods.
    AGENT_PODS:               JSON of what only pods need: the settings of ``pods.PodBackend``, and per platform ``entrypoint``, ``user``, ``writable`` and ``storage``.
    KUBERNETES_SERVICE_HOST:  address of the API, set by the cluster itself.
    KUBERNETES_SERVICE_PORT:  its port, set by the cluster itself.
    AGENT_CONSTRAINT:         placement constraint of swarm agents.
    AGENT_NETWORK_PREFIX:     name every swarm agent network starts with.
    LITELLM_URL:              gateway base URL.
    LITELLM_KEY:              the broker's own gateway key.
    AGENT_MODEL:              model alias agents are configured with.
    AGENT_CONTEXT:            context window of that model in tokens; empty leaves it to the agent.
    AGENT_PLATFORMS:          JSON platform name -> spec.
    AGENT_ROLES:              JSON agent role of agents/roles/ -> its runtime, listed as agent/<role>.
    KEYCLOAK_URL:             Keycloak base URL.
    KEYCLOAK_REALM:           realm of the platform users.
    KEYCLOAK_ADMIN_USERNAME:  master-realm administrator.
    KEYCLOAK_ADMIN_PASSWORD:  its password.
    KEYCLOAK_EMAIL_ATTRIBUTE: user attribute the realm's email claim is mapped from.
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

from access import AccessError, Keycloak
from engine import ComposeBackend, Engine, EngineError
from pod_agents import PodAgents
from pods import ACCOUNT, Cluster, PodBackend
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
BROKER_KEY = ENV["BROKER_KEY"]
LITELLM = urllib.parse.urlsplit(ENV["LITELLM_URL"])
LITELLM_KEY = ENV["LITELLM_KEY"]
REQUEST_TIMEOUT = float(ENV["REQUEST_TIMEOUT"])
PLATFORMS = json.loads(ENV["AGENT_PLATFORMS"])
PROFILES = profile_catalog(json.loads(ENV["AGENT_ROLES"]))
USER_ID_HEADER = "X-OpenWebUI-User-Id"
USER_EMAIL_HEADER = "X-OpenWebUI-User-Email"
HANDOVER_PATH = "/agent"
HOP_BY_HOP = {"connection", "transfer-encoding", "keep-alive", "content-length"}


def log(event, **fields):
    print(json.dumps({"ts": time.time(), "event": event, **fields}), flush=True)


MAX_RUNNING = int(ENV["MAX_RUNNING"])
IN_PODS = ENV["ENGINE_MODE"] == "kubernetes"
if IN_PODS:
    PODS = json.loads(ENV["AGENT_PODS"])
    PLATFORMS = {
        name: {**spec, **PODS["platforms"][name]} for name, spec in PLATFORMS.items()
    }
    ENGINE = Cluster(
        ENV["KUBERNETES_SERVICE_HOST"],
        ENV["KUBERNETES_SERVICE_PORT"],
        ACCOUNT,
        timeout=30,
    )
    BACKEND = PodBackend(
        cluster=ENGINE,
        settings=PODS,
        runtime=ENV["AGENT_RUNTIME"],
        handover_url=f"http://{ENV['BROKER_ALIAS']}:{PORT}{HANDOVER_PATH}",
        secret=BROKER_KEY,
    )
else:
    ENGINE = Engine(ENV["ENGINE_SOCKET"], timeout=120)
    BACKEND = (
        SwarmBackend(
            ENGINE, ENV["AGENT_CONSTRAINT"], ENV["AGENT_NETWORK_PREFIX"], MAX_RUNNING
        )
        if ENV["ENGINE_MODE"] == "swarm"
        else ComposeBackend(ENGINE, ENV["AGENT_RUNTIME"])
    )
if ENV["ENGINE_MODE"] == "swarm":
    BACKEND.ensure_pool(socket.gethostname(), ENV["BROKER_ALIAS"])
AGENTS = (PodAgents if IN_PODS else Agents)(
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
ACCESS = Keycloak(
    ENV["KEYCLOAK_URL"],
    ENV["KEYCLOAK_REALM"],
    ENV["KEYCLOAK_ADMIN_USERNAME"],
    ENV["KEYCLOAK_ADMIN_PASSWORD"],
    timeout=15,
    email_attribute=ENV["KEYCLOAK_EMAIL_ATTRIBUTE"],
)


def bearer(headers):
    value = headers.get("Authorization") or ""
    return value[7:] if value.startswith("Bearer ") else ""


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
        length = int(self.headers.get("Content-Length") or 0)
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
        if IN_PODS and self.path.startswith(f"{HANDOVER_PATH}/"):
            self._hand_over()
            return
        if bearer(self.headers) != BROKER_KEY:
            self._error(401, "invalid broker key")
            return
        if self.path == "/v1/models":
            self._json(200, {"object": "list", "data": model_list(PLATFORMS, PROFILES)})
            return
        self._error(404, "unknown path")

    def _hand_over(self):
        name = self.path[len(HANDOVER_PATH) + 1 :]
        address = self.client_address[0]
        try:
            handover = AGENTS.handover(name, address)
        except EngineError as error:
            log("handover_unavailable", address=address, error=str(error))
            self._error(503, "the agents cannot be read")
            return
        if handover is None:
            log("handover_refused", address=address, agent=name)
            self._error(404, "no agent of this name starts here")
            return
        body = handover.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.startswith("/llm/"):
            self._relay()
            return
        if bearer(self.headers) != BROKER_KEY:
            self._error(401, "invalid broker key")
            return
        if self.path != "/v1/chat/completions":
            self._error(404, "unknown path")
            return
        self._chat()

    def _chat(self):
        owner = (self.headers.get(USER_ID_HEADER) or "").strip()
        email = (self.headers.get(USER_EMAIL_HEADER) or "").strip()
        if not owner:
            self._error(401, f"{USER_ID_HEADER} missing")
            return
        try:
            payload = json.loads(self._body() or b"{}")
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
        try:
            allowed = ACCESS.allows(email, PLATFORMS[platform]["group"])
        except AccessError as error:
            log("access_unavailable", platform=platform, error=str(error))
            self._error(503, "access check unavailable")
            return
        if not allowed:
            log("refused", platform=platform, owner=owner)
            AGENTS.stop_owner(instance, owner)
            self._error(403, f"not entitled to the {platform} agent")
            return
        try:
            address, key = AGENTS.ensure(platform, owner, instance)
        except CapacityError as error:
            self._error(503, str(error))
            return
        except (EngineError, TimeoutError) as error:
            log("agent_failed", platform=platform, owner=owner, error=str(error))
            self._error(502, f"agent could not be started: {error}")
            return
        payload["model"] = AGENTS.agent_model(platform, address, key)
        payload["user"] = owner
        target = urllib.parse.urlsplit(address)
        log("forward", platform=platform, owner=owner, model=requested)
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
    log("listening", port=PORT, mode=ENV["ENGINE_MODE"])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
