from __future__ import annotations

import json
import shutil
import ssl
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import jinja2

from tests.integration.infrastructure.kubernetes._render import render
from tests.integration.infrastructure.kubernetes._translate import (
    MEMBER,
    NETWORKS,
)
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.kubernetes.model import MANAGER, Context, WrittenFile
from utils.kubernetes.render import render as manifests
from utils.kubernetes.rights import declared_rights
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.tests.swarm.shape import TOPOLOGY_KEY, node_addresses

from ._visitors import DOMAIN

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.kubernetes.model import Rendered

PROXY = "svc-prx-openresty"
PROXY_DIR = PROJECT_ROOT / "roles" / PROXY
PROGRAM_DIR = PROJECT_ROOT / "roles/sys-ctl-mtn-cert-renew"
SERVICE = load_yaml_any(str(PROXY_DIR / ROLE_FILE_META_SERVICES))["openresty"]
SHARED_FILES = load_yaml_any(str(PROGRAM_DIR / ROLE_FILE_VARS_MAIN))[
    "CERT_RENEW_SHARED_FILES"
]
NGINX = Path(__file__).with_name("fixtures") / "nginx.conf"

ACCOUNT = "infinito:cert-renew"
LIVE = "/etc/letsencrypt/live/"
ARCHIVE = "/etc/letsencrypt/archive/"
CHAIN = "fullchain.pem"
KEY = "privkey.pem"
SHIPPED = "/opt/cert-renew-drill"
STATE = f"{SHIPPED}/state.json"
UNIT = "cert-renew-drill.service"
NAME_FILES = ("hosts", "resolv.conf")
READY = '{.status.conditions[?(@.type=="Ready")].status}'


def docker(*arguments: str, data: str | None = None) -> str:
    """
    Args:
        arguments: what docker is to do.
        data: what it reads from its input.

    Returns:
        Its output.

    Raises:
        AssertionError: it failed.
    """
    done = subprocess.run(
        ["docker", *arguments], input=data, capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise AssertionError(f"docker {' '.join(arguments)}: {done.stderr.strip()}")
    return done.stdout


def proxy_manifests(live: Path) -> Rendered:
    """
    Args:
        live: the certificate folder as it lies on the server that renews.

    Returns:
        What a deploy brings into the cluster for the proxy: the real role, with
        the public image it is built from and one page of its own.
    """
    _role, _variant, result = render((PROXY, 0))
    if "error" in result:
        raise AssertionError(result["error"])
    model = load_yaml_str(result["text"])
    model["services"]["openresty"]["image"] = f"{SERVICE['image']}:{SERVICE['version']}"
    single = WrittenFile(read_text(str(NGINX)).encode())
    certificates = {
        f"{DOMAIN}/{name}": WrittenFile(
            (live / DOMAIN / name).read_bytes(),  # nocheck: cache-read made by the test
            private=name == KEY,
        )
        for name in (CHAIN, KEY)
    }

    def written(path: str) -> dict[str, WrittenFile]:
        if path == LIVE:
            return certificates
        if path.endswith("/env"):
            return {"": WrittenFile(b"")}
        return {"": single} if path.endswith(".conf") else {"empty": WrittenFile(b"")}

    return manifests(
        model,
        Context(
            role=PROXY,
            volumes={},
            written=written,
            pids_limit=MEMBER["pod_pids_limit"],
            node_loss_seconds=MEMBER["node_loss_seconds"],
            entry=PROXY,
            closed_ranges=(),
            dns_rule=NETWORKS["NETWORK_KUBERNETES_DNS_RULE"],
            rights=declared_rights(PROXY, result["services"]),
        ),
    )


def account_manifests() -> str:
    environment = jinja2.Environment(
        undefined=jinja2.StrictUndefined,
        autoescape=jinja2.select_autoescape(default_for_string=False),
    )
    environment.filters["entity_name"] = entity_name
    template = read_text(str(PROGRAM_DIR / "templates/account.yml.j2"))
    return environment.from_string(template).render(
        cert_renew_access={"account": ACCOUNT}
    )


class Lab:
    """The k3s servers of CI, with the proxy on each of them.

    Args:
        env: the environment of the drill, with the names and addresses of the lab.
        scratch: an empty folder for the certificates and the program.

    Attributes:
        addresses: the address of each server that runs the proxy.
        first: the server that renews.
        other: a server that may be lost.
        port: the port the proxy serves HTTPS on.
        known: every certificate made so far, as one PEM text.
    """

    def __init__(self, env: Mapping[str, str], scratch: Path) -> None:
        self.addresses = node_addresses(
            env, env[TOPOLOGY_KEY], prefix=f"{env['SWARM_NAME']}-"
        )
        servers = env["SWARM_LAB_MANAGERS"].split()
        self.first, self.other = servers[0], servers[-1]
        self.port = SERVICE["ports"]["public"]["https"]
        self.scratch = scratch
        self.known = ""

    def kubectl(self, *arguments: str, data: str | None = None) -> str:
        call = [SERVICE["cert_renew"]["kubectl"], *arguments]
        return docker("exec", "--interactive", self.first, *call, data=data)

    def certify(self, *, fits: bool) -> str:
        """
        Args:
            fits: whether the key belongs to the certificate. nginx does not
                start with a key that does not.

        Returns:
            The new certificate on the server that renews, as PEM text.
        """
        folder = self.scratch / "live" / DOMAIN
        folder.mkdir(parents=True, exist_ok=True)
        chain, key = folder / CHAIN, folder / KEY
        openssl = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-noenc"]
        openssl += ["-days", "2", "-subj", f"/CN={DOMAIN}"]
        openssl += ["-addext", f"subjectAltName=DNS:{DOMAIN}"]
        made = [(key, chain)] if fits else [(key, chain), (key, folder / "other")]
        for key_file, chain_file in made:
            subprocess.run(
                [*openssl, "-keyout", str(key_file), "-out", str(chain_file)],
                capture_output=True,
                check=True,
            )
        (folder / "other").unlink(missing_ok=True)
        key.chmod(0o600)
        chain.chmod(0o644)
        docker("exec", self.first, "mkdir", "--parents", LIVE)
        docker("cp", f"{self.scratch / 'live'}/.", f"{self.first}:{LIVE}")
        certificate = chain.read_text()  # nocheck: cache-read made by the test
        self.known += certificate
        return ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(certificate))

    def deploy(self) -> None:
        shipped = self.scratch / "shipped"
        for source, name in (
            (PROGRAM_DIR / "files/python/script.py", "script.py"),
            *((PROJECT_ROOT / name, name) for name in SHARED_FILES),
        ):
            target = shipped / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)
        docker("exec", self.first, "mkdir", "--parents", SHIPPED)
        docker("cp", f"{shipped}/.", f"{self.first}:{SHIPPED}")
        rendered = proxy_manifests(self.scratch / "live")
        for part in (rendered.base, *rendered.waves):
            self.kubectl(
                "apply",
                "--server-side",
                "--force-conflicts",
                f"--field-manager={MANAGER}",
                "-f",
                "-",
                data=json.dumps({"apiVersion": "v1", "kind": "List", "items": part}),
            )
        self.kubectl("apply", "-f", "-", data=account_manifests())

    def start_renewal(self, seconds: int) -> subprocess.Popen[str]:
        """
        Args:
            seconds: how long the rollout may take.

        Returns:
            The program as it runs on the server that renews, in a unit of
            systemd as under the timer.
        """
        unit = [f"--unit={UNIT}", "--quiet", "--wait", "--pipe", "--collect"]
        program = [
            "python3",
            f"{SHIPPED}/script.py",
            f"--role={PROXY}",
            f"--workload={entity_name(PROXY)}",
            f"--folder={LIVE}",
            f"--archive={ARCHIVE}",
            f"--timeout={seconds}",
            f"--state={STATE}",
            f"--kubectl={SERVICE['cert_renew']['kubectl']}",
            f"--account={ACCOUNT}",
        ]
        return subprocess.Popen(
            ["docker", "exec", self.first, "systemd-run", *unit, *program],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def renew(self, seconds: int) -> tuple[int, str, str]:
        """
        Args:
            seconds: how long the rollout may take.

        Returns:
            The exit code of the program, its output and its errors.
        """
        with self.start_renewal(seconds) as run:
            output, errors = run.communicate()
        return run.returncode, output, errors

    def kill_renewal(self) -> None:
        docker("exec", self.first, "systemctl", "kill", "--signal=KILL", UNIT)

    def pods(self) -> list[str]:
        names = self.kubectl("get", "pods", "--namespace", PROXY, "--output=name")
        return names.splitlines()

    def misses(self, server: str) -> bool:
        """
        Args:
            server: the name of a server.

        Returns:
            Whether the cluster knows that it does not answer. A cluster that is
            choosing a new leader knows nothing for a moment.
        """
        try:
            reported = self.kubectl("get", "node", server, f"--output=jsonpath={READY}")
        except AssertionError:
            return False
        return reported == "Unknown"

    def switch_off(self, server: str, way: str) -> None:
        """
        Args:
            server: the name of a server.
            way: the command of docker. ``kill`` cuts the power, ``stop`` shuts
                the server down in order.
        """
        for name in NAME_FILES:
            docker("exec", server, "cp", f"/etc/{name}", f"/root/{name}.kept")
        docker(way, server)

    def switch_on(self, server: str) -> None:
        docker("start", server)
        for name in NAME_FILES:
            docker("exec", server, "cp", f"/root/{name}.kept", f"/etc/{name}")

    def clean(self) -> None:
        self.kubectl("delete", "namespace", PROXY, "--ignore-not-found")
        docker("exec", self.first, "rm", "-rf", SHIPPED, f"{LIVE}{DOMAIN}")
