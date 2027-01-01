from __future__ import annotations

import re

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.roles.db.faults.cluster import RoundError
from utils.roles.db.faults.own import OwnCluster
from utils.roles.db.redis_cluster import CONFIG, REDIS, SECRETS

PROGRAMS = PROJECT_ROOT / "roles/svc-db-redis/files/shell/faults"
USER = "default"
PASSWORD = re.compile(rf"^user {USER} on >(\S+) ", re.MULTILINE)


class RedisCluster(OwnCluster):
    """The central Redis, which the project runs without an operator."""

    def writer(self) -> tuple[str, str]:
        for pod, node in sorted(self.instances().items()):
            if node in self.lost:
                continue
            try:
                said = self.ask_instance(pod, "", "INFO replication")
            except RoundError:
                continue
            if "role:master" in said and "min_slaves_good_slaves:0" not in said:
                return pod, node
        raise RoundError("no instance is the writer")

    def login(self, application: str) -> dict[str, str]:
        (word,) = PASSWORD.findall(self.secret(SECRETS)[CONFIG])
        return {"username": USER, "password": word}

    def database(self, application: str) -> str:
        return "0"

    def ask_instance(
        self, instance: str, database: str, statement: str, **values: object
    ) -> str:
        """
        Args:
            instance: the pod of an instance.
            database: Redis has none.
            statement: one command per line.
            values: Redis takes none.

        Returns:
            What this instance answers.
        """
        program = read_text(str(PROGRAMS / "ask.sh"))
        place = [instance, f"--container={REDIS}"]
        return self.run_in(place, "sh", "-c", program, "sh", statement)

    def delete_write(self, database: str, run_id: str, number: int) -> None:
        pod, _node = self.writer()
        self.ask_instance(pod, database, f"DEL failover:{run_id}:{number}")
