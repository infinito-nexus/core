"""A deploy meets a MariaDB cluster that lost its majority: real entry points, electors and tasks."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from tests.utils.mariadb.instances import Etcd, Instance, serve
from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml

if TYPE_CHECKING:
    from collections.abc import Callable

ROLE = "svc-db-mariadb"
FOUNDER, SECOND, THIRD, FOURTH, FIFTH = "2", "3", "4", "5", "6"
ROWS = "first\nsecond\n"
CREATED = "created a new database"
STANDALONE_VOLUME = "mariadb_data"
HANG_SECONDS = 600
INCOMPLETE = "At least one of these instances has no full copy yet: mariadb-2."
WAIT = "roles/sys-svc-compose/tasks/utils/swarm/wait_converged.yml"
ASK = "roles/sys-svc-compose/tasks/utils/db/ha/volumes.yml"

FIXTURES = Path(__file__).with_name("fixtures") / "refill"
SHARED = PROJECT_ROOT / "roles" / ROLE / "tests/integration/python/files/fixtures"
STUBS = {
    "gosu": SHARED / "gosu_stub.sh",
    "chown": SHARED / "succeeding_stub.sh",
    "flock": SHARED / "succeeding_stub.sh",
    "sleep": FIXTURES / "sleep.sh",
    "python3": FIXTURES / "python3.sh",
    "docker-entrypoint.sh": FIXTURES / "docker_entrypoint.sh",
    "mariadb": FIXTURES / "mariadb/_client.py",
    "mariadb-admin": FIXTURES / "mariadb/admin.sh",
    "mariadb-backup": FIXTURES / "mariadb/backup.sh",
    "mbstream": FIXTURES / "mbstream.sh",
}
BINARIES = {
    "container": FIXTURES / "container.sh",
    "resolve-container-id": FIXTURES / "resolve_container_id.sh",
    "primary-probe-mariadb": FIXTURES / "primary_probe.sh",
}


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


def own_volume(host: str) -> str:
    return f"{STANDALONE_VOLUME}_{host}"


def on_stack_host(task: dict) -> dict:
    return {**task, "when": "inventory_hostname == STACK_HOST"}


def converge(hosts: list[str]) -> list[dict]:
    """The wait of the member roll for these instances."""
    return [
        {
            "name": f"Wait for {host}",
            "ansible.builtin.include_tasks": str(PROJECT_ROOT / WAIT),
            "vars": {
                "wait_service_key": f"mariadb-{host}",
                "wait_service_name": f"mariadb_mariadb-{host}",
                "wait_retries": 3,
                "wait_delay": 1,
            },
        }
        for host in hosts
    ]


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class DeployCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.live = self.work / "instances"
        self.live.mkdir()
        (self.work / "roles").symlink_to(PROJECT_ROOT / "roles")
        self.instances: dict[str, Instance] = {}
        etcd = serve("127.0.0.1", 0, Etcd().handler())
        self.addCleanup(etcd.server_close)
        self.addCleanup(etcd.shutdown)
        self.port = etcd.server_address[1]
        self.seed_port = str(free_port())

    def cluster(self, *hosts: str, standalone: str | None = None) -> None:
        """Lay down one empty instance per host.

        Args:
            hosts: host ids, the stack host first.
            standalone: the host whose instance kept the volume of the
                standalone form.
        """
        for host in hosts:
            instance = Instance(
                self.live,
                host,
                {
                    "MARIADB_HA_BOOTSTRAP": "1" if host == FOUNDER else "0",
                    "MARIADB_SEED_PORT": self.seed_port,
                    "ELECTOR_SEED_PORT": self.seed_port,
                    "ELECTOR_PEERS": ",".join(hosts),
                    "ELECTOR_ETCD_ENDPOINTS": f"http://127.0.0.1:{self.port}",
                    "ELECTOR_PORT": str(self.port),
                },
                STUBS,
            )
            volume = STANDALONE_VOLUME if host == standalone else own_volume(host)
            (instance.root / "volume").write_text(volume)
            self.addCleanup(instance.stop)
            self.instances[host] = instance

    def fill(self, host: str) -> Path:
        data = self.instances[host].datadir
        (data / "mysql").mkdir()
        (data / "mysql/rows").write_text(ROWS)
        return data

    def start(self, full: str) -> None:
        """Start every instance; the full one waits for a majority."""
        (self.fill(full) / ".infinito-ha-ready").touch()
        for instance in self.instances.values():
            instance.start()
        self.wait_for_line(full, "the 2 instances a promotion needs")

    def wait_for(self, condition: Callable[[], bool], host: str) -> None:
        end = time.monotonic() + HANG_SECONDS
        while not condition():
            self.assertLess(time.monotonic(), end, self.instances[host].log())
            time.sleep(0.1)

    def wait_until_asked_again(self, host: str) -> None:
        """Wait until the deploy waits for the copy of this empty instance."""
        asked = self.instances[host].root / "asked"

        def again() -> bool:
            if not asked.exists():
                return False
            tries = asked.read_text()  # nocheck: cache-read tempdir
            return tries.count("sh -s ") > 1

        self.wait_for(again, host)

    def wait_for_line(self, host: str, line: str) -> None:
        self.wait_for(lambda: line in self.instances[host].log(), host)

    def role_tasks(self, tasks_from: str) -> dict:
        return {
            "name": f"Run {tasks_from}",
            "ansible.builtin.include_role": {"name": ROLE, "tasks_from": tasks_from},
            "vars": {
                "MARIADB_ELECTOR_PORT": self.port,
                "MARIADB_ELECTOR_PWD": "stand-in",
                "MARIADB_HA_PRIMARY_SEED_TIMEOUT": self.seed_timeout,
                "MARIADB_REPLICATION_PWD": "stand-in",
            },
        }

    seed_timeout = 60

    def report(self, rendered: str) -> dict:
        """What the later tasks see, on every host the play still has.

        Args:
            rendered: Jinja expression for the volumes of the stack.
        """
        return {
            "name": "Record what the stack would be rendered from",
            "ansible.builtin.copy": {
                "dest": f"{self.work}/report-{{{{ inventory_hostname }}}}.json",
                "content": "{{ {'held': DB_HA_VOLUMES_WITH_DATA,"
                f" 'volumes': {rendered}}} | to_json }}}}",
                "mode": "0600",
            },
        }

    def reported(self, host: str) -> dict:
        path = self.work / f"report-{host}.json"
        return json.loads(path.read_text())  # nocheck: cache-read play-written

    def variables(self, hosts: list[str]) -> dict:
        shared = PROJECT_ROOT / "roles/sys-svc-compose/files"
        binaries = self.work / "bin"
        return {
            "ansible_python_interpreter": sys.executable,
            "application_id": ROLE,
            "applications": {},
            "BIN_RESOLVE_CONTAINER_ID": str(binaries / "resolve-container-id"),
            "BIN_WRITER_COUNT": str(shared / "python/writer_count.py"),
            "DEPLOYMENT_MODE": "swarm",
            "DIR_BIN": str(binaries),
            "DIR_COMPOSITIONS": str(self.work / "compositions"),
            "DIR_VAR_LIB": str(self.work / "lib"),
            "IS_STACK_HOST": "{{ inventory_hostname == STACK_HOST }}",
            "IS_SWARM_MODE": True,
            "IS_COMPOSE_MODE": False,
            "IS_KUBERNETES_MODE": False,
            "MASK_CREDENTIALS_IN_LOGS": False,
            "STACK_HOST": hosts[0],
        }

    def inventory(self, hosts: list[str], silent: str | None) -> dict:
        members = {"hosts": {host: {} for host in hosts}}
        connections = {
            host: {
                "ansible_connection": "local",
                "ansible_remote_tmp": str(self.work / f"remote-{host}"),
            }
            for host in hosts
        }
        if silent:
            connections[silent] = {
                "ansible_connection": "ssh",
                "ansible_host": "127.0.0.1",
                "ansible_port": 1,
            }
        return {
            "all": {
                "hosts": connections,
                "children": {"svc-swarm-node": members, ROLE: members},
            }
        }

    def deploy(
        self, *tasks: dict, silent: str | None = None, added: str | None = None
    ) -> subprocess.CompletedProcess:
        """Run these tasks on every host, as the playbook does.

        Args:
            tasks: what follows the question for the volumes.
            silent: a listed host without an instance that does not answer.
            added: a listed host without an instance that answers.
        """
        binaries = self.work / "bin"
        binaries.mkdir()
        for name, source in BINARIES.items():
            shutil.copy(source, binaries / name)
            (binaries / name).chmod(0o755)
        hosts = list(self.instances)
        listed = [*hosts, *filter(None, (added, silent))]
        play = {
            "name": "Deploy",
            "hosts": hosts,
            "gather_facts": False,
            "any_errors_fatal": True,
            "vars": self.variables(hosts),
            "tasks": [
                {"name": "Render the applications SPOT", "applications_carrier": {}},
                {
                    "name": "Ask every host",
                    "ansible.builtin.include_tasks": str(PROJECT_ROOT / ASK),
                },
                *tasks,
                self.report("''" if silent else "lookup('compose_volumes')"),
            ],
        }
        dump_yaml(self.work / "inventory.yml", self.inventory(listed, silent))
        dump_yaml(self.work / "play.yml", [play])
        return subprocess.run(
            ["ansible-playbook", "-i", "inventory.yml", str(self.work / "play.yml")],
            cwd=str(self.work),
            env={
                **os.environ,
                "ANSIBLE_BECOME": "false",
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_SSH_RETRIES": "0",
                "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
                "PYTHONPATH": str(PROJECT_ROOT),
                "STUB_INSTANCES": str(self.live),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def refill(self) -> dict:
        return self.role_tasks("utils/refill.yml")

    def assert_done(self, done: subprocess.CompletedProcess) -> None:
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        for host in self.instances:
            self.assertTrue((self.work / f"report-{host}.json").exists(), host)


class TestRefill(DeployCase):
    def assert_refilled(self) -> None:
        """The roll waits in vain; once that gave up, the refill lets it pass."""
        roll = converge(list(self.instances))
        done = self.deploy(
            on_stack_host(
                {
                    "name": "Roll",
                    "any_errors_fatal": False,
                    "block": roll,
                    "rescue": [self.role_tasks("utils/refill.yml"), *roll],
                }
            )
        )
        self.assert_done(done)
        self.assertIn("tasks not running yet", done.stdout + done.stderr)
        for host, instance in self.instances.items():
            with self.subTest(host=host):
                rows = instance.datadir / "mysql/rows"
                self.assertEqual(rows.read_text(), ROWS)  # nocheck: cache-read tempdir
                self.assertFalse(instance.called(CREATED))
                self.assertFalse(instance.holds(".infinito-ha-bootstrap"))
                name = instance.root / "volume"
                volume = name.read_text()  # nocheck: cache-read tempdir
                self.assertEqual(self.reported(host)["held"][host], [volume])
                self.assertIn(f"name: {volume}\n", self.reported(host)["volumes"])

    def test_two_instances_one_of_them_empty(self) -> None:
        self.cluster(FOUNDER, SECOND)
        self.start(full=SECOND)
        self.assert_refilled()

    def test_three_instances_two_of_them_empty(self) -> None:
        self.cluster(FOUNDER, SECOND, THIRD)
        self.start(full=SECOND)
        self.assert_refilled()

    def test_an_instance_whose_container_still_starts_is_waited_for(self) -> None:
        self.cluster(FOUNDER, SECOND)
        self.start(full=SECOND)
        asked, gone = (self.instances[FOUNDER].root / n for n in ("asked", "gone"))
        gone.touch()

        def come_up() -> None:
            self.wait_for(asked.exists, FOUNDER)
            gone.unlink()

        container = threading.Thread(target=come_up)
        container.start()
        done = self.deploy(self.refill(), *map(on_stack_host, converge([FOUNDER])))
        container.join()
        self.assert_done(done)
        self.assertFalse(self.instances[FOUNDER].called(CREATED))

    def test_half_a_copy_in_the_standalone_volume_is_replaced_in_that_volume(
        self,
    ) -> None:
        self.cluster(FOUNDER, SECOND, standalone=FOUNDER)
        data = self.instances[FOUNDER].datadir
        (data / ".infinito-ha-partial").touch()
        (data / "ibdata1").write_text("half")
        self.start(full=SECOND)
        self.assert_refilled()
        self.assertFalse(self.instances[FOUNDER].holds("ibdata1"))

    def test_a_first_install_that_broke_off_before_its_first_writer(self) -> None:
        self.cluster(FOUNDER, SECOND, THIRD)
        self.fill(FOUNDER)
        for instance in self.instances.values():
            instance.start()
        self.assert_refilled()

    def test_a_silent_host_may_hold_newer_data_so_nobody_becomes_the_writer(
        self,
    ) -> None:
        self.cluster(FOUNDER, SECOND)
        self.start(full=SECOND)
        self.assert_done(self.deploy(self.refill(), silent=THIRD))
        self.assertNotIn("is the writer", self.instances[SECOND].log())
        self.assertFalse(self.instances[FOUNDER].holds("mysql"))


class TestFailedRefill(DeployCase):
    seed_timeout = 10

    def lose_the_writer(self) -> None:
        """Take it away once the deploy looks at the empty instance again."""
        self.wait_for_line(SECOND, "is the writer")
        self.wait_until_asked_again(FOUNDER)
        self.instances[SECOND].stop()
        (self.instances[SECOND].root / "gone").touch()

    def test_the_deploy_goes_on_for_every_host_when_the_full_instance_dies(
        self,
    ) -> None:
        self.cluster(FOUNDER, SECOND)
        self.start(full=SECOND)
        (self.instances[SECOND].root / "backup-hangs").touch()
        loss = threading.Thread(target=self.lose_the_writer)
        loss.start()
        done = self.deploy(self.refill())
        loss.join()
        self.assert_done(done)
        self.assertTrue((self.instances[SECOND].root / "gone").exists())
        self.assertIn(INCOMPLETE, done.stdout)
        self.assertFalse(self.instances[FOUNDER].called(CREATED))
        self.assertEqual(self.reported(FOUNDER)["held"][SECOND], [own_volume(SECOND)])


class TestElectedWriter(DeployCase):
    seed_timeout = 10

    def start_with_a_writer(self, *full: str) -> None:
        """Start the founder empty beside full instances whose copy never arrives."""
        self.cluster(FOUNDER, *full)
        for host in full:
            data = self.fill(host)
            (data / ".infinito-ha-ready").touch()
            (data / ".infinito-ha-recovered").touch()
            (self.instances[host].root / "backup-hangs").touch()
        for instance in self.instances.values():
            instance.start()

        def elected() -> bool:
            logs = (self.instances[host].log() for host in full)
            return any("is the writer" in log for log in logs)

        self.wait_for(elected, SECOND)

    def test_nobody_may_promote_alone_beside_it_when_a_host_is_added(self) -> None:
        self.start_with_a_writer(SECOND, THIRD)
        done = self.deploy(self.refill(), added=FOURTH)
        self.assert_done(done)
        self.assertIn(INCOMPLETE, done.stdout)
        for host in (SECOND, THIRD):
            asked = self.instances[host].root / "asked"
            commands = asked.read_text()  # nocheck: cache-read tempdir
            self.assertNotIn("touch", commands)

    def test_a_full_majority_fills_the_others_while_a_host_is_silent(self) -> None:
        self.start_with_a_writer(SECOND, THIRD, FOURTH)
        done = self.deploy(self.refill(), silent=FIFTH)
        self.assert_done(done)
        self.assertIn(INCOMPLETE, done.stdout)

    def test_a_full_instance_that_still_recovers_is_not_left_out(self) -> None:
        self.cluster(FOUNDER, SECOND, THIRD)
        for host in (SECOND, THIRD):
            data = self.fill(host)
            (data / ".infinito-ha-ready").touch()
            (data / ".infinito-ha-recovered").touch()
        rows = self.instances[THIRD].datadir / "mysql/rows"
        rows.write_text(f"{ROWS}acknowledged by this one alone\n")
        recovering = self.instances[THIRD].root / "recovering"
        recovering.touch()
        for instance in self.instances.values():
            instance.start()
        self.wait_for_line(SECOND, "the 2 instances a promotion needs")

        def recover() -> None:
            asked = self.instances[THIRD].root / "asked"

            def as_root() -> bool:
                text = asked.read_text()  # nocheck: cache-read tempdir
                return "--defaults-extra-file" in text

            self.wait_for(asked.exists, THIRD)
            self.wait_for(as_root, THIRD)
            recovering.unlink()

        recovery = threading.Thread(target=recover)
        recovery.start()
        done = self.deploy(self.refill(), added=FOURTH)
        recovery.join()
        self.assert_done(done)
        writers = {
            host: (
                instance.datadir / "mysql/rows"
            ).read_text()  # nocheck: cache-read tempdir
            for host, instance in self.instances.items()
            if "is the writer" in instance.log()
        }
        self.assertTrue(writers)
        self.assertNotIn(SECOND, writers)
        self.assertEqual(
            set(writers.values()), {f"{ROWS}acknowledged by this one alone\n"}
        )

    def test_the_only_full_instance_may_promote_again_after_a_restart(self) -> None:
        self.cluster(FOUNDER, SECOND)
        data = self.fill(SECOND)
        (data / ".infinito-ha-ready").touch()
        mark = data / ".infinito-ha-bootstrap"
        mark.touch()
        (self.instances[SECOND].root / "backup-hangs").touch()
        for instance in self.instances.values():
            instance.start()
        self.wait_for_line(SECOND, "is the writer")
        mark.unlink()
        self.assert_done(self.deploy(self.refill()))
        asked = self.instances[SECOND].root / "asked"
        self.assertIn("touch", asked.read_text())  # nocheck: cache-read tempdir


class TestLostConnection(DeployCase):
    def inventory(self, hosts: list[str], silent: str | None) -> dict:
        """Reach the second host through a connection that can break."""
        inventory = super().inventory(hosts, silent)
        shutil.copy(FIXTURES / "ssh.sh", self.work / "ssh")
        inventory["all"]["hosts"][SECOND] |= {
            "ansible_connection": "ssh",
            "ansible_host": "127.0.0.1",
            "ansible_ssh_executable": str(self.work / "ssh"),
            "ansible_ssh_transfer_method": "piped",
            "RESOURCE_HOST_CPUS_OVERRIDE": 4,
            "RESOURCE_HOST_MEM_OVERRIDE": "8g",
            "RESOURCE_HOST_MEM_MB_OVERRIDE": 8192,
        }
        return inventory

    def test_no_host_goes_on_when_the_stack_host_is_dropped(self) -> None:
        self.cluster(FOUNDER, SECOND)
        self.start(full=FOUNDER)
        (self.instances[FOUNDER].root / "backup-hangs").touch()

        def break_connection() -> None:
            self.wait_until_asked_again(SECOND)
            (self.work / "broken").touch()

        loss = threading.Thread(target=break_connection)
        loss.start()
        done = self.deploy(self.refill())
        loss.join()
        self.assertTrue((self.work / "broken").exists())
        self.assertIn("Connection timed out", done.stdout)
        self.assertIn("The connection to an instance host broke", done.stdout)
        self.assertEqual(list(self.work.glob("report-*")), [])


class TestFirstWriter(DeployCase):
    def test_the_users_are_not_created_on_the_temporary_server(self) -> None:
        self.cluster(FOUNDER, SECOND)
        founder = self.instances[FOUNDER]
        (founder.root / "temporary-server").touch()
        for instance in self.instances.values():
            instance.start()
        bootstrap = self.role_tasks("ha/04_bootstrap.yml")
        bootstrap["vars"]["_mariadb_ha_first_writer"] = {
            "host": FOUNDER,
            "host_id": FOUNDER,
            "service": f"mariadb-{FOUNDER}",
        }
        done = self.deploy(on_stack_host(bootstrap))
        self.assert_done(done)
        self.assertEqual(
            founder.commands(), [CREATED, "created the users on the final"]
        )


if __name__ == "__main__":
    unittest.main()
