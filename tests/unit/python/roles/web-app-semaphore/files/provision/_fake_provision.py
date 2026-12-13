from __future__ import annotations

import hashlib
import hmac
import json
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
FILES = ROLE / "files"
CORE_MODULES = (
    "utils/__init__.py",
    "utils/tls/__init__.py",
    "utils/tls/client.py",
    "utils/networks/__init__.py",
    "utils/networks/reachability.py",
)
INTERFACE = json.loads(read_text(str(FILES / "opentofu" / "interface.json")))
CREDENTIALS = json.loads(read_text(str(FILES / "opentofu" / "credentials.json")))
WORKSPACE = "ws-4f1c2a3e-1b2c-4d5e-8f90-0123456789ab"
ROLES = (
    f"{WORKSPACE}-provision",
    f"{WORKSPACE}-zone",
    *(f"{WORKSPACE}-provision-{provider}" for provider in CREDENTIALS["providers"]),
)
ZONE = "ws.example.org"
JWT = "header.claims.signature-of-the-task"
TOKEN = "bao-token-of-the-task"
CHILD_TOKEN = "bao-transit-child-of-the-task"
TOKEN_CREATE = "/v1/auth/token/create/"
STATE_KEYS = {"access_key": "STATEACCESSKEY0001", "secret_key": "state-secret-0001"}
ROUTE53_KEYS = {"access_key": "ROUTE53ACCESS0001", "secret_key": "route53-secret-01"}
TSIG = "dHNpZy1zZWNyZXQtb2YtdGhlLXdvcmtzcGFjZQ=="
PUBLIC_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
)
LOCK_ID = "0f6e5c3a-2b1d-4e8f-9a7b-6c5d4e3f2a1b"
SNAPSHOT_RECORD = f"platform/data/provision/transit/{WORKSPACE}"
GROUPS = {"web-app-proxmox": ["proxmox"], "svc-virt-incus": ["target"]}
CUSTOMER_TOKEN = "customer-hcloud-token-0001"
ZONE_TOKEN = "cloudflare-zones-token-0001"
ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
CLOUDFLARE_ZONES = "/cloudflare/client/v4/zones"
FAKE_LOCKS = "/fake-locks/"
SCS_CREDENTIAL_ID = "4f0c1e2d3b4a"
SCS_CREDENTIAL_SECRET = "q7XwZ2pLk9Rt4VbNm3HsYd"
SCS_WRONG_SECRET = "Hn4rTz8QwE1yUo6KpJ"
KEYSTONE_SUBJECT = "gK5vQ1nJ8cTb6WfMr0Ae"
KEYSTONE_USER = "u9d8c7b6"
KEYSTONE_PROJECT = "p1a2b3c4"
KEYSTONE_TOKENS = "/v3/auth/tokens"
KEYSTONE_OWN_RECORD = (
    f"/v3/users/{KEYSTONE_USER}/application_credentials/{SCS_CREDENTIAL_ID}"
)
SECRET_PART = 6
HARNESS_PREFIX = "provision-test-"
STRICT = jinja2.Environment(
    undefined=jinja2.StrictUndefined,
    autoescape=jinja2.select_autoescape(default_for_string=False),
)
AUTHORIZATION = re.compile(
    r"AWS4-HMAC-SHA256 Credential=(?P<access>[^/]+)/"
    r"(?P<scope>[0-9]{8}/[a-z0-9-]+/s3/aws4_request), "
    r"SignedHeaders=(?P<signed>[a-z0-9;-]+), Signature=(?P<signature>[0-9a-f]{64})"
)
SIGNED_HEADERS = frozenset({"host", "x-amz-content-sha256", "x-amz-date"})
OUTPUTS = {
    "host": {"value": ["192.0.2.10"]},
    "host_key": {"value": PUBLIC_KEY},
    "server_id": {"value": "4711"},
    "fqdn": {"value": f"app.{WORKSPACE}.{ZONE}"},
}


def load(name):
    """Args:
        name: a dotted module of ``files/python``, e.g. ``provision.remote``.

    Returns:
        The module, the ``provision`` package importable as the runner
        imports it.
    """
    directory = str(FILES / "python")
    if directory not in sys.path:
        sys.path.insert(0, directory)
    path = FILES / "python" / f"{name.replace('.', '/')}.py"
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def harness_directory():
    """Returns:
    A new directory under ``/tmp`` itself, never under a deep ``TMPDIR``,
    so the socket of a sandbox spawner in it fits ``sun_path``.
    """
    return Path(tempfile.mkdtemp(dir="/tmp", prefix=HARNESS_PREFIX))


class TempCase(unittest.TestCase):
    def setUp(self):
        self.root = harness_directory()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)


def default_secrets(dns_port):
    """Args:
        dns_port: the port of the fake knot primary.

    Returns:
        ``{KV path: data}`` of every secret a provision run may read.
    """
    tenant = f"tenant/data/{WORKSPACE}-provision"
    return {
        f"{tenant}/s3": dict(STATE_KEYS),
        f"{tenant}/dns": {
            "server": "127.0.0.1",
            "port": str(dns_port),
            "key_name": f"{WORKSPACE}.{ZONE}.",
            "key_algorithm": "hmac-sha512",
            "key_secret": TSIG,
            **ROUTE53_KEYS,
        },
        f"{tenant}/incus": {"certificate": "CLIENT-CERT", "key": "CLIENT-KEY"},
        f"{tenant}/providers/hetzner": {"token": CUSTOMER_TOKEN},
        f"{tenant}/proxmox": {"token_id": "ws@pve!provision", "secret": "secret-token"},
        f"{tenant}/scs": {
            "auth_url": "https://keystone.example.org/v3",
            "region_name": "RegionOne",
            "application_credential_id": "app-credential-id",
            "application_credential_secret": "app-credential-secret",
        },
        "platform/data/provision/incus-target": {
            "endpoint": "https://incus.example.org:8443",
            "certificate": "SERVER-CERT",
        },
        "platform/data/provision/proxmox-proxmox": {
            "endpoint": "https://proxmox.example.org:8006",
            "certificate": "PROXMOX-SERVER-CERT",
        },
        "platform/data/provision/hetzner": {"token": "hcloud-platform-token"},
        "platform/data/provision/ionos": {"token": "ionos-platform-token"},
        f"platform/data/provision/cloudflare/{ZONE}": {
            "token": "cloudflare-zone-token"
        },
        "platform/data/provision/cloudflare-zones": {
            "token": ZONE_TOKEN,
            "account_id": ACCOUNT_ID,
        },
        SNAPSHOT_RECORD: {"key_created_at": "1763000000", "snapshot_at": "1763000005"},
    }


def signed_by_state_keys(method, path, headers, body_hash):
    """Args:
        method: the request method.
        path: the request target.
        headers: the request headers.
        body_hash: the SHA-256 of the body the server received.

    Returns:
        Whether the request carries an AWS SigV4 signature of the state keys
        over its signed headers and that body.
    """
    match = AUTHORIZATION.fullmatch(headers.get("authorization", ""))
    if match is None or match["access"] != STATE_KEYS["access_key"]:
        return False
    stamp = headers.get("x-amz-date", "")
    names = match["signed"].split(";")
    if (
        headers.get("x-amz-content-sha256") != body_hash
        or not set(names) >= SIGNED_HEADERS
        or not match["scope"].startswith(f"{stamp[:8]}/")
    ):
        return False
    canonical = "\n".join(
        [
            method,
            path,
            "",
            *(f"{name}:{headers.get(name, '').strip()}" for name in names),
            "",
            match["signed"],
            body_hash,
        ]
    )
    key = ("AWS4" + STATE_KEYS["secret_key"]).encode()
    for part in match["scope"].split("/"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    text = f"AWS4-HMAC-SHA256\n{stamp}\n{match['scope']}\n{digest}"
    expected = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match["signature"])


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def _send(self, status, payload=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _s3(self):
        platform = self.server
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if not signed_by_state_keys(
            self.command, self.path, self.headers, hashlib.sha256(body).hexdigest()
        ):
            self._send(403)
            return
        platform.s3_requests.append((self.command, self.path))
        if self.command == "DELETE":
            platform.objects.pop(self.path.lstrip("/"), None)
            self._send(204)
            return
        if self.command == "PUT":
            platform.objects[self.path.lstrip("/")] = body
            self._send(200)
            return
        body = platform.objects.get(self.path.lstrip("/"))
        self._send(404) if body is None else self._send(200, body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if (
            self.path == "/v1/auth/jwt/login"
            and body.get("jwt") == JWT
            and body.get("role") in ROLES
        ):
            self.server.logins.append(body["role"])
            payload = {"auth": {"client_token": TOKEN}}
            self._send(200, json.dumps(payload).encode())
            return
        if self.path == "/v1/auth/jwt/login":
            self._send(400)
            return
        if self.headers.get("X-Vault-Token") != TOKEN:
            self._send(403)
            return
        if self.path.startswith(TOKEN_CREATE):
            role = self.path.removeprefix(TOKEN_CREATE)
            self.server.children.append({"role": role, **body})
            payload = {"auth": {"client_token": CHILD_TOKEN}}
            self._send(200, json.dumps(payload).encode())
            return
        if self.path == "/v1/auth/token/revoke-self":
            if self.server.revoke_status == 204:
                self.server.revoked.append(TOKEN)
            self._send(self.server.revoke_status)
            return
        self._send(400)

    def _cloudflare(self):
        platform = self.server
        platform.cloudflare_requests.append(self.path)
        if self.headers.get("Authorization") != f"Bearer {ZONE_TOKEN}":
            self._send(403)
            return
        if platform.cloudflare_answer is not None:
            self._send(200, platform.cloudflare_answer)
            return
        target = urllib.parse.urlsplit(self.path.removeprefix(CLOUDFLARE_ZONES))
        if target.path in ("", "/"):
            query = urllib.parse.parse_qs(target.query)
            if query.get("account.id") != [ACCOUNT_ID]:
                self._send(400)
                return
            name = query["name"][0]
            result = [platform.zones[name]] if name in platform.zones else []
        else:
            zone_id = target.path.lstrip("/")
            held = [z for z in platform.zones.values() if z["id"] == zone_id]
            if not held:
                self._send(404)
                return
            result = held[0]
        self._send(200, json.dumps({"success": True, "result": result}).encode())

    def _lock(self):
        key = self.path.removeprefix(FAKE_LOCKS)
        if self.command == "DELETE":
            self.server.objects.pop(key, None)
            self._send(204)
            return
        self._send(200 if key in self.server.objects else 404)

    def do_GET(self):
        if self.path.startswith(FAKE_LOCKS):
            self._lock()
            return
        if self.path.startswith(CLOUDFLARE_ZONES):
            self._cloudflare()
            return
        if not self.path.startswith("/v1/"):
            self._s3()
            return
        path = self.path.removeprefix("/v1/")
        if self.headers.get("X-Vault-Token") != TOKEN:
            self._send(403)
            return
        self.server.reads.append(path)
        data = self.server.secrets.get(path)
        if data is None:
            self._send(404)
            return
        self._send(200, json.dumps({"data": {"data": data}}).encode())

    def do_HEAD(self):
        self._s3()

    def do_DELETE(self):
        if self.path.startswith(FAKE_LOCKS):
            self._lock()
            return
        self._s3()

    def do_PUT(self):
        self._s3()


class FakePlatform(ThreadingHTTPServer):
    """Args:
    secrets: ``{KV path: data}`` the fake OpenBao serves.
    objects: ``{bucket/key: bytes}`` the fake S3 endpoint serves.
    """

    def __init__(self, secrets, objects):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.secrets = secrets
        self.objects = objects
        self.zones = {}
        self.reads = []
        self.logins = []
        self.children = []
        self.revoked = []
        self.revoke_status = 204
        self.s3_requests = []
        self.cloudflare_requests = []
        self.cloudflare_answer = None
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    def stop(self):
        self.shutdown()
        self.server_close()


def keystone_token():
    return {
        "user": {"id": KEYSTONE_USER},
        "project": {"id": KEYSTONE_PROJECT},
        "application_credential": {"id": SCS_CREDENTIAL_ID, "restricted": True},
    }


def keystone_record():
    return {
        "id": SCS_CREDENTIAL_ID,
        "project_id": KEYSTONE_PROJECT,
        "unrestricted": False,
        "expires_at": None,
    }


def secret_parts(text, *secrets):
    """Args:
        text: the output of a check.
        secrets: the values no output may carry.

    Returns:
        Every substring of :data:`SECRET_PART` characters of a secret the
        text holds.
    """
    return sorted(
        {
            secret[start : start + SECRET_PART]
            for secret in secrets
            for start in range(len(secret) - SECRET_PART + 1)
            if secret[start : start + SECRET_PART] in text
        }
    )


class _KeystoneHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def _send(self, status, document, headers):
        payload = json.dumps(document).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _own_token(self):
        return self.headers.get("X-Auth-Token") == KEYSTONE_SUBJECT

    def do_POST(self):
        self.server.requests.append(("POST", self.path))
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        presented = body["auth"]["identity"].get("application_credential")
        expected = {"id": SCS_CREDENTIAL_ID, "secret": SCS_CREDENTIAL_SECRET}
        if self.path != KEYSTONE_TOKENS or presented != expected:
            self._send(401, {"error": {"code": 401}}, {})
            return
        headers = {"X-Subject-Token": KEYSTONE_SUBJECT}
        self._send(201, {"token": self.server.token}, headers)

    def do_GET(self):
        self.server.requests.append(("GET", self.path))
        if self.path != KEYSTONE_OWN_RECORD or not self._own_token():
            self._send(404, {"error": {"code": 404}}, {})
            return
        self._send(200, {"application_credential": self.server.record}, {})

    def do_DELETE(self):
        self.server.requests.append(("DELETE", self.path))
        subject = self.headers.get("X-Subject-Token") == KEYSTONE_SUBJECT
        if self.path != KEYSTONE_TOKENS or not (subject and self._own_token()):
            self._send(404, {"error": {"code": 404}}, {})
            return
        self.server.revoked += 1
        self.send_response(204)
        self.end_headers()


class FakeKeystone(ThreadingHTTPServer):
    """Args:
    token: the ``token`` Keystone answers the credential with.
    record: the ``application_credential`` Keystone holds for it.
    """

    def __init__(self, token, record):
        super().__init__(("127.0.0.1", 0), _KeystoneHandler)
        self.token = token
        self.record = record
        self.requests = []
        self.revoked = 0
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def auth_url(self):
        return f"http://127.0.0.1:{self.server_address[1]}/v3"

    def stop(self):
        self.shutdown()
        self.server_close()


class FakeDNS:
    """Args:
    records: ``{(name, type): [rdata bytes]}`` the fake server answers.
    """

    def __init__(self, records):
        self.records = records
        self.questions = []
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while True:
            try:
                packet, peer = self.socket.recvfrom(4096)
            except OSError:
                return
            labels, offset = [], 12
            while packet[offset]:
                length = packet[offset]
                labels.append(packet[offset + 1 : offset + 1 + length].decode())
                offset += 1 + length
            kind = struct.unpack("!H", packet[offset + 1 : offset + 3])[0]
            name = ".".join(labels)
            self.questions.append((name, kind, packet[2] & 0x01))
            answers = self.records.get((name, kind), [])
            reply = packet[:2] + struct.pack("!HHHHH", 0x8400, 1, len(answers), 0, 0)
            reply += packet[12 : offset + 5]
            for data in answers:
                header = struct.pack("!HHIH", kind, 1, 300, len(data))
                reply += b"\xc0\x0c" + header + data
            self.socket.sendto(reply, peer)

    def stop(self):
        self.socket.close()


def _rendered(value):
    if isinstance(value, dict):
        return {key: _rendered(item) for key, item in value.items()}
    if isinstance(value, str):
        return STRICT.from_string(value).render(groups=GROUPS)
    return value


def services_catalog():
    services = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
    return _rendered(services["semaphore"]["workspaces"]["catalog"])
