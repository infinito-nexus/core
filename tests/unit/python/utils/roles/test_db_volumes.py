# covers: roles/**
import unittest

from utils.roles.db.backup import local_backup_instances
from utils.roles.db.instances import engine_model, engine_word
from utils.roles.db.volumes import (
    data_conflicts,
    data_volume_candidates,
    founder,
    migration_conflicts,
    render_conflicts,
)

APP = "svc-db-postgres"
HOSTS = ["mgr-01", "mgr-02", "mgr-03"]
OWN = "postgres_data"


def _groups(hosts, managers=("mgr-01",)) -> dict:
    return {
        APP: list(hosts),
        "svc-swarm-manager": list(managers),
        "svc-swarm-node": [*HOSTS, "mgr-04"],
    }


def _held(**volumes) -> dict:
    """Args:
    volumes: host with ``_`` for ``-`` to its volume with data.
    """
    held = {host: [] for host in [*HOSTS, "mgr-04"]}
    for host, volume in volumes.items():
        held[host.replace("_", "-")] = [volume]
    return held


class TestFounder(unittest.TestCase):
    def _model(self, hosts, held):
        return engine_model(APP, _groups(hosts), "swarm", held=held)

    def test_a_new_cluster_is_founded_by_the_first_host(self) -> None:
        model = self._model(HOSTS, _held())
        self.assertEqual(founder(model)["host"], "mgr-01")
        self.assertEqual(model["instances"][0]["volume"], OWN)

    def test_a_new_order_of_the_hosts_keeps_every_volume(self) -> None:
        held = _held(mgr_01=OWN, mgr_02=f"{OWN}_mgr-02", mgr_03=f"{OWN}_mgr-03")
        for hosts in (HOSTS, HOSTS[::-1], [HOSTS[1], HOSTS[0], HOSTS[2]]):
            with self.subTest(hosts=hosts):
                model = self._model(hosts, held)
                self.assertEqual(
                    {i["host"]: i["volume"] for i in model["instances"]},
                    {host: held[host][0] for host in hosts},
                )
                self.assertTrue(all(i["has_data"] for i in model["instances"]))
                self.assertEqual(founder(model)["host"], "mgr-01")

    def test_a_replaced_first_host_founds_nothing_beside_the_data(self) -> None:
        held = _held(mgr_02=f"{OWN}_mgr-02", mgr_03=f"{OWN}_mgr-03")
        model = self._model(["mgr-04", "mgr-02", "mgr-03"], held)
        self.assertEqual(founder(model)["host"], "mgr-02")
        self.assertEqual(
            [i["volume"] for i in model["instances"]],
            [f"{OWN}_mgr-04", f"{OWN}_mgr-02", f"{OWN}_mgr-03"],
        )
        self.assertFalse(any(i["legacy"] for i in model["instances"]))

    def test_a_silent_host_is_neither_full_nor_empty(self) -> None:
        held = _held(mgr_01=OWN)
        del held["mgr-02"]
        instances = self._model(HOSTS, held)["instances"]
        self.assertNotIn("has_data", instances[1])
        self.assertEqual(
            [instances[0]["has_data"], instances[2]["has_data"]], [True, False]
        )

    def test_the_backup_gate_reads_the_volume_with_the_data(self) -> None:
        held = _held(mgr_01=f"{OWN}_mgr-01", mgr_02=OWN)
        (entry,) = [
            entry
            for entry in local_backup_instances(
                _groups(HOSTS), "swarm", "mgr-01", "/bin", held
            )
            if entry["engine"] == "postgres"
        ]
        self.assertEqual(entry["volume"], f"{OWN}_mgr-01")


class TestCandidates(unittest.TestCase):
    def test_the_first_manager_is_asked_beside_the_listed_hosts(self) -> None:
        self.assertEqual(
            data_volume_candidates(_groups(["mgr-02"]), "swarm"),
            [
                {"host": "mgr-01", "volumes": [OWN, f"{OWN}_mgr-01"]},
                {"host": "mgr-02", "volumes": [OWN, f"{OWN}_mgr-02"]},
            ],
        )

    def test_a_server_without_a_swarm_is_never_asked(self) -> None:
        self.assertEqual(data_volume_candidates(_groups(["mgr-01"]), "compose"), [])


class TestConflicts(unittest.TestCase):
    def _data(self, hosts, held, mode="swarm") -> str:
        return "; ".join(data_conflicts(APP, _groups(hosts), mode, held, "mgr-01"))

    def test_one_owner_is_no_conflict(self) -> None:
        held = _held(mgr_01=OWN, mgr_02=f"{OWN}_mgr-02")
        self.assertEqual(self._data(HOSTS, held), "")
        self.assertEqual(self._data(HOSTS, _held()), "")

    def test_two_standalone_volumes_with_data_stop(self) -> None:
        self.assertIn(
            "mgr-01, mgr-03", self._data(HOSTS, _held(mgr_01=OWN, mgr_03=OWN))
        )

    def test_two_volumes_with_data_on_one_host_stop(self) -> None:
        held = _held()
        held["mgr-02"] = [OWN, f"{OWN}_mgr-02"]
        self.assertIn("both hold data on mgr-02", self._data(HOSTS, held))

    def test_one_listed_host_never_starts_beside_ha_data(self) -> None:
        for host, holder in (("mgr-01", "mgr_01"), ("mgr-02", "mgr_01")):
            with self.subTest(host=host):
                held = _held(**{holder: f"{OWN}_mgr-01"})
                self.assertIn("beside the data", self._data([host], held))

    def test_one_listed_host_never_starts_empty_on_the_first_manager(self) -> None:
        self.assertIn(
            "start empty on mgr-01", self._data(["mgr-02"], _held(mgr_02=OWN))
        )

    def test_one_listed_host_never_opens_what_an_instance_converted(self) -> None:
        held = _held()
        held["mgr-01"] = [OWN, f"{OWN}@ha-config"]
        self.assertIn("start read-only", self._data(["mgr-01"], held))
        self.assertEqual(self._data(HOSTS, held), "")

    def test_a_standalone_engine_ignores_a_leftover_elsewhere(self) -> None:
        self.assertEqual(self._data(["mgr-02"], _held(mgr_01=OWN, mgr_02=OWN)), "")

    def test_a_server_without_a_swarm_never_stops(self) -> None:
        held = _held(mgr_01=OWN, mgr_02=OWN)
        self.assertEqual(self._data(HOSTS, held, mode="compose"), "")


class TestRender(unittest.TestCase):
    def test_a_silent_host_stops_the_render(self) -> None:
        held = _held()
        self.assertEqual(render_conflicts(APP, _groups(HOSTS), "swarm", held), [])
        del held["mgr-03"]
        self.assertIn("mgr-03", render_conflicts(APP, _groups(HOSTS), "swarm", held)[0])


class TestMigration(unittest.TestCase):
    def _migrate(self, hosts, held) -> list[str]:
        return migration_conflicts(APP, _groups(hosts), "swarm", held, "mgr-01")

    def test_the_running_volume_becomes_the_first_instance(self) -> None:
        for hosts in (HOSTS, HOSTS[::-1]):
            with self.subTest(hosts=hosts):
                self.assertEqual(self._migrate(hosts, _held(mgr_01=OWN)), [])

    def test_a_group_without_the_running_host_stops(self) -> None:
        found = self._migrate(["mgr-02", "mgr-03", "mgr-04"], _held(mgr_01=OWN))
        self.assertIn("not in its inventory group", " ".join(found))

    def test_an_empty_running_volume_stops(self) -> None:
        self.assertIn("holds no data", " ".join(self._migrate(HOSTS, _held())))

    def test_an_older_copy_elsewhere_stops(self) -> None:
        held = _held(mgr_01=OWN, mgr_02=f"{OWN}_mgr-02")
        self.assertIn("mgr-02", " ".join(self._migrate(HOSTS, held)))

    def test_a_volume_an_instance_already_ran_on_never_starts_standalone_again(self):
        held = _held(mgr_01=OWN)
        held["mgr-01"].append(f"{OWN}@ha-config")
        found = self._migrate(HOSTS, held)
        self.assertEqual(len(found), 1)
        self.assertIn(f"{engine_word(APP)}_{engine_word(APP)}", found[0])


if __name__ == "__main__":
    unittest.main()
