import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from contextlib import suppress
from itertools import pairwise
from pathlib import Path

import jinja2

from utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-db-redis"
START = ROLE / "files" / "shell" / "ha_start.sh"
SENTINEL_START = ROLE / "files" / "shell" / "sentinel_start.sh"
FIXTURES = Path(__file__).with_name("fixtures") / "redis"
SERVER = shutil.which("redis-server")
CLIENT = shutil.which("redis-cli")
MASTER_NAME = "redis"
HOSTS = ("a", "b", "c")
FOUNDER = "a"
PARTIAL = ".infinito-ha-partial"
BEHIND = ".infinito-ha-behind"
KEYS = 500
WAITING = "waiting for the Sentinels"
ON_GITHUB = os.environ.get("GITHUB_ACTIONS") == "true"
FAST = ("info-period", "500", "publish-period", "500", "tilt-period", "2000")


def _free_port():
    with socket.socket() as probe:
        probe.bind(("", 0))
        return probe.getsockname()[1]


class Cluster:
    """Three Redis instances and three Sentinels as real processes, started by the wrappers of the role.

    Args:
        base: empty directory for the volumes, the logs and the rendered include.
    """

    down_after_ms = 3000
    failover_ms = 3000
    copy_delay_s = 0

    def __init__(self, base):
        self.base = Path(base)
        self.port, self.sentinel_port = _free_port(), _free_port()
        self.password = secrets.token_hex(8)
        self.replica_password = secrets.token_hex(8)
        self.sentinel_password = secrets.token_hex(8)
        self.processes = {}
        self.environments = {}
        self.bin = self.base / "bin"
        self.bin.mkdir()
        shutil.copy(FIXTURES / "bound" / "server.sh", self.bin / "redis-server")
        shutil.copy(FIXTURES / "bound" / "cli.sh", self.bin / "redis-cli")
        self.password_file = self.base / "sentinel.pass"
        self.password_file.write_text(self.sentinel_password, encoding="utf-8")
        for host in HOSTS:
            self.volume(host, "redis").mkdir()
            self.volume(host, "sentinel").mkdir()

    def address(self, host, kind):
        first = {"redis": 2, "sentinel": 5}[kind]
        return f"127.0.0.{first + HOSTS.index(host)}"

    def name(self, host, kind):
        """Returns: a host name without dots that getaddrinfo reads as an IPv4 address, so it needs no DNS."""
        return "0x" + socket.inet_aton(self.address(host, kind)).hex()

    def _names(self, kind):
        return " ".join(self.name(host, kind) for host in HOSTS)

    def host_of(self, name):
        return next((host for host in HOSTS if self.name(host, "redis") == name), name)

    def volume(self, host, kind):
        return self.base / f"{kind}-{host}"

    def log(self, host, kind):
        """Returns: what the process wrote since its last start."""
        path = self.base / f"{kind}-{host}.log"
        return path.read_text(encoding="utf-8")  # nocheck: cache-read  a live log

    def _include(self, host):
        template = jinja2.Environment(
            autoescape=True,
            loader=jinja2.FileSystemLoader(str(ROLE / "templates")),
        ).get_template("infinito.conf.j2")
        path = self.base / f"infinito-{host}.conf"
        rendered = template.render(
            REDIS_PASSWORD=self.password,
            REDIS_SENTINEL_USER="sentinel",
            REDIS_SENTINEL_PASSWORD=self.sentinel_password,
            REDIS_HAPROXY_CHECK_USER="haproxy-check",
            REDIS_HAPROXY_CHECK_PASSWORD=secrets.token_hex(8),
            REDIS_REPLICA_USER="replica",
            REDIS_REPLICA_PASSWORD=self.replica_password,
            REDIS_MAXMEMORY_MB=64,
            REDIS_MIN_REPLICAS_TO_WRITE=1,
            REDIS_MIN_REPLICAS_MAX_LAG=10,
        )
        path.write_text(
            rendered.replace("dir /data", f"dir {self.volume(host, 'redis')}")
            + f"\nrepl-diskless-sync-delay {self.copy_delay_s}\n",
            encoding="utf-8",
        )
        return path

    def _environment(self, host, kind, **settings):
        return {
            **os.environ,
            **{key: str(value) for key, value in settings.items()},
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "REAL_REDIS_SERVER": SERVER,
            "REAL_REDIS_CLI": CLIENT,
            "BIND_ADDRESS": self.address(host, kind),
        }

    def _spawn(self, host, kind, script, env):
        self.environments[kind, host] = env
        with (self.base / f"{kind}-{host}.log").open("w", encoding="utf-8") as log:
            self.processes[kind, host] = subprocess.Popen(
                ["setpriv", "--pdeathsig", "KILL", "sh", str(script)],
                env=env,
                cwd=self.volume(host, kind),
                stdout=log,
                stderr=log,
                start_new_session=True,
            )

    def start_redis(self, host):
        env = self._environment(
            host,
            "redis",
            REDIS_PASSWORD=self.password,
            REDIS_HA_SELF=self.name(host, "redis"),
            REDIS_HA_BOOTSTRAP=self.name(FOUNDER, "redis"),
            REDIS_HA_MASTER_NAME=MASTER_NAME,
            REDIS_HA_INSTANCES=self._names("redis"),
            REDIS_HA_SENTINELS=self._names("sentinel"),
            REDIS_HA_INCLUDE=self._include(host),
            REDIS_HA_CONF=self.volume(host, "redis") / "redis.conf",
            REDIS_HA_PORT=self.port,
            REDIS_HA_SENTINEL_PORT=self.sentinel_port,
            REDIS_HA_SENTINEL_PASSWORD_FILE=self.password_file,
        )
        self._spawn(host, "redis", START, env)

    def sentinel_environment(self, host):
        """Returns: the environment of the Sentinel container of this host."""
        return self._environment(
            host,
            "sentinel",
            SENTINEL_SELF=self.name(host, "sentinel"),
            SENTINEL_PEERS=" ".join(
                self.name(h, "sentinel") for h in HOSTS if h != host
            ),
            SENTINEL_INSTANCES=self._names("redis"),
            SENTINEL_MASTER_NAME=MASTER_NAME,
            SENTINEL_BOOTSTRAP=self.name(FOUNDER, "redis"),
            SENTINEL_AUTH_USER="sentinel",
            SENTINEL_PASSWORD_FILE=self.password_file,
            SENTINEL_CONF=self.volume(host, "sentinel") / "sentinel.conf",
            SENTINEL_QUORUM=2,
            SENTINEL_DOWN_AFTER_MS=self.down_after_ms,
            SENTINEL_FAILOVER_MS=self.failover_ms,
            SENTINEL_PARALLEL_SYNCS=1,
            SENTINEL_PEER_WAIT_S=4,
            SENTINEL_PORT=self.sentinel_port,
            REDIS_PORT=self.port,
        )

    def start_sentinel(self, host):
        """Returns: whether the Sentinel answers and works in the short periods."""
        self._spawn(host, "sentinel", SENTINEL_START, self.sentinel_environment(host))
        return wait_for(lambda: self.sentinel(host, "DEBUG", *FAST) == "OK")

    def install(self):
        """Returns: whether a first install ends with one master and Sentinels that know each other and two replicas that may lead."""
        for host in HOSTS:
            self.start_redis(host)
            self.start_sentinel(host)
        return (
            wait_for(self.settled)
            and wait_for(lambda: {self.known(h) for h in HOSTS} == {("2", "2")})
            and wait_for(lambda: {self.candidates(h) for h in HOSTS} == {2})
        )

    def kill(self, host, kind):
        process = self.processes.pop((kind, host))
        del self.environments[kind, host]
        with suppress(ProcessLookupError):
            os.killpg(process.pid, 9)
        process.wait()

    def stop_all(self):
        for kind, host in list(self.processes):
            self.kill(host, kind)

    def lose_disk(self, host, kind):
        shutil.rmtree(self.volume(host, kind))
        self.volume(host, kind).mkdir()

    def _cli(self, address, port, password, *words):
        try:
            run = subprocess.run(
                [CLIENT, "-h", address, "-p", str(port), "--raw", *words],
                env={**os.environ, "REDISCLI_AUTH": password},
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ""
        return run.stdout.strip() if run.returncode == 0 else ""

    def redis(self, host, *words):
        return self._cli(self.address(host, "redis"), self.port, self.password, *words)

    def sentinel(self, host, *words):
        return self._cli(
            self.address(host, "sentinel"),
            self.sentinel_port,
            self.sentinel_password,
            "SENTINEL",
            *words,
        )

    def named(self, host):
        """Returns: the host whose Redis the Sentinel of this host names as master."""
        answer = self.sentinel(host, "get-master-addr-by-name", MASTER_NAME)
        return self.host_of(answer.split("\n")[0])

    def info(self, host):
        lines = self.redis(host, "INFO", "replication").splitlines()
        return dict(line.strip().split(":", 1) for line in lines if ":" in line)

    def masters(self):
        return [h for h in HOSTS if self.info(h).get("role") == "master"]

    def partial(self):
        """Returns: the hosts whose volume is marked as one without a complete first copy."""
        return [h for h in HOSTS if (self.volume(h, "redis") / PARTIAL).exists()]

    def is_behind(self, host):
        """Returns: whether the volume is marked as one that a failover passed by."""
        return (self.volume(host, "redis") / BEHIND).exists()

    def _watched(self, host):
        words = self.sentinel(host, "MASTER", MASTER_NAME).splitlines()
        return dict(zip(words[::2], words[1::2], strict=False))

    def watched(self, host):
        """Returns: the host whose Redis the Sentinel of this host watches as master, the one of before until its failover is over."""
        return self.host_of(self._watched(host).get("ip"))

    def known(self, host):
        """Returns: how many replicas and how many other Sentinels the Sentinel of this host knows."""
        facts = self._watched(host)
        return facts.get("num-slaves"), facts.get("num-other-sentinels")

    def candidates(self, host):
        """Returns: how many replicas the Sentinel of this host may promote by their priority."""
        words = self.sentinel(host, "REPLICAS", MASTER_NAME).splitlines()
        return sum(
            key == "slave-priority" and value != "0" for key, value in pairwise(words)
        )

    def keys(self, host):
        return self.redis(host, "DBSIZE")

    def _follows(self, info, master):
        return (
            info.get("role") == "slave"
            and info["master_link_status"] == "up"
            and self.host_of(info["master_host"]) == master
        )

    def settled(self, *hosts):
        """Returns: whether these hosts hold exactly one master and all others are its synced replicas."""
        infos = {host: self.info(host) for host in hosts or HOSTS}
        masters = [h for h, info in infos.items() if info.get("role") == "master"]
        return len(masters) == 1 and all(
            self._follows(info, masters[0])
            for host, info in infos.items()
            if host != masters[0]
        )

    def fill(self, host, count):
        pairs = [word for i in range(count) for word in (f"key:{i}", str(i))]
        self.redis(host, "MSET", *pairs)


def wait_for(condition, seconds=90):
    """Returns: whether the condition came true within the seconds."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.2)
    return bool(condition())


@unittest.skipUnless(
    (SERVER and CLIENT) or ON_GITHUB, "redis-server and redis-cli are required"
)
class ClusterCase:
    down_after_ms = Cluster.down_after_ms

    def setUp(self):
        self.assertTrue(SERVER and CLIENT, "CI has to install redis-server")
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.cluster = Cluster(base.name)
        self.cluster.down_after_ms = self.down_after_ms
        self.addCleanup(self.cluster.stop_all)

    def install(self):
        self.assertTrue(self.cluster.install(), "the first install did not settle")

    def only_master(self):
        """Returns: the master, read until exactly one host answers as one."""
        found = []

        def single():
            found[:] = self.cluster.masters()
            return len(found) == 1

        self.assertTrue(wait_for(single), found)
        return found[0]

    def fill(self):
        master = self.only_master()
        self.cluster.fill(master, KEYS)
        self.assertTrue(wait_for(lambda: self.all_hold_the_keys(*HOSTS)))
        return master

    def all_hold_the_keys(self, *hosts):
        return {self.cluster.keys(host) for host in hosts} == {str(KEYS)}

    def restart(self, host):
        self.cluster.kill(host, "redis")
        self.cluster.start_redis(host)

    def restart_empty(self, host):
        self.cluster.kill(host, "redis")
        self.cluster.lose_disk(host, "redis")
        self.cluster.start_redis(host)

    def lose_host(self, host):
        for kind in ("redis", "sentinel"):
            self.cluster.kill(host, kind)

    def replace_host(self, host):
        for kind in ("redis", "sentinel"):
            self.cluster.lose_disk(host, kind)
        self.cluster.start_sentinel(host)
        self.cluster.start_redis(host)

    def wait_for_a_refused_failover(self):
        """A Sentinel tried a failover and found no replica that may lead."""
        self.assertTrue(
            wait_for(
                lambda: any(
                    "no-good-slave" in self.cluster.log(host, "sentinel")
                    for host in HOSTS
                )
            )
        )

    def assert_watched(self, master, *hosts):
        """The Sentinels of these hosts have all moved on to this master, so each names it after a restart too."""
        self.assertTrue(
            wait_for(
                lambda: all(self.cluster.watched(host) == master for host in hosts)
            ),
            {host: self.cluster.watched(host) for host in hosts},
        )

    def assert_waits(self, *hosts):
        for host in hosts:
            self.assertTrue(
                wait_for(lambda h=host: WAITING in self.cluster.log(h, "redis")), host
            )

    def assert_recovers(self, *hosts, without=()):
        """The hosts end as one cluster that still holds every key, and none of `without` is its master."""
        self.assertTrue(
            wait_for(
                lambda: self.cluster.settled(*hosts) and self.all_hold_the_keys(*hosts)
            ),
            {
                host: (self.cluster.info(host), self.cluster.keys(host))
                for host in hosts
            },
        )
        self.assertFalse(set(self.cluster.masters()) & set(without))
