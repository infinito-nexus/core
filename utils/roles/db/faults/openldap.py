from __future__ import annotations

from utils.kubernetes.backup.cluster import selector_of
from utils.kubernetes.status import WRITER_MARK
from utils.roles.db.faults.cluster import RoundError
from utils.roles.db.faults.own import OwnCluster
from utils.roles.db.openldap_cluster import ROOT_FILE, SECRETS
from utils.roles.openldap_ha import DATA_DATABASE_DN

ROOT_DN = "olcRootDN: "
SUFFIX = "olcSuffix: "


class LdapCluster(OwnCluster):
    """The central OpenLDAP, which the project runs without an operator."""

    PLACE = "BASE_DN"

    def writer(self) -> tuple[str, str]:
        for pod, node in sorted(self.instances(selector_of(WRITER_MARK)).items()):
            if node not in self.lost:
                return pod, node
        raise RoundError("no instance is the writer")

    def _setting(self, word: str) -> str:
        entries = self.secret(SECRETS)[f"{self.name}-0.ldif"].split("\n\n")
        lines = next(
            (
                entry.splitlines()
                for entry in entries
                if entry.lstrip().startswith(f"dn: {DATA_DATABASE_DN}\n")
            ),
            [],
        )
        found = [line.removeprefix(word) for line in lines if line.startswith(word)]
        if len(found) != 1:
            raise RoundError(f"{len(found)} settings of the directory match {word}")
        return found[0]

    def login(self, application: str) -> dict[str, str]:
        word = self.secret(SECRETS)[ROOT_FILE]
        return {"username": self._setting(ROOT_DN), "password": word}

    def database(self, application: str) -> str:
        return self._setting(SUFFIX)

    def ask_instance(
        self, instance: str, database: str, statement: str, **values: object
    ) -> str:
        """
        Args:
            instance: the pod of an instance.
            database: the suffix of the directory, which the instance knows.
            statement: a program for the shell of the instance.
            values: OpenLDAP takes none.

        Returns:
            What the program prints there.
        """
        place = [instance, f"--container={self.engine}"]
        return self.run_in(place, "bash", "-c", statement)

    def delete_write(self, database: str, run_id: str, number: int) -> None:
        pod, _node = self.writer()
        self.run_in(
            [pod, f"--container={self.engine}"],
            *("ldapdelete", "-Q", "-Y", "EXTERNAL", "-H", "ldapi:///"),
            f"cn={run_id}-{number},ou=failover-check,{database}",
        )
