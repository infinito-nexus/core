from __future__ import annotations

import filecmp
import json
import tempfile
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import play_with_fake_container

FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "dedicated" / "database.sh"
APP = "web-app-taiga"
VOLUME = "taiga_database"
SERVICE = "taiga_database"
SETTING = f"applications.{APP}.services.postgres.upgrade.move_major"
STARTED = "the stack starts again"
SWARM = {"node-a": "id-a", "node-b": "id-b"}
CLUSTER_FILES = ("PG_VERSION", "global/pg_control")


def write_cluster(volume: Path, major: str, rel: str = "") -> Path:
    """Args:
        volume: the directory of a volume.
        major: the major that writes a cluster in it.
        rel: the directory of the cluster, the one of the image without it.

    Returns:
        The directory of the cluster.
    """
    cluster = volume / (rel or f"{major}/docker")
    (cluster / "global").mkdir(parents=True)
    (cluster / "PG_VERSION").write_text(f"{major}\n", encoding="utf-8")
    (cluster / "global" / "pg_control").write_text(major, encoding="utf-8")
    return cluster


class DedicatedCase:
    nodes: tuple[str, ...] = ()
    nfs = False

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.answer("break", "")
        self.answer("beside", "")
        self.answer("image", "postgres:18")
        self.answer("controls", "/usr/share/postgresql/19/extension/plpgsql.control\n")
        self.answer("extensions/postgres", "plpgsql\n")
        self.answer("extensions/taiga", "plpgsql\n")

    def answer(self, name: str, content: str) -> None:
        """Args:
        name: a file the stand-in reads, see its parameters.
        content: what it holds from now on.
        """
        path = self.base / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def volume(self, node: str = "localhost") -> Path:
        """Args:
            node: the node whose local volume is meant.

        Returns:
            The directory the database of that node keeps its data in.
        """
        path = self.base / "nodes" / node / "volume"
        if self.nfs:
            path = self.base / "lib" / VOLUME
        path.mkdir(parents=True, exist_ok=True)
        return path

    def swarm(self, runs_on: str, image: str, strangers: dict[str, str]) -> None:
        """Args:
        runs_on: the node id of the running service, empty without a service.
        image: the image of the service.
        strangers: name to id of the nodes the inventory does not know.
        """
        ids = {**{node: SWARM[node] for node in self.nodes}, **strangers}
        listed = "".join(f"{node_id} {name}\n" for name, node_id in ids.items())
        self.answer("swarm", listed)
        if runs_on:
            template = {"ContainerSpec": {"Image": image}, "Placement": {}}
            self.answer("service", json.dumps({"Spec": {"TaskTemplate": template}}))
            self.answer("tasks", f"{runs_on} {image} Running 2 hours ago\n")
            self.answer("history", "Shutdown 3 days ago\nFailed 4 days ago\n")
            self.answer("running", "")

    def variables(
        self, move: bool, pinned: str, own: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Args:
            move: see deploy().
            pinned: see deploy().
            own: see deploy().

        Returns:
            The variables of the play.
        """
        return {
            "application_id": APP,
            "DEPLOYMENT_MODE": "swarm" if self.nodes else "compose",
            "STACK_HOST": self.nodes[0] if self.nodes else "localhost",
            "DIR_COMPOSITIONS": f"{self.base}/compose/",
            "DIR_VAR_LIB": f"{self.base}/lib",
            "POSTGRES_MAX_LOCKS_PER_TRANSACTION": 256,
            "storage": {"backend": "nfs" if self.nfs else "local"},
            "applications": {
                APP: {
                    "services": {
                        "postgres": {"enabled": True, "shared": False, **(own or {})}
                    }
                },
                "svc-db-postgres": {
                    "services": {
                        "postgres": {
                            "image": "postgres",
                            "version": pinned,
                            "upgrade": {"move_major": move},
                        }
                    }
                },
            },
        }

    def deploy(
        self, *, move: bool, pinned: str = "19", own: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Args:
            move: the setting that lets the data move to the pinned major.
            pinned: the version the roles ship.
            own: what the inventory sets for the database of the application.

        Returns:
            The run of the database tasks. It prints the tag and the node the
            stack gets, and its handler that the stack starts again.
        """
        run = Path(tempfile.mkdtemp(prefix="run-", dir=self.base))
        (run / "roles").symlink_to(PROJECT_ROOT / "roles")
        (run / "state").symlink_to(self.base)
        tasks = [
            {
                "ansible.builtin.set_fact": {
                    "_database_consumer_id": APP,
                    "dedicated_postgres_majors": {},
                    "dedicated_postgres_nodes": {},
                }
            },
            {
                "ansible.builtin.include_role": {
                    "name": "sys-svc-rdbms",
                    "tasks_from": "dedicated_postgres.yml",
                }
            },
            {
                "ansible.builtin.debug": {
                    "msg": f"tag={{{{ lookup('database', '{APP}', 'version') }}}}"
                    f" node={{{{ lookup('database', '{APP}', 'node') }}}}."
                },
                "run_once": True,
            },
        ]
        handler = {
            "name": "Start the stack",
            "ansible.builtin.debug": {"msg": STARTED},
            "listen": "compose-up",
        }
        return play_with_fake_container(
            run,
            FAKE_CONTAINER,
            tasks,
            self.variables(move, pinned, own),
            handlers=[handler],
            nodes=self.nodes,
        )

    def assert_starts(self, run: dict[str, Any], tag: str, node: str = "") -> None:
        """Args:
        run: a deploy.
        tag: the image tag its stack gets.
        node: the swarm node id its database is bound to.
        """
        self.assertEqual(0, run["rc"], run["output"])
        self.assertIn(f"tag={tag} node={node}.", run["output"])

    def assert_unchanged(self, cluster: Path, before: Path) -> None:
        """Args:
        cluster: a cluster after a deploy.
        before: the copy of it made before the deploy.
        """
        same, *_ = filecmp.cmpfiles(cluster, before, CLUSTER_FILES, shallow=False)
        self.assertEqual(sorted(CLUSTER_FILES), sorted(same))

    def content(self, volume: Path) -> list[str]:
        """Args:
            volume: the directory of a volume.

        Returns:
            The directories a cluster or a move can be in.
        """
        return sorted(
            str(path.relative_to(volume))
            for path in volume.glob("[0-9]*/*")
            if path.is_dir()
        )
