from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.kubernetes.backup.cluster import selector_of
from utils.kubernetes.status import WRITER_MARK
from utils.roles.db.faults.cluster import RoundError
from utils.roles.db.faults.own import OwnCluster
from utils.roles.db.kubernetes import WRITER_SUFFIX

if TYPE_CHECKING:
    from collections.abc import Sequence

PLAIN = re.compile(r"[A-Za-z0-9_.,-]*")
REACHED = "0"


class MariadbCluster(OwnCluster):
    """The central MariaDB, which the project runs without an operator."""

    ROLE = "svc-db-mariadb"
    UNIT = "writes"

    def writer(self) -> tuple[str, str]:
        marked = self.instances(selector_of(WRITER_MARK))
        if len(marked) != 1:
            raise RoundError(f"{len(marked)} pods are marked as the writer, not one")
        return next(iter(marked.items()))

    def database(self, application: str) -> str:
        return self.login(application)["database"]

    def ask_instance(
        self, instance: str, database: str, statement: str, **values: object
    ) -> str:
        given = {name: str(value) for name, value in values.items()}
        for name, value in given.items():
            if not PLAIN.fullmatch(value):
                raise RoundError(f"{name} is no plain value: {value!r}")
        named = "".join(f"SET @{name} = '{value}';\n" for name, value in given.items())
        return self.ask(
            [instance, f"--container={self.engine}"],
            f"{named}{statement}",
            "mariadb",
            "--user=root",
            "--batch",
            "--raw",
            "--skip-column-names",
            database,
        )

    def engine_gaps(self) -> list[str]:
        """
        Returns:
            What the instances lack. A replica that is ready may still miss the
            last writes, so each one is asked for the place of the writer.
        """
        found = super().engine_gaps()
        if found:
            return found
        place = self.administrator("mysql", self.text("position.sql")).strip()
        return [
            f"{pod} did not reach {place}"
            for pod in self.replicas()
            if self.ask_instance(
                pod, "mysql", self.text("reaches.sql"), place=place
            ).strip()
            != REACHED
        ]

    def differing(self, database: str) -> list[str]:
        statement = self.text("content.sql")
        wanted = self.ask_instance(
            f"service/{self.name}{WRITER_SUFFIX}", database, statement
        )
        return [
            pod
            for pod in self.replicas()
            if self.ask_instance(pod, database, statement) != wanted
        ]

    def falls_behind(self, replicas: Sequence[str]) -> list[str]:
        return sorted(replicas)

    def hold_back(self, pod: str, script: str, seconds: int, database: str) -> None:
        place = [pod, f"--container={self.engine}"]
        given = (str(seconds), database, self.text("hold_back.sql"))
        self.run_in(place, "sh", "-c", script, "sh", *given)

    def behind(self, pod: str) -> int:
        return int(self.ask_instance(pod, "mysql", self.text("behind.sql")))
