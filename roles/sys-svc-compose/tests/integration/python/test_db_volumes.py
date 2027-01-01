# covers: roles/svc-db-*/** roles/svc-dcs-etcd/**
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.roles.db.instances import engine_word

ENGINE = "svc-db-mariadb"
OLD = "mariadb_data"
HOSTS = ["mgr-01", "mgr-02", "mgr-03"]
FAKE_CONTAINER = Path(__file__).with_name("fixtures") / "volume_container.sh"
ASK = "roles/sys-svc-compose/tasks/utils/db/ha/volumes.yml"
SILENT = {"ansible_connection": "ssh", "ansible_host": "127.0.0.1", "ansible_port": 1}


def _host(work: Path, name: str, silent: bool) -> dict:
    if silent:
        return SILENT
    return {
        "ansible_connection": "local",
        "ansible_remote_tmp": str(work / f"remote-{name}"),
        "ansible_python_interpreter": sys.executable,
    }


def _inventory(work: Path, silent: set[str], listed: list[str], engine: str) -> dict:
    nodes = {"hosts": {host: {} for host in HOSTS}}
    members = {"hosts": {host: {} for host in listed}}
    return {
        "all": {
            "hosts": {host: _host(work, host, host in silent) for host in HOSTS},
            "children": {"svc-swarm-node": nodes, engine: members},
        }
    }


def _play(report: Path, engine: str) -> dict:
    return {
        "name": "Find the database volumes",
        "hosts": HOSTS[0],
        "gather_facts": False,
        "vars": {
            "DEPLOYMENT_MODE": "swarm",
            "STACK_HOST": HOSTS[0],
            "ansible_become": False,
        },
        "tasks": [
            {
                "name": "Ask the hosts",
                "ansible.builtin.include_tasks": str(PROJECT_ROOT / ASK),
            },
            {
                "name": "Report the answer",
                "delegate_to": "localhost",
                "vars": {"ansible_connection": "local"},
                "ansible.builtin.copy": {
                    "dest": str(report),
                    "content": "{{ {'held': DB_HA_VOLUMES_WITH_DATA, 'founder': "
                    f"lookup('db_instances', '{engine}', founder=true).host}} | to_json }}}}",
                    "mode": "0600",
                },
            },
        ],
    }


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestDbVolumes(unittest.TestCase):
    engine = ENGINE

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "roles").symlink_to(PROJECT_ROOT / "roles")
        self.report = self.work / "report.json"
        self.volumes = self.work / "volumes"
        self.services = self.work / "services"
        self.services.touch()
        self.listed = HOSTS
        for host in HOSTS:
            (self.volumes / host).mkdir(parents=True)

    def _volume(self, host: str, name: str, files: dict[str, str]) -> None:
        root = self.volumes / host / name
        root.mkdir()
        for file, content in files.items():
            path = root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def _live(self, *hosts: str, unhealthy: str | None = None) -> None:
        word = engine_word(self.engine)
        lines = [f"{word}_{word} 1/1"]
        for host in hosts:
            running = 0 if host == unhealthy else 1
            lines.append(f"{word}_{word}-{host} {running}/1 (max 1 per node)")
        self.services.write_text("".join(f"{line}\n" for line in lines))

    def _ask(self, silent: set[str] = frozenset()) -> subprocess.CompletedProcess:
        binary = self.work / "bin" / "container"
        binary.parent.mkdir()
        shutil.copy(FAKE_CONTAINER, binary)
        binary.chmod(0o755)
        inventory = self.work / "inventory.yml"
        dump_yaml(inventory, _inventory(self.work, silent, self.listed, self.engine))
        playbook = self.work / "play.yml"
        dump_yaml(playbook, [_play(self.report, self.engine)])
        return subprocess.run(
            ["ansible-playbook", "-i", str(inventory), str(playbook)],
            env=os.environ
            | {
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(self.work / "ansible-home"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_SSH_RETRIES": "0",
                "FAKE_SERVICES": str(self.services),
                "FAKE_VOLUMES": str(self.volumes),
                "PATH": f"{binary.parent}{os.pathsep}{os.environ['PATH']}",
                "PYTHONPATH": str(PROJECT_ROOT),
            },
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def _answer(self, silent: set[str] = frozenset()) -> dict:
        result = self._ask(silent)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(read_text(str(self.report)))

    def _assert_stopped(self, result: subprocess.CompletedProcess, *named: str) -> None:
        output = " ".join((result.stdout + result.stderr).split())
        self.assertNotEqual(result.returncode, 0, output)
        for text in named:
            self.assertIn(text, output)
        self.assertFalse(self.report.exists())

    def test_empty_hosts_let_the_first_one_found_the_cluster(self) -> None:
        self._volume("mgr-02", f"{OLD}_mgr-02", {"empty": ""})
        self.assertEqual(
            self._answer(),
            {"held": {host: [] for host in HOSTS}, "founder": "mgr-01"},
        )

    def test_the_host_with_the_standalone_data_is_the_founder(self) -> None:
        self._volume("mgr-03", OLD, {"mysql/user.frm": "row"})
        self.assertEqual(
            self._answer(),
            {
                "held": {"mgr-01": [], "mgr-02": [], "mgr-03": [OLD]},
                "founder": "mgr-03",
            },
        )

    def test_a_silent_host_leaves_the_answers_of_the_others(self) -> None:
        self._volume("mgr-01", OLD, {"mysql/user.frm": "row"})
        self.assertEqual(
            self._answer({"mgr-02"}),
            {"held": {"mgr-01": [OLD], "mgr-03": []}, "founder": "mgr-01"},
        )

    def test_two_hosts_with_standalone_data_stop_the_run(self) -> None:
        self._volume("mgr-01", OLD, {"mysql/user.frm": "row"})
        self._volume("mgr-02", OLD, {"mysql/user.frm": "row"})
        self._assert_stopped(self._ask(), "mgr-01, mgr-02")

    def test_a_deploy_that_replaces_every_host_with_data_stops(self) -> None:
        self._live("old-01", "old-02")
        self._assert_stopped(
            self._ask(),
            "mariadb_mariadb-old-01, mariadb_mariadb-old-02",
            "0 of the 2 running instances",
        )

    def test_data_that_no_running_instance_owns_does_not_replace_them(self) -> None:
        self._volume("mgr-02", f"{OLD}_mgr-02", {"mysql/user.frm": "years ago"})
        self._live("old-01")
        self._assert_stopped(self._ask(), "mariadb_mariadb-old-01")

    def test_one_running_instance_with_data_is_enough_to_go_on(self) -> None:
        self._volume("mgr-02", f"{OLD}_mgr-02", {"mysql/user.frm": "row"})
        self._live("old-01", "mgr-02")
        self.assertEqual(self._answer()["founder"], "mgr-02")

    def test_half_a_copy_does_not_replace_the_hosts_with_data(self) -> None:
        self._volume(
            "mgr-02", f"{OLD}_mgr-02", {".infinito-ha-partial": "", "ibdata1": "half"}
        )
        self._live("old-01", "mgr-02")
        self._assert_stopped(self._ask(), "mariadb_mariadb-old-01")

    def test_half_a_copy_does_not_name_the_founder(self) -> None:
        self._volume("mgr-01", OLD, {".infinito-ha-partial": "", "ibdata1": "half"})
        self._volume("mgr-02", f"{OLD}_mgr-02", {"mysql/user.frm": "row"})
        self.assertEqual(
            self._answer(),
            {
                "held": {"mgr-01": [], "mgr-02": [f"{OLD}_mgr-02"], "mgr-03": []},
                "founder": "mgr-02",
            },
        )

    def _three_run_and_leave(self, *leaving: str, unhealthy: str | None = None) -> None:
        staying = HOSTS[: 3 - len(leaving)]
        for host in staying:
            self._volume(host, f"{OLD}_{host}", {"mysql/user.frm": "row"})
        self._live(*staying, *leaving, unhealthy=unhealthy)

    def test_two_of_three_leaving_hosts_could_hold_a_write_alone(self) -> None:
        self._three_run_and_leave("old-01", "old-02")
        self._assert_stopped(
            self._ask(),
            "mariadb_mariadb-old-01, mariadb_mariadb-old-02",
            "Take one host off the list per deploy",
        )

    def _postgres_runs_and_two_stay(self, unhealthy: str | None = None) -> None:
        self.engine = "svc-db-postgres"
        for host in HOSTS[:2]:
            self._volume(host, f"postgres_data_{host}", {"PG_VERSION": "17"})
        self._live(*HOSTS[:2], "old-01", unhealthy=unhealthy)

    def test_one_of_three_postgres_instances_may_leave(self) -> None:
        self._postgres_runs_and_two_stay()
        self.assertEqual(self._answer()["founder"], "mgr-01")

    def test_postgres_keeps_a_majority_of_healthy_copies(self) -> None:
        self._postgres_runs_and_two_stay(unhealthy="mgr-02")
        self._assert_stopped(
            self._ask(),
            "svc-db-postgres: it would remove postgres_postgres-old-01",
            "1 of the 3 running instances",
        )

    def test_one_of_three_may_leave(self) -> None:
        self._three_run_and_leave("old-01")
        self.assertEqual(self._answer()["founder"], "mgr-01")

    def test_one_of_three_stays_while_another_is_not_healthy(self) -> None:
        self._three_run_and_leave("old-01", unhealthy="mgr-02")
        self._assert_stopped(self._ask(), "1 of the 3 running instances", "at least 2")

    def test_the_way_back_to_one_host_keeps_its_standalone_volume(self) -> None:
        self._volume("mgr-01", OLD, {"mysql/user.frm": "row"})
        self._live("mgr-01")
        self.listed = ["mgr-01"]
        self.assertEqual(self._answer()["held"], {"mgr-01": [OLD]})

    def _one_of_two_stays(self, engine: str, volume: str, file: str) -> None:
        self.engine = engine
        self.listed = ["mgr-01"]
        self._volume("mgr-01", volume, {file: "row"})
        self._live("mgr-01", "mgr-02")
        word = engine_word(engine)
        self._assert_stopped(
            self._ask(),
            f"{word}_{word}-mgr-02",
            "The way back to one host is a backup",
        )

    def test_mariadb_never_leaves_the_writes_of_another_instance_behind(self) -> None:
        self._one_of_two_stays(ENGINE, OLD, "mysql/user.frm")

    def test_postgres_never_leaves_the_writes_of_another_instance_behind(self) -> None:
        self._one_of_two_stays("svc-db-postgres", "postgres_data", "18/docker/PG")

    def test_openldap_never_leaves_the_writes_of_another_instance_behind(self) -> None:
        self._one_of_two_stays("svc-db-openldap", "openldap_data", "data.mdb")

    def test_openldap_keeps_a_host_that_holds_the_directory(self) -> None:
        self.engine = "svc-db-openldap"
        self._live("old-01", "old-02", "old-03")
        self._assert_stopped(self._ask(), "0 of the 3 running instances")

    def _an_instance_ran_on(self, engine: str, volume: str, *files: str) -> None:
        self.engine = engine
        self.listed = ["mgr-01"]
        self._volume("mgr-01", volume, dict.fromkeys(files, "row"))
        self._live("mgr-01")
        self._assert_stopped(
            self._ask(), "start read-only", f"roles/{engine}/README.md"
        )

    def test_a_cluster_patroni_ran_never_starts_standalone(self) -> None:
        self._an_instance_ran_on(
            "svc-db-postgres",
            "postgres_data",
            "18/docker/PG_VERSION",
            "18/docker/postgresql.base.conf",
        )

    def test_a_directory_an_instance_ran_never_starts_standalone(self) -> None:
        self._an_instance_ran_on(
            "svc-db-openldap", "openldap_data", "data.mdb", ".instance.lock"
        )

    def test_the_way_back_to_one_empty_host_stops(self) -> None:
        self._live("mgr-02", "mgr-03")
        self.listed = ["mgr-01"]
        self._assert_stopped(self._ask(), "mariadb_mariadb-mgr-02")

    def test_a_first_deploy_finds_no_swarm_manager_yet(self) -> None:
        self.services.write_text("error: This node is not a swarm manager.")
        self.assertEqual(self._answer()["founder"], "mgr-01")

    def test_a_manager_that_does_not_answer_stops_the_run(self) -> None:
        self._volume("mgr-02", f"{OLD}_mgr-02", {"mysql/user.frm": "row"})
        self._live("mgr-02")
        self._assert_stopped(
            self._ask({HOSTS[0]}), f"'{HOSTS[0]}' cannot list the services"
        )

    def test_a_manager_that_cannot_list_its_services_stops_the_run(self) -> None:
        self.services.write_text("error: The swarm does not have a leader.")
        self._assert_stopped(self._ask(), "does not have a leader")


if __name__ == "__main__":
    unittest.main()
