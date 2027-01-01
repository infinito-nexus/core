"""Take the disk of the MariaDB founder away and count the rows afterwards, with the role's real image.

External, because it pulls the MariaDB and etcd images from their registries
and builds the role's image with packages from the Debian mirrors.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from jinja2 import Environment, FileSystemLoader

from utils.annotations.message import notice, warning
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT
from .test_e2e_playwright_spec_secrets_masked import NETWORK_FAILURE

if TYPE_CHECKING:
    from collections.abc import Callable

ROLE = PROJECT_ROOT / "roles" / "svc-db-mariadb"
STORE = PROJECT_ROOT / "roles" / "svc-dcs-etcd"
DATADIR = "/var/lib/mysql"
MARKS = {
    name: f"{DATADIR}/.infinito-ha-{name}" for name in ("bootstrap", "ready", "partial")
}
SECRETS = "/run/secrets/mariadb"
SOCKET = "/run/mysqld/mysqld.sock"
WRITER_PORT, SEED_PORT = 8009, 4444
CREATING = "no other instance holds data; creating a new database"
WAITING = "no copy and no word that it is empty"
ROWS = ["1", "2", "3"]
FETCH_SECONDS = 600
START_SECONDS = 180
COMMAND_SECONDS = 60
TITLE = "MariaDB HA lost disk"
WRITER_URL = f"http://127.0.0.1:{WRITER_PORT}/writer"
FIXTURES = Path(__file__).with_name("fixtures") / "mariadb_lost_disk"
COUNT_WRITERS = PROJECT_ROOT / "roles/sys-svc-compose/files/python/writer_count.py"
PROBE = ROLE / "files/sql/health_probe.sql"


def blocker() -> str:
    if os.environ.get("ACT"):
        return "ACT is set: act runs no nested containers"
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return (
            "GITHUB_ACTIONS is not true: this runs in the 🧪 Test job of"
            " .github/workflows/call-test.yml, suite lint-external"
        )
    if not shutil.which("docker"):
        return "docker is not in PATH"
    return ""


BLOCKER = blocker()


def service(role: Path, name: str) -> dict:
    return load_yaml_any(str(role / ROLE_FILE_META_SERVICES))[name]


def render(template: str, **variables: object) -> str:
    environment = Environment(  # noqa: S701 - SQL, option files and a Dockerfile, no HTML
        loader=FileSystemLoader([ROLE / "templates", FIXTURES, PROJECT_ROOT]),
        keep_trailing_newline=True,
    )
    environment.filters["bool"] = bool
    environment.filters["path_join"] = "/".join
    return environment.get_template(template).render(**variables)


def write_context(target: Path) -> None:
    """Write the build context the role renders for its HA image."""
    parts = target / "ha"
    shutil.copytree(
        PROJECT_ROOT / "roles/sys-svc-engine/files/python/infinito_elector",
        parts / "infinito_elector",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(ROLE / "files/shell/ha_entrypoint.sh", parts)
    shutil.copy(ROLE / "files/python/seed_relay.py", parts)
    (target / "Dockerfile").write_text(
        render(
            "Dockerfile.j2",
            MARIADB_HA=True,
            MARIADB_HA_CONTEXT_DIR="ha",
            DB_ELECTOR_DIR="/opt/db-elector",
            MARIADB_SEED_RELAY="/opt/db-elector/seed_relay.py",
        ),
        encoding="utf-8",
    )


def attempt(*argv: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["docker", *argv],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=COMMAND_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        late = f"no end within {COMMAND_SECONDS} s"
        return subprocess.CompletedProcess(argv, 124, stdout="", stderr=late)


def docker(*argv: str, stdin: str | None = None) -> None:
    done = attempt(*argv, stdin=stdin)
    if done.returncode != 0:
        raise AssertionError(f"docker {argv[0]} failed: {done.stderr.strip()}")


class Cluster:
    """The role's instances, each with a volume of its own, beside one etcd member.

    Args:
        case: the test case that cleans up.
        image: the role's HA image.
        size: number of instances; the first one is the founder.
        work: directory for the files the instances mount.
    """

    def __init__(
        self, case: unittest.TestCase, image: str, size: int, work: Path
    ) -> None:
        self.case = case
        self.image = image
        self.name = f"infinito-lost-disk-{size}-{secrets.token_hex(4)}"
        self.hosts = [f"h{number}" for number in range(1, size + 1)]
        self.founder = self.hosts[0]
        self.password = secrets.token_hex(16)
        self.files = work / self.name
        self.files.mkdir()
        self.write_files()
        docker("network", "create", self.name)
        case.addCleanup(attempt, "network", "rm", self.name)
        self.start_etcd()
        for host in self.hosts:
            self.start(host)

    def container(self, host: str) -> str:
        return f"{self.name}-{host}"

    def write_files(self) -> None:
        for name, user in (("root.cnf", "root"), ("elector.cnf", "elector")):
            (self.files / name).write_text(
                render(
                    "ha/client.cnf.j2",
                    ha_client_user=user,
                    ha_client_password=self.password,
                ),
                encoding="utf-8",
            )
        (self.files / "password").write_text(self.password, encoding="utf-8")
        shutil.copy(ROLE / "files/sql/ensure_health_identity.sql", self.files)
        (self.files / "server.cnf").write_text(
            render("ha/ha-server.cnf.j2", IS_KUBERNETES_MODE=False), encoding="utf-8"
        )
        self.files.chmod(0o755)
        for path in self.files.iterdir():
            path.chmod(0o444)

    def start_etcd(self) -> None:
        declared = service(STORE, "etcd")
        name = self.container("etcd")
        docker(
            *["run", "--detach", "--name", name, "--network", self.name],
            *["--network-alias", "etcd", f"{declared['image']}:{declared['version']}"],
            *["etcd", "--data-dir=/tmp/etcd"],
            "--listen-client-urls=http://0.0.0.0:2379",
            "--advertise-client-urls=http://etcd:2379",
        )
        self.case.addCleanup(attempt, "rm", "--force", "--volumes", name)
        ctl = ["exec", name, "etcdctl"]
        self.wait(
            lambda: attempt(*ctl, "endpoint", "health").returncode == 0,
            "etcd answers",
            "etcd",
        )
        docker(*ctl, "user", "add", f"root:{self.password}")
        docker(*ctl, "user", "grant-role", "root", "root")
        docker(*ctl, "auth", "enable")

    def start(self, host: str) -> None:
        name = self.container(host)
        environment = {
            "MARIADB_ROOT_PASSWORD": self.password,
            "MARIADB_HA_BOOTSTRAP": "1" if host == self.founder else "0",
            "MARIADB_SEED_PORT": SEED_PORT,
            "ELECTOR_ENGINE": "mariadb",
            "ELECTOR_HOST_ID": host,
            "ELECTOR_PEERS": ",".join(self.hosts),
            "ELECTOR_PEER_TEMPLATE": "peer-{engine}-{host}",
            "ELECTOR_ETCD_ENDPOINTS": "http://etcd:2379",
            "ELECTOR_ETCD_USER": "root",
            "ELECTOR_ETCD_PASSWORD_FILE": f"{SECRETS}/password",
            "ELECTOR_KEY": "/infinito/mariadb/writer",
            "ELECTOR_PORT": WRITER_PORT,
            "ELECTOR_SEED_PORT": SEED_PORT,
            "ELECTOR_SEED_RELAY": "/opt/db-elector/seed_relay.py",
            "ELECTOR_MARIADB_SOCKET": SOCKET,
            "ELECTOR_MARIADB_LOCAL_USER": "mysql",
            "ELECTOR_MARIADB_DEFAULTS_FILE": f"{SECRETS}/elector.cnf",
            "ELECTOR_REPLICATION_USER": "replication",
            "ELECTOR_REPLICATION_PASSWORD_FILE": f"{SECRETS}/password",
        }
        mounts = {
            f"{self.files}/server.cnf": "/etc/mysql/conf.d/zz-infinito-ha.cnf",
            str(self.files): SECRETS,
        }
        docker(
            *["run", "--detach", "--name", name, "--network", self.name],
            *[
                "--restart=always",
                "--network-alias",
                f"peer-mariadb-{host}",
                "--volume",
                f"{name}:{DATADIR}",
            ],
            *(f"--volume={source}:{path}:ro" for source, path in mounts.items()),
            *(f"--env={key}={value}" for key, value in environment.items()),
            *[self.image, "mariadbd", "--binlog-format=ROW"],
            f"--init-file={SECRETS}/ensure_health_identity.sql",
            f"--server-id={self.hosts.index(host) + 1}",
        )
        self.case.addCleanup(attempt, "volume", "rm", "--force", name)
        self.case.addCleanup(attempt, "rm", "--force", name)

    def lose_disk(self, host: str) -> None:
        name = self.container(host)
        docker("rm", "--force", name)
        docker("volume", "rm", name)

    def execute(self, host: str, *argv: str) -> bool:
        return attempt("exec", self.container(host), *argv).returncode == 0

    def client(self, host: str) -> list[str]:
        options = [f"--defaults-extra-file={SECRETS}/root.cnf", "-N", "-B"]
        return ["exec", "--interactive", self.container(host), "mariadb", *options]

    def ask(self, host: str, query: Path) -> list[str]:
        return attempt(*self.client(host), stdin=read_text(str(query))).stdout.split()

    def log(self, host: str) -> str:
        done = attempt("logs", self.container(host))
        return done.stdout + done.stderr

    def is_writer(self, host: str) -> bool:
        command = ["exec", "--interactive", self.container(host), "python3", "-"]
        count = attempt(*command, WRITER_URL, stdin=read_text(str(COUNT_WRITERS)))
        return count.returncode == 0

    def has(self, host: str, mark: str) -> bool:
        return self.execute(host, "test", "-e", MARKS[mark])

    def wait(self, condition: Callable[[], bool], what: str, host: str) -> None:
        end = time.monotonic() + START_SECONDS
        while not condition():
            if time.monotonic() > end:
                tail = "\n".join(self.log(host).splitlines()[-30:])
                self.case.fail(f"not within {START_SECONDS} s: {what}\n{tail}")
            time.sleep(2)

    def wait_for_copy(self, host: str) -> None:
        self.wait(lambda: self.has(host, "ready"), f"{host} holds a copy", host)

    def wait_for_rows(self, host: str) -> None:
        self.wait(lambda: self.rows(host) == ROWS, f"{host} holds the rows", host)

    def bootstrap(self) -> None:
        """Do what the deploy does on a first install: users, marks, copies, majority."""
        founder = self.founder
        self.wait(
            lambda: (
                not self.has(founder, "partial") and self.ask(founder, PROBE) == ["1"]
            ),
            "the founder created the database",
            founder,
        )
        users = render(
            "first_users.sql.j2",
            password=self.password,
            MARIADB_HA_PEER_HOSTS=["%"],
            MARIADB_REPLICATION_USER="replication",
            MARIADB_ELECTOR_USER="elector",
            MARIADB_ELECTOR_LOCAL_USER="mysql",
        )
        docker(*self.client(founder), stdin=users)
        self.let_write_alone(founder, "ready")
        for host in self.hosts[1:]:
            self.wait_for_copy(host)
        self.require_majority(founder)

    def let_write_alone(self, host: str, *marks: str) -> None:
        paths = [MARKS[mark] for mark in ("bootstrap", *marks)]
        self.case.assertTrue(self.execute(host, "touch", *paths))
        self.wait(lambda: self.is_writer(host), f"{host} is the writer", host)

    def require_majority(self, host: str) -> None:
        self.case.assertTrue(self.execute(host, "rm", "-f", MARKS["bootstrap"]))

    def writers(self) -> list[str]:
        return [host for host in self.hosts if self.is_writer(host)]

    def rows(self, host: str) -> list[str]:
        return self.ask(host, FIXTURES / "read_rows.sql")


@unittest.skipIf(BLOCKER, BLOCKER)
class TestFounderWithALostDisk(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.work.chmod(0o755)
        self.image = f"infinito-lost-disk:{secrets.token_hex(4)}"
        context = self.work / "context"
        context.mkdir()
        write_context(context)
        declared = service(ROLE, "mariadb")
        self.fetch(
            *["build", "--tag", self.image],
            f"--build-arg=MARIADB_IMAGE={declared['image']}",
            f"--build-arg=MARIADB_VERSION={declared['version']}",
            str(context),
        )
        self.addCleanup(attempt, "image", "rm", "--force", self.image)
        store = service(STORE, "etcd")
        self.fetch("pull", "--quiet", f"{store['image']}:{store['version']}")

    def fetch(self, *argv: str) -> None:
        """Run a docker step that reaches a registry; a network failure skips the case."""
        try:
            done = subprocess.run(
                ["docker", *argv],
                capture_output=True,
                text=True,
                timeout=FETCH_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self.skip(f"docker {argv[0]} timed out after {FETCH_SECONDS} s")
        if done.returncode == 0:
            return
        reason = done.stderr.strip()[-300:]
        if NETWORK_FAILURE.search(done.stderr):
            self.skip(f"docker {argv[0]} failed: {reason}")
        self.fail(f"docker {argv[0]} failed: {reason}")

    def skip(self, reason: str) -> None:
        warning(f"the real run was skipped: {reason}", title=TITLE)
        self.skipTest(reason)

    def cluster_with_rows(self, size: int) -> Cluster:
        cluster = Cluster(self, self.image, size, self.work)
        cluster.bootstrap()
        self.assertIn(CREATING, cluster.log(cluster.founder))
        docker(
            *cluster.client(cluster.founder),
            stdin=read_text(str(FIXTURES / "create_rows.sql")),
        )
        for host in cluster.hosts:
            cluster.wait_for_rows(host)
        return cluster

    def assert_founder_copied(self, cluster: Cluster) -> None:
        founder = cluster.founder
        cluster.wait_for_rows(founder)
        self.assertNotIn(CREATING, cluster.log(founder))
        cluster.wait(lambda: len(cluster.writers()) == 1, "one writer", founder)
        notice(
            f"{len(cluster.hosts)} instances: {len(ROWS)} rows on the founder after it"
            " lost its disk, one writer",
            title=TITLE,
        )

    def test_three_instances_give_the_rows_back_without_help(self) -> None:
        cluster = self.cluster_with_rows(3)
        cluster.lose_disk(cluster.founder)
        cluster.start(cluster.founder)
        self.assert_founder_copied(cluster)

    def test_two_instances_give_the_rows_back_once_the_survivor_may_write_alone(
        self,
    ) -> None:
        cluster = self.cluster_with_rows(2)
        founder, survivor = cluster.hosts
        cluster.lose_disk(founder)
        cluster.start(founder)
        cluster.wait(
            lambda: cluster.log(founder).count(WAITING) >= 3,
            "the founder waits for the survivor",
            founder,
        )
        self.assertNotIn(CREATING, cluster.log(founder))
        cluster.let_write_alone(survivor)
        cluster.wait_for_copy(founder)
        cluster.require_majority(survivor)
        self.assert_founder_copied(cluster)


if __name__ == "__main__":
    unittest.main()
