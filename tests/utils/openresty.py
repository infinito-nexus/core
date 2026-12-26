from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Self

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Mapping

SERVICES = PROJECT_ROOT / "roles/svc-prx-openresty" / ROLE_FILE_META_SERVICES
CONFIGURATION = "/etc/nginx/nginx.conf"
SYSTEM_PATH = re.compile(
    r"(?<![\w.])/(?=(?:etc/nginx|etc/letsencrypt|var/www|var/lib/letsencrypt"
    r"|usr/share/nginx|tmp/cache_nginx_\w+)/)"
)
CERTIFICATE = re.compile(r"^\s*ssl_certificate(?:_key)?\s+([^;]+);", re.MULTILINE)
LISTEN = re.compile(r"\blisten (\d+)\b")
UPSTREAM = re.compile(r"(\bproxy_pass\s+https?://)[\d.]+:\d+")
LISTEN_IPV6 = re.compile(r"^\s*listen \[::\][^;]*;", re.MULTILINE)
LINE = re.compile(
    r'(?P<address>\S+) - - \[(?P<time>[^\]]+)\] "(?P<request>[^"]*)"'
    r' (?P<status>\d{3}) (?P<bytes>\d+) "(?P<referer>[^"]*)" "(?P<agent>[^"]*)"'
    r' "(?P<app>[^"]*)" "(?P<class>[^"]*)" "(?P<onion>[^"]*)"'
)
START_SECONDS = 30
PULL_SECONDS = 300


class Request(NamedTuple):
    """One request to send.

    Args:
        host: the host name of the request and of the TLS handshake.
        target: the request target, sent byte for byte.
        tls: whether it goes to port 443.
        headers: further request headers.
        method: the request method.
        protocol: the last word of the request line.
    """

    host: str
    target: str = "/"
    tls: bool = True
    headers: tuple[tuple[str, str], ...] = ()
    method: str = "GET"
    protocol: str = "HTTP/1.1"


def command() -> list[str]:
    """Return how this host runs the pinned OpenResty, empty when it cannot.

    Returns:
        ``openresty`` from ``PATH``, else the pinned image where a CI job
        provides Docker.
    """
    if native := shutil.which("openresty"):
        return [native]
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("ACT"):
        return []
    if not shutil.which("docker"):
        return []
    return [
        *["docker", "run", "--rm", "--network=host"],
        *[f"--user={os.getuid()}:{os.getgid()}", "--volume={root}:{root}"],
        *[image(), "openresty"],
    ]


def image() -> str:
    service = load_yaml(SERVICES)["openresty"]
    return f"{service['image']}:{service['version']}"


def pull() -> str:
    """Fetch the pinned image when this host runs OpenResty from it.

    Returns:
        What Docker complained about, empty when the binary is there.
    """
    if command()[0] != "docker":
        return ""
    try:
        done = subprocess.run(
            ["docker", "pull", "--quiet", image()],
            capture_output=True,
            text=True,
            check=False,
            timeout=PULL_SECONDS,
        )
    except subprocess.TimeoutExpired as late:
        return f"i/o timeout: {late}"
    return done.stderr if done.returncode else ""


def _certificate() -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "vhost.test")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return server.getsockname()[1]


class Proxy:
    """The front proxy below a temporary root, on loopback and without upstreams.

    Args:
        files: ``{absolute path: content}`` of the rendered configuration.
    """

    def __init__(self, files: Mapping[str, str]) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.root.chmod(0o755)
        self.ports: dict[str, int] = {}
        self._refusing = socket.socket()
        self._refusing.bind(("127.0.0.1", 0))
        pem = _certificate()
        for name in ("logs", "etc/nginx", *self._directories(files)):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        (self.root / "etc/nginx/mime.types").write_text(
            "types { text/html html; }\n", encoding="utf-8"
        )
        for path, content in files.items():
            text = self._relocated(content)
            target = self.root / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            for name in CERTIFICATE.findall(text):
                certificate = Path(name.strip())
                if not certificate.is_relative_to(self.root):
                    raise ValueError(f"certificate outside the root: {certificate}")
                certificate.parent.mkdir(parents=True, exist_ok=True)
                certificate.write_bytes(pem)
        self._process: subprocess.Popen | None = None

    @staticmethod
    def _directories(files: Mapping[str, str]) -> list[str]:
        nginx = files[CONFIGURATION]
        return [
            path.lstrip("/")
            for path in re.findall(r"^\s*include (/[^;*]+/)\*", nginx, re.MULTILINE)
            + re.findall(r"^\s*proxy_cache_path (\S+)", nginx, re.MULTILINE)
        ]

    def _relocated(self, content: str) -> str:
        text = SYSTEM_PATH.sub(f"{self.root}/", content)
        text = text.replace("/dev/stdout", f"{self.root}/logs/access.log")
        text = text.replace("/dev/stderr", f"{self.root}/logs/error.log")
        text = UPSTREAM.sub(rf"\g<1>127.0.0.1:{self._refusing.getsockname()[1]}", text)
        return LISTEN.sub(
            lambda match: f"listen 127.0.0.1:{self._port(match.group(1))}",
            LISTEN_IPV6.sub("", text),
        )

    def _port(self, public: str) -> int:
        if public not in self.ports:
            self.ports[public] = _free_port()
        return self.ports[public]

    def _argv(self, *options: str) -> list[str]:
        return [
            *[part.replace("{root}", str(self.root)) for part in command()],
            *["-p", str(self.root), "-c", f"{self.root}{CONFIGURATION}"],
            *["-g", f"daemon off; pid {self.root}/logs/nginx.pid;", *options],
        ]

    def validate(self) -> tuple[int, str]:
        done = subprocess.run(
            self._argv("-t"),
            capture_output=True,
            text=True,
            check=False,
            timeout=START_SECONDS,
        )
        return done.returncode, done.stdout + done.stderr

    def __enter__(self) -> Self:
        with (self.root / "logs/start.log").open("wb") as log:
            self._process = subprocess.Popen(
                self._argv(), stdout=subprocess.DEVNULL, stderr=log
            )
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                break
            try:
                socket.create_connection(("127.0.0.1", self.ports["80"]), 1).close()
            except OSError:
                time.sleep(0.1)
            else:
                return self
        message = self._log("start")
        self.close()
        raise RuntimeError(f"openresty did not start: {message}")

    def __exit__(self, *_: object) -> None:
        self.stop()

    def stop(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.send_signal(signal.SIGQUIT)
            try:
                self._process.wait(START_SECONDS)
            finally:
                self._process.kill()

    def close(self) -> None:
        self.stop()
        self._refusing.close()
        self._tmp.cleanup()

    def send(self, request: Request, agent: str) -> int:
        """Send one request on a connection of its own.

        Args:
            request: the request.
            agent: its ``User-Agent``, which finds its access line again.

        Returns:
            The status code of the answer.
        """
        port = self.ports["443" if request.tls else "80"]
        headers = {
            "Host": request.host,
            "User-Agent": agent,
            "Connection": "close",
            **dict(request.headers),
        }
        head = "".join(f"{name}: {value}\r\n" for name, value in headers.items())
        with socket.create_connection(("127.0.0.1", port), START_SECONDS) as plain:
            connection = plain
            if request.tls:
                context = ssl.create_default_context()
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                connection = context.wrap_socket(plain, server_hostname=request.host)
            with connection:
                line = f"{request.method} {request.target} {request.protocol}"
                connection.sendall(f"{line}\r\n{head}\r\n".encode())
                with connection.makefile("rb") as answer:
                    return int(answer.readline().split()[1])

    def _log(self, name: str) -> str:
        return (self.root / f"logs/{name}.log").read_text(
            encoding="utf-8"
        )  # nocheck: cache-read the running proxy appends to its logs

    def access_log(self) -> list[str]:
        return self._log("access").splitlines()

    def access_lines(self) -> list[dict[str, str]]:
        """Return the fields of every access line.

        Raises:
            ValueError: a line does not have the documented format.
        """
        lines = []
        for line in self.access_log():
            match = LINE.fullmatch(line)
            if match is None:
                raise ValueError(f"access line in another format: {line}")
            lines.append(match.groupdict())
        return lines

    def error_log(self) -> str:
        return self._log("error")
