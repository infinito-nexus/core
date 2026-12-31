from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Self

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.invocations import (
    CONSTRUCTOR_STAGE,
    DESTRUCTOR_STAGE,
    STAGES_DIR,
    included_roles,
    iter_tasks,
)
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures"
HEADERS_MODULE = Path("/usr/lib/nginx/modules/ngx_http_headers_more_filter_module.so")
SHARED = "192.0.2.100"
VISITOR = "192.0.2.200"
FRONT_PROXY = "192.0.2.201"
APP_PORT = 8080
ROLE_VARS = PROJECT_ROOT / "roles" / "svc-net-keepalived" / ROLE_FILE_VARS_MAIN
HEALTH_NAME = load_yaml_any(str(ROLE_VARS))["KEEPALIVED_HEALTH_NAME"]

STUB_ROLES = {
    "sys-svc-webserver-core": [
        {"ansible.builtin.assert": {"that": "proxy_deploys"}},
        {
            "ansible.builtin.include_tasks": str(
                PROJECT_ROOT / "tasks" / "utils" / "load" / "handlers.yml"
            ),
            "vars": {"handler_role_name": "svc-prx-openresty"},
        },
    ],
}

NGINX = """
load_module {module};
worker_processes 1;
pid {root}/nginx.pid;
error_log {root}/error.log info;
events {{ worker_connections 64; }}
http {{
  access_log off;
  client_body_temp_path {root}/tmp;
  proxy_temp_path {root}/tmp;
  fastcgi_temp_path {root}/tmp;
  uwsgi_temp_path {root}/tmp;
  scgi_temp_path {root}/tmp;
  include {root}/global/*.conf;
  server {{
    listen 80 default_server;
    return 404;
  }}
  server {{
    listen 80;
    server_name app.invalid;
    location / {{
      proxy_pass http://127.0.0.1:{port};
      {headers}
    }}
  }}
}}
"""


def missing_tools() -> str:
    """
    Returns:
        Why the lab cannot run on this machine, or ``""`` when it can.
    """
    for tool in ("ip", "sysctl", "nginx", "keepalived", "curl", "ansible-playbook"):
        if shutil.which(tool) is None:
            return f"{tool} is not installed"
    if not HEADERS_MODULE.is_file():
        return f"{HEADERS_MODULE} is not installed"
    name = f"kaprobe{os.getpid()}"
    created = subprocess.run(
        ["ip", "netns", "add", name], capture_output=True, text=True, check=False
    )
    if created.returncode != 0:
        return f"cannot create a network namespace: {created.stderr.strip()}"
    subprocess.run(["ip", "netns", "del", name], check=True)
    return ""


def _run(argv: list[str]) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{argv} failed: {result.stdout}{result.stderr}")
    return result.stdout


def _app_headers() -> str:
    environment = Environment(
        loader=FileSystemLoader(PROJECT_ROOT),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return environment.get_template(
        "roles/sys-svc-proxy/templates/headers/forwarded_base.conf.j2"
    ).render()


class Server:
    """
    Args:
        lab: the lab the server belongs to.
        number: 1 for the first server; gives it its name and address.
    """

    def __init__(self, lab: Lab, number: int) -> None:
        self.lab = lab
        self.name = f"server-{number}"
        self.address = f"192.0.2.{10 + number}"
        self.netns = f"{lab.prefix}s{number}"
        self.port = f"{lab.prefix}p{number}"
        self.root = lab.work / self.name
        self.app: subprocess.Popen | None = None
        for directory in ("global", "tmp", "bin"):
            (self.root / directory).mkdir(parents=True)
        for tool in ("systemctl", "container"):
            (self.root / "bin" / tool).symlink_to(FIXTURES / f"{tool}.sh")
        self.files = {
            "KEEPALIVED_CONF": self.root / "keepalived.conf",
            "KEEPALIVED_DROPIN": self.root / "dropin" / "infinito.conf",
            "KEEPALIVED_PROXY_CONF": self.root / "global" / "keepalived.conf",
            "KEEPALIVED_PROXY_LOADED": self.root / "loaded.conf",
            "KEEPALIVED_SYSCTL_FILE": self.root / "sysctl" / "99-keepalived.conf",
        }
        self.nginx_conf = self.root / "nginx.conf"
        self.nginx_conf.write_text(
            NGINX.format(
                module=HEADERS_MODULE,
                root=self.root,
                port=APP_PORT,
                headers=_app_headers(),
            )
        )

    def inside(self, *argv: str) -> list[str]:
        return ["ip", "netns", "exec", self.netns, *argv]

    def boot(self) -> None:
        _run(self.inside("nginx", "-c", str(self.nginx_conf), "-p", str(self.root)))
        self.app = subprocess.Popen(
            self.inside(sys.executable, str(HERE / "_app.py"), self.name, str(APP_PORT))
        )

    def systemctl(self, command: str) -> None:
        subprocess.run(
            self.inside(str(FIXTURES / "systemctl.sh"), command, "keepalived"),
            env={**os.environ, "LAB_SERVER": str(self.root)},
            check=True,
        )

    def holds_shared(self) -> bool:
        listing = json.loads(_run(self.inside("ip", "-json", "address", "show")))
        return self.lab.shared["address"] in {
            entry["local"] for link in listing for entry in link["addr_info"]
        }

    def can_bind_shared(self) -> bool:
        bound = subprocess.run(
            self.inside(sys.executable, str(HERE / "_bind.py"), SHARED),
            capture_output=True,
            check=False,
        )
        return bound.returncode == 0

    def cable(self, state: str) -> None:
        """
        Args:
            state: ``up`` or ``down``, the state of the switch port.
        """
        _run(self.lab.inside("ip", "link", "set", self.port, state))

    def power_off(self) -> None:
        self.cable("down")
        for pid in _run(["ip", "netns", "pids", self.netns]).split():
            os.kill(int(pid), signal.SIGKILL)
        self.app.wait()

    def power_on(self) -> None:
        subprocess.run(
            self.inside("ip", "address", "del", f"{SHARED}/32", "dev", "eth0"),
            capture_output=True,
            check=False,
        )
        self.cable("up")
        self.boot()
        self.systemctl("start")

    def reload_proxy(self) -> None:
        conf = ("-c", str(self.nginx_conf), "-p", str(self.root))
        _run(self.inside("nginx", *conf, "-s", "reload"))

    def signal_proxy(self, number: signal.Signals) -> None:
        """
        Args:
            number: SIGSTOP leaves a proxy that accepts connections and never
                answers, SIGCONT heals it.
        """
        pid_file = self.root / "nginx.pid"
        master = pid_file.read_text().strip()  # nocheck: cache-read rewritten per start
        for pid in (master, *_run(["pgrep", "-P", master]).split()):
            os.kill(int(pid), number)


class Lab:
    """
    Args:
        work: the empty directory everything lives in.
        servers: how many servers share the address.
        trusted_proxies: the role's ``networks.shared.trusted_proxies``.
    """

    def __init__(self, work: Path, servers: int, trusted_proxies: list[str]) -> None:
        self.work = work
        self.prefix = f"ka{os.getpid()}"
        self.netns = f"{self.prefix}lan"
        self.servers = [Server(self, number) for number in range(1, servers + 1)]
        self.shared = {
            "address": SHARED,
            "router_id": 51,
            "members": [
                {"host": s.name, "interface": "eth0", "address": s.address}
                for s in self.servers
            ],
            "trusted_proxies": trusted_proxies,
        }
        self.whitelist: list[str] = []
        self._write_stubs()

    def __enter__(self) -> Self:
        try:
            self._start()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        present = _run(["ip", "netns", "list"]).split()
        for server in self.servers:
            if server.netns not in present:
                continue
            for pid in _run(["ip", "netns", "pids", server.netns]).split():
                os.kill(int(pid), signal.SIGKILL)
            if server.app is not None:
                server.app.wait()
            _run(["ip", "netns", "del", server.netns])
        if self.netns in present:
            _run(["ip", "netns", "del", self.netns])

    def inside(self, *argv: str) -> list[str]:
        return ["ip", "netns", "exec", self.netns, *argv]

    def _write_stubs(self) -> None:
        for role, tasks in STUB_ROLES.items():
            path = self.work / "roles" / role / ROLE_FILE_TASKS_MAIN
            path.parent.mkdir(parents=True)
            dump_yaml(path, tasks)
        for path in ("tasks", "roles/svc-prx-openresty"):
            (self.work / path).symlink_to(PROJECT_ROOT / path)

    def _start(self) -> None:
        _run(["ip", "netns", "add", self.netns])
        _run(self.inside("ip", "link", "add", "lan", "type", "bridge"))
        _run(self.inside("ip", "address", "add", f"{VISITOR}/24", "dev", "lan"))
        _run(self.inside("ip", "address", "add", f"{FRONT_PROXY}/24", "dev", "lan"))
        _run(self.inside("ip", "link", "set", "lan", "up"))
        for server in self.servers:
            _run(["ip", "netns", "add", server.netns])
            _run(
                self.inside(
                    *("ip", "link", "add", server.port, "type", "veth"),
                    *("peer", "name", "eth0", "netns", server.netns),
                )
            )
            _run(self.inside("ip", "link", "set", server.port, "master", "lan", "up"))
            _run(server.inside("ip", "link", "set", "lo", "up"))
            _run(
                server.inside(
                    "ip", "address", "add", f"{server.address}/24", "dev", "eth0"
                )
            )
            _run(server.inside("ip", "link", "set", "eth0", "up"))
            server.boot()

    def _write_inventory(self, server: Server, groups: list[str]) -> Path:
        inventory = self.work / f"{server.name}.inventory.yml"
        host = {
            "ansible_connection": "local",
            "ansible_python_interpreter": sys.executable,
        }
        children = {group: {"hosts": {server.name: {}}} for group in groups}
        dump_yaml(
            inventory, {"all": {"hosts": {server.name: host}, "children": children}}
        )
        return inventory

    def _write_playbook(self, server: Server, tasks: list[dict]) -> Path:
        playbook = self.work / f"{server.name}.playbook.yml"
        play = {
            "hosts": "all",
            "gather_subset": ["!all", "!min", "network", "pkg_mgr"],
            "vars": {
                "IS_STACK_HOST": True,
                "IS_COMPOSE_MODE": True,
                "APPLICATIONS_WHITELIST": ",".join(self.whitelist),
                "DOCKER_IN_CONTAINER": True,
                "DIR_VAR_LIB": str(server.root / "lib"),
                "networks": {"internet": {"ip4": self.shared["address"]}},
            },
            "tasks": tasks,
        }
        dump_yaml(playbook, [play])
        return playbook

    def play(
        self, server: Server, tasks: list[dict], groups: list[str]
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            server: the server the play runs on.
            tasks: the tasks of the play.
            groups: the inventory groups of the server.
        """
        inventory = self._write_inventory(server, groups)
        playbook = self._write_playbook(server, tasks)
        return subprocess.run(
            server.inside("ansible-playbook", "-i", str(inventory), str(playbook)),
            cwd=PROJECT_ROOT,
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_ROLES_PATH": f"{self.work / 'roles'}:{PROJECT_ROOT / 'roles'}",
                "ANSIBLE_LOCAL_TEMP": str(server.root / "tmp"),
                "ANSIBLE_REMOTE_TEMP": str(server.root / "tmp"),
                "ANSIBLE_NOCOLOR": "1",
                "LAB_SERVER": str(server.root),
                "PATH": f"{server.root / 'bin'}:{os.environ['PATH']}",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def _role_vars(self, server: Server) -> dict:
        return {
            "KEEPALIVED_SHARED": self.shared,
            "sys_sysctl_file": str(server.files["KEEPALIVED_SYSCTL_FILE"]),
            **{name: str(path) for name, path in server.files.items()},
        }

    def deploy(
        self, server: Server, proxy_deploys: bool
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            server: the server the role runs on.
            proxy_deploys: whether the role of the reverse proxy succeeds.
        """
        role_vars = {**self._role_vars(server), "proxy_deploys": proxy_deploys}
        steps = _stage_steps(CONSTRUCTOR_STAGE, role_vars)
        return self.play(server, steps, ["svc-net-keepalived"])

    def deploy_in_turn(self, server: Server) -> subprocess.CompletedProcess[str]:
        """
        Args:
            server: the server that deploys while keepalived is stopped on every
                other one, as the operator page asks for.
        """
        running = [
            other
            for other in self.servers
            if other is not server and (other.root / "unit.pid").exists()
        ]
        for other in running:
            other.systemctl("stop")
        try:
            return self.deploy(server, True)
        finally:
            for other in running:
                other.systemctl("start")

    def run_last_stage(
        self, server: Server, groups: list[str]
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            server: the server the steps of the last deploy stage run on.
            groups: the inventory groups of the server.
        """
        steps = _stage_steps(DESTRUCTOR_STAGE, self._role_vars(server))
        return self.play(server, steps, groups)

    def visit(self, wanted: list[Server], patience: float) -> tuple[float, str]:
        """
        Args:
            wanted: the servers whose answer ends the visit.
            patience: seconds after which the visitor gives up.

        Returns:
            The monotonic clock at the answer, and the name of the server.
        """
        output = _run(
            self.inside(
                sys.executable,
                str(HERE / "_visitor.py"),
                SHARED,
                ",".join(server.name for server in wanted),
                str(patience),
            )
        ).split()
        return float(output[0]), output[1]

    def health(self, server: Server) -> str:
        """
        Args:
            server: the server whose proxy is asked on its own address.

        Returns:
            The status code of the answer to the name of the health check.
        """
        return _run(
            self.inside(
                *("curl", "--silent", "--output", "/dev/null"),
                *("--write-out", "%{http_code}", "--header", f"Host: {HEALTH_NAME}"),
                f"http://{server.address}/",
            )
        )

    def ask(self, source: str, headers: dict[str, str]) -> dict[str, str]:
        """
        Args:
            source: the address the request comes from.
            headers: the headers the sender adds.

        Returns:
            The headers the app received.
        """
        added = [
            part
            for key, value in {"Host": "app.invalid", **headers}.items()
            for part in ("--header", f"{key}: {value}")
        ]
        return json.loads(
            _run(
                self.inside(
                    *("curl", "--silent", "--fail", "--interface", source),
                    *added,
                    f"http://{SHARED}/",
                )
            )
        )["headers"]

    def advertise(self, source: str, ttl: int, seconds: int) -> None:
        """
        Args:
            source: the address the VRRP packets claim to come from.
            ttl: the TTL they arrive with; 255 only without a router between.
            seconds: how long every server gets one such packet a second.
        """
        senders = [
            subprocess.Popen(
                self.inside(
                    *(sys.executable, str(HERE / "_advert.py"), source),
                    *(server.address, str(ttl), str(self.shared["router_id"])),
                    *(SHARED, str(seconds)),
                )
            )
            for server in self.servers
        ]
        for sender in senders:
            if sender.wait() != 0:
                raise RuntimeError(f"{sender.args} exited {sender.returncode}")

    def holders(self) -> list[Server]:
        return [server for server in self.servers if server.holds_shared()]

    def settle(self, seconds: float) -> list[Server]:
        """
        Args:
            seconds: how long to watch before looking at who holds the address.
        """
        time.sleep(seconds)
        return self.holders()

    def ever_held(self, seconds: float) -> set[str]:
        """
        Args:
            seconds: how long to look at who holds the address.
        """
        end = time.monotonic() + seconds
        seen: set[str] = set()
        while time.monotonic() < end:
            seen |= {server.name for server in self.holders()}
        return seen


def _stage_steps(stage: str, role_vars: dict) -> list[dict]:
    """
    Args:
        stage: file name of the deploy stage.
        role_vars: the variables each step hands to the role.

    Returns:
        The steps of that stage that run the role, in their order.
    """
    tasks = iter_tasks(load_yaml_any(str(PROJECT_ROOT / STAGES_DIR / stage)))
    known = frozenset({"svc-net-keepalived"})
    return [
        {**task, "vars": role_vars}
        for task in tasks
        if included_roles(task, known, globs=False)[0]
    ]
